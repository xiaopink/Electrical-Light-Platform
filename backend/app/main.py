"""FastAPI 入口：模块库管理、团队认证与权限控制（v0.12.0）。"""
import difflib
import os
import pathlib
import re
import sqlite3
import subprocess
import sys
import uuid
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

ROOT = str(pathlib.Path(__file__).resolve().parents[2])
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import app.auth as auth
import app.database as db
import app.filljobs as filljobs
import app.module_ops as module_ops
import app.sources as sources_cfg
from engine.module_catalog import load_module_manifest as load_module_catalog

app = FastAPI(title="电网标书模块库管理", version="0.12.0")

# 前端 dev server (Vite :5173) 跨域访问 API (:8010)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _resolve_templates_dir():
    """模板目录：环境变量 > config/app.json > 项目相邻目录；缺失时由接口返回 exists=false。"""
    configured = os.environ.get('PLATFORM_TEMPLATES_DIR', '').strip()
    if not configured:
        app_cfg_path = os.path.join(ROOT, 'config', 'app.json')
        try:
            import json as _json
            with open(app_cfg_path, encoding='utf-8') as f:
                configured = str((_json.load(f) or {}).get('templates_dir') or '').strip()
        except Exception:
            configured = ''
    if not configured:
        configured = '../样本/技术文件初版'
    return configured if os.path.isabs(configured) else os.path.abspath(os.path.join(ROOT, configured))


DEFAULT_TEMPLATE_DIR = _resolve_templates_dir()
DEFAULT_MODULE_DIR = str(pathlib.Path(ROOT) / '模块库_demo')
MODULE_BACKUP_DIR = str(pathlib.Path(ROOT) / '模块库备份')
THUMBNAIL_DIR = str(pathlib.Path(MODULE_BACKUP_DIR) / '缩略图')


def _sync_modules_from_directory(source=None):
    """以指定来源目录实际 .docx 文件为准，自动同步 manifest 与 SQLite。"""
    item = sources_cfg.resolve_or_default(source)
    if not item['available']:
        return None
    with module_ops.ADMIN_LOCK:
        try:
            records = load_module_catalog(item['dir'], template_dir=DEFAULT_TEMPLATE_DIR)
            return db.sync_modules(records, item['id'])
        except Exception as exc:
            print(f"[modules] 模块库目录同步失败({item['id']}): {exc}", file=sys.stderr)
            return None


def _effective_source_id(user: dict, requested_source: str = '') -> str:
    """团队成员锁定在默认来源，不允许切换其他来源；超管可自由切换。"""
    default_id = sources_cfg.default_source_id()
    req = str(requested_source or '').strip()
    if user['role'] != 'admin':
        if req and req != default_id:
            raise HTTPException(403, '普通成员仅可使用默认团队模块库')
        return default_id
    return req or default_id


def _module_item(source):
    """解析来源参数；未知来源直接 400，不可达返回 503。"""
    item = sources_cfg.resolve(source)
    if item is None:
        raise HTTPException(400, f"未知模块库来源: {source}")
    if not item['available']:
        raise HTTPException(503, f"模块库不可用：{item['name']}（目录不可访问，请检查网盘是否已连接）")
    return item


def _require_module_maintain(user: dict, name: str, source_id: str) -> dict:
    detail = db.module_detail(name, source_id)
    if not detail:
        raise HTTPException(404, f"模块不存在: {name}")
    if not auth.can_maintain_module(user, detail['module']):
        raise HTTPException(403, f"仅超级管理员或该模块维护人（{detail['module'].get('keeper') or '未指定'}）可维护此模块")
    return detail


@app.on_event("startup")
def startup():
    db.init_db()
    auth.ensure_default_admin()
    _sync_modules_from_directory(sources_cfg.default_source_id())


# ---- 请求模型 ----
class LoginIn(BaseModel):
    username: str
    password: str


class PasswordChangeIn(BaseModel):
    old_password: str = ''
    new_password: str


class UserCreateIn(BaseModel):
    username: str
    display_name: str
    role: str = 'member'
    password: str = ''


class UserUpdateIn(BaseModel):
    display_name: str | None = None
    role: str | None = None
    is_active: bool | None = None
    sync_modules: bool = True


class TransferModulesIn(BaseModel):
    module_names: list[str]
    target_keeper: str
    source: str = ''


class VersionIn(BaseModel):
    version: str
    keeper: str = ''
    log: str = ''
    file: str = ''


class RenameIn(BaseModel):
    name: str


class MetaIn(BaseModel):
    category: str | None = None
    keeper: str | None = None
    summary: str | None = None
    match_title: str | None = None


class FillIn(BaseModel):
    template: str
    tag: str = ''
    module_dir: str = DEFAULT_MODULE_DIR
    out_dir: str = str(pathlib.Path(ROOT) / 'outputs')
    modules: list[str] | None = None
    source: str = ''


class BatchIn(BaseModel):
    templates: list[str]
    module_dir: str = DEFAULT_MODULE_DIR
    out_dir: str = str(pathlib.Path(ROOT) / 'outputs')
    modules: list[str] | None = None
    source: str = ''


class PreviewIn(BaseModel):
    templates: list[str] = []
    modules: list[str] | None = None
    source: str = ''


# ---- 认证接口 ----
@app.post("/api/auth/login")
def login(body: LoginIn, request: Request, response: Response):
    username = str(body.username or '').strip().lower()
    password = str(body.password or '')
    if not username or not password:
        raise HTTPException(400, '请输入账号和密码')
    ip = auth.client_ip(request)
    auth.check_rate_limit(ip, username)
    user = db.get_user_by_username(username)
    if not user or not auth.verify_password(password, user['password_hash']):
        remaining, locked = auth.record_login_failure(ip, username)
        if locked:
            raise HTTPException(
                429,
                detail={
                    'code': 'TOO_MANY_ATTEMPTS',
                    'message': f'登录失败次数过多，请 {locked} 秒后重试',
                    'retry_after': locked,
                },
            )
        raise HTTPException(
            401,
            detail={
                'code': 'INVALID_CREDENTIALS',
                'message': f'账号或密码错误（还可尝试 {remaining} 次）',
                'remaining': remaining,
            },
        )
    if not user['is_active']:
        raise HTTPException(403, '该账号已被停用，请联系超级管理员')
    auth.clear_login_failures(ip, username)
    db.update_last_login(user['id'])
    token, _ = auth.create_session_token(user['id'])
    auth.set_session_cookie(response, token)
    refreshed = db.get_user_by_id(user['id'])
    return {'user': auth.sanitize_user(refreshed)}


@app.post("/api/auth/logout")
def logout(request: Request, response: Response):
    token = request.cookies.get(auth.COOKIE_NAME)
    if token:
        db.delete_session(auth.hash_token(token))
    auth.clear_session_cookie(response)
    return {'ok': True}


@app.get("/api/auth/me")
def me(user: dict = Depends(auth.require_user_allow_pw_change)):
    return {'user': user}


@app.post("/api/auth/password")
def change_password(
    body: PasswordChangeIn,
    response: Response,
    user: dict = Depends(auth.require_user_allow_pw_change),
):
    raw_user = db.get_user_by_id(user['id'])
    if not raw_user:
        raise HTTPException(401, '账号不存在')
    if not raw_user['must_change_password']:
        if not body.old_password or not auth.verify_password(body.old_password, raw_user['password_hash']):
            raise HTTPException(400, '原密码不正确')
    try:
        new_pw = auth.validate_password(body.new_password)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    if auth.verify_password(new_pw, raw_user['password_hash']):
        raise HTTPException(400, '新密码不能与原密码相同')
    db.update_user_password(user['id'], auth.hash_password(new_pw), must_change_password=0)
    db.delete_user_sessions(user['id'])
    token, _ = auth.create_session_token(user['id'])
    auth.set_session_cookie(response, token)
    refreshed = db.get_user_by_id(user['id'])
    return {'ok': True, 'user': auth.sanitize_user(refreshed)}


# ---- 健康检查与来源 ----
@app.get("/api/health")
def health(request: Request, source: str = ''):
    user = auth.get_optional_user(request)
    if not user:
        return {"status": "ok"}
    default_id = sources_cfg.default_source_id()
    target_source = source if user['role'] == 'admin' else default_id
    item = sources_cfg.resolve_or_default(target_source)
    _sync_modules_from_directory(item['id'])
    all_srcs = sources_cfg.all_sources()
    visible_sources = all_srcs if user['role'] == 'admin' else [s for s in all_srcs if s['id'] == default_id]
    return {
        "status": "ok",
        "modules": len(db.all_modules(item['id'])),
        "source": item['id'],
        "sources": [{'id': s['id'], 'name': s['name'], 'available': s['available'], 'dir': s['dir']}
                    for s in visible_sources],
    }


@app.get("/api/sources")
def source_list(_admin: dict = Depends(auth.require_admin)):
    """列出所有模块库来源及可用状态（仅超级管理员）。"""
    result = []
    for item in sources_cfg.all_sources():
        info = {
            'id': item['id'], 'name': item['name'], 'type': item['type'],
            'dir': item['dir'], 'available': item['available'],
            'modules': 0, 'default': item['id'] == sources_cfg.default_source_id(),
        }
        if item['available']:
            _sync_modules_from_directory(item['id'])
            info['modules'] = len(db.all_modules(item['id']))
        result.append(info)
    return {'default': sources_cfg.default_source_id(), 'items': result}


# ---- 超级管理员：用户管理与模块转交 ----
@app.get("/api/admin/users")
def admin_list_users(source: str = '', _admin: dict = Depends(auth.require_admin)):
    item = sources_cfg.resolve_or_default(source)
    if item['available']:
        _sync_modules_from_directory(item['id'])
    mod_rows = db.all_modules(item['id'])
    count_by_keeper = {}
    unassigned_count = 0
    for m in mod_rows:
        k = str(m.get('keeper') or '').strip()
        if not k or k == '待指定':
            unassigned_count += 1
        else:
            count_by_keeper[k] = count_by_keeper.get(k, 0) + 1
    users = []
    known_names = set()
    for u in db.list_users():
        clean = auth.sanitize_user(u)
        known_names.add(clean['display_name'])
        clean['module_count'] = count_by_keeper.get(clean['display_name'], 0)
        users.append(clean)
    unlinked_keepers = [
        {'name': k, 'module_count': c}
        for k, c in sorted(count_by_keeper.items(), key=lambda pair: (-pair[1], pair[0]))
        if k not in known_names
    ]
    return {
        'source': item['id'],
        'items': users,
        'unlinked_keepers': unlinked_keepers,
        'unassigned_count': unassigned_count,
    }


@app.post("/api/admin/users")
def admin_create_user(body: UserCreateIn, _admin: dict = Depends(auth.require_admin)):
    try:
        username = auth.validate_username(body.username)
        display_name = auth.validate_display_name(body.display_name)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    role = str(body.role or 'member').strip()
    if role not in ('admin', 'member'):
        raise HTTPException(400, '角色仅支持 admin 或 member')
    raw_password = str(body.password or '').strip()
    if raw_password:
        try:
            password = auth.validate_password(raw_password)
        except ValueError as exc:
            raise HTTPException(400, str(exc))
    else:
        password = auth.generate_password(12)
    try:
        created = db.create_user(
            username=username,
            display_name=display_name,
            password_hash=auth.hash_password(password),
            role=role,
            is_active=1,
            must_change_password=1,
        )
    except sqlite3.IntegrityError:
        if db.get_user_by_username(username):
            raise HTTPException(409, f'登录账号已存在：{username}')
        raise HTTPException(409, f'展示姓名已存在：{display_name}')
    return {'user': auth.sanitize_user(created), 'initial_password': password}


@app.patch("/api/admin/users/{user_id}")
def admin_update_user(
    user_id: int,
    body: UserUpdateIn,
    source: str = '',
    admin: dict = Depends(auth.require_admin),
):
    target = db.get_user_by_id(user_id)
    if not target:
        raise HTTPException(404, '用户不存在')
    updates = {}
    old_display_name = target['display_name']
    if body.display_name is not None:
        try:
            new_display = auth.validate_display_name(body.display_name)
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        if new_display != old_display_name:
            updates['display_name'] = new_display
    if body.role is not None:
        if body.role not in ('admin', 'member'):
            raise HTTPException(400, '角色仅支持 admin 或 member')
        if body.role != target['role']:
            updates['role'] = body.role
    if body.is_active is not None:
        if bool(body.is_active) != bool(target['is_active']):
            updates['is_active'] = 1 if body.is_active else 0

    new_role = updates.get('role', target['role'])
    new_active = updates.get('is_active', target['is_active'])
    if target['role'] == 'admin' and target['is_active'] and (new_role != 'admin' or not new_active):
        if db.count_active_admins() <= 1:
            raise HTTPException(409, '不能停用或降级最后一个启用中的超级管理员')

    try:
        updated = db.update_user(user_id, updates)
    except sqlite3.IntegrityError:
        raise HTTPException(409, f"展示姓名已存在：{updates.get('display_name', '')}")

    if 'is_active' in updates and not updates['is_active']:
        db.delete_user_sessions(user_id)

    synced_count = 0
    if 'display_name' in updates and body.sync_modules:
        item = sources_cfg.resolve_or_default(source)
        if item['available']:
            _sync_modules_from_directory(item['id'])
            owned = [m['name'] for m in db.all_modules(item['id']) if (m.get('keeper') or '').strip() == old_display_name]
            if owned:
                st, _, res = module_ops.transfer_modules(
                    item['dir'], item['backup'], DEFAULT_TEMPLATE_DIR,
                    owned, updates['display_name'], item['id'], admin['display_name'],
                )
                if st == 'ok' and res:
                    synced_count = res['count']

    return {'user': auth.sanitize_user(updated), 'synced_modules': synced_count}


@app.post("/api/admin/users/{user_id}/reset-password")
def admin_reset_password(user_id: int, _admin: dict = Depends(auth.require_admin)):
    target = db.get_user_by_id(user_id)
    if not target:
        raise HTTPException(404, '用户不存在')
    new_password = auth.generate_password(12)
    updated = db.update_user_password(user_id, auth.hash_password(new_password), must_change_password=1)
    db.delete_user_sessions(user_id)
    return {'user': auth.sanitize_user(updated), 'initial_password': new_password}


@app.post("/api/admin/modules/transfer")
def admin_transfer_modules(body: TransferModulesIn, admin: dict = Depends(auth.require_admin)):
    item = _module_item(body.source or sources_cfg.default_source_id())
    status, message, data = module_ops.transfer_modules(
        item['dir'], item['backup'], DEFAULT_TEMPLATE_DIR,
        body.module_names, body.target_keeper, item['id'], admin['display_name'],
    )
    if status == 'invalid':
        raise HTTPException(400, message)
    if status == 'not_found':
        raise HTTPException(404, message)
    if status == 'missing_file':
        raise HTTPException(409, message)
    if status == 'error':
        raise HTTPException(500, message)
    return {'ok': True, **data}


# ---- 模块库检索与维护 ----
def _norm(s: str) -> str:
    """归一化：去空白、去 .docx 后缀、小写（便于比对）。"""
    s = ''.join(str(s or '').split())
    if s.lower().endswith('.docx'):
        s = s[:-5]
    return s.lower()


def _is_subseq(q: str, field: str) -> bool:
    """q 是否为 field 的保序子序列（允许中间漏字/多字，如 '技术评标准' 命中 '技术评分标准'）。"""
    it = iter(field)
    return all(ch in it for ch in q)


def _match_score(q: str, field: str) -> float:
    """单字段匹配分：完全=1.0 / 前缀=0.9 / 连续子串=0.8 / 保序模糊=0.7 / 兜底用相似度降序。"""
    if not field:
        return 0.0
    if q == field:
        return 1.0
    if field.startswith(q):
        return 0.9
    if q in field:
        return 0.8
    if _is_subseq(q, field):
        return 0.7
    return difflib.SequenceMatcher(None, q, field).ratio()


@app.get("/api/modules")
def modules(
    q: str = '', category: str = '', keeper: str = '', source: str = '',
    user: dict = Depends(auth.require_user),
):
    sid = _effective_source_id(user, source)
    item = sources_cfg.resolve_or_default(sid)
    _sync_modules_from_directory(item['id'])
    rows = db.all_modules(item['id'])
    if q:
        qn = _norm(q)
        scored = []
        for r in rows:
            score = _match_score(qn, _norm(r.get('name', '')))
            if score >= 0.6:
                scored.append((score, r))
        scored.sort(key=lambda t: (-t[0], t[1].get('sort_order', 9999), t[1]['id']))
        rows = [r for _, r in scored]
    if category:
        rows = [r for r in rows if r['category'] == category]
    if keeper:
        rows = [r for r in rows if r['keeper'] == keeper]
    return {"total": len(rows), "items": rows}


@app.get("/api/modules/categories")
def categories(source: str = '', user: dict = Depends(auth.require_user)):
    sid = _effective_source_id(user, source)
    item = sources_cfg.resolve_or_default(sid)
    _sync_modules_from_directory(item['id'])
    rows = db.all_modules(item['id'])
    cats = []
    for r in rows:
        if r['category'] and r['category'] not in cats:
            cats.append(r['category'])
    return cats


@app.get("/api/modules/keepers")
def keepers(source: str = '', user: dict = Depends(auth.require_user)):
    sid = _effective_source_id(user, source)
    item = sources_cfg.resolve_or_default(sid)
    _sync_modules_from_directory(item['id'])
    rows = db.all_modules(item['id'])
    ks = []
    for r in rows:
        if r['keeper'] and r['keeper'] not in ks:
            ks.append(r['keeper'])
    return ks


@app.post("/api/modules")
async def create_module(
    request: Request, name: str = '', category: str = '', keeper: str = '', summary: str = '',
    filename: str = '', source: str = '', _admin: dict = Depends(auth.require_admin),
):
    item = _module_item(source or sources_cfg.default_source_id())
    incoming = module_ops.incoming_dir(item['backup']) / f'{uuid.uuid4().hex}.upload'
    total = 0
    try:
        with open(incoming, 'wb') as out:
            async for chunk in request.stream():
                if not chunk:
                    continue
                total += len(chunk)
                if total > 512 * 1024 * 1024:
                    raise HTTPException(413, '模块文件不能超过 512 MB')
                out.write(chunk)
        if total == 0:
            raise HTTPException(400, '请选择要上传的模块文件')
        status, message, d = module_ops.add_module(
            item['dir'], item['backup'], DEFAULT_TEMPLATE_DIR,
            name, category, keeper, summary, incoming, filename, item['id'],
        )
    finally:
        if incoming.exists():
            incoming.unlink()
    if status == 'invalid':
        raise HTTPException(400, message)
    if status in ('exists', 'missing_file'):
        raise HTTPException(409, message)
    if status == 'error':
        raise HTTPException(500, message)
    return d


@app.delete("/api/modules/{name}")
def delete_module(name: str, source: str = '', _admin: dict = Depends(auth.require_admin)):
    item = _module_item(source or sources_cfg.default_source_id())
    status, message, data = module_ops.delete_module(
        item['dir'], item['backup'], DEFAULT_TEMPLATE_DIR, os.path.join(THUMBNAIL_DIR, item['id']), name, item['id'],
    )
    if status == 'not_found':
        raise HTTPException(404, message)
    if status == 'missing_file':
        raise HTTPException(409, message)
    if status == 'error':
        raise HTTPException(500, message)
    return {'ok': True, **data}


@app.get("/api/modules/{name}")
def detail(name: str, source: str = '', user: dict = Depends(auth.require_user)):
    sid = _effective_source_id(user, source)
    item = _module_item(sid)
    d = module_ops.detail_payload(name, item['backup'], item['id'])
    if not d:
        raise HTTPException(404, f"模块不存在: {name}")
    return d


@app.patch("/api/modules/{name}/rename")
def rename_module(name: str, body: RenameIn, source: str = '', _admin: dict = Depends(auth.require_admin)):
    item = _module_item(source or sources_cfg.default_source_id())
    status, message, d = module_ops.rename_module(
        item['dir'], item['backup'], DEFAULT_TEMPLATE_DIR, name, body.name, item['id'],
    )
    if status == 'invalid':
        raise HTTPException(400, message)
    if status == 'not_found':
        raise HTTPException(404, message)
    if status in ('exists', 'unchanged'):
        raise HTTPException(409, message or '模块名称未变化')
    if status == 'missing_file':
        raise HTTPException(409, message)
    return d


@app.patch("/api/modules/{name}/meta")
def update_module_meta(name: str, body: MetaIn, source: str = '', user: dict = Depends(auth.require_user)):
    sid = _effective_source_id(user, source)
    item = _module_item(sid)
    _require_module_maintain(user, name, item['id'])
    updates = body.model_dump(exclude_none=True)
    if not updates:
        raise HTTPException(400, '没有需要更新的字段')
    if user['role'] != 'admin' and ('keeper' in updates or 'match_title' in updates):
        raise HTTPException(403, '仅超级管理员可修改维护人或匹配标题')
    status, message, d = module_ops.update_module_meta(
        item['dir'], item['backup'], DEFAULT_TEMPLATE_DIR, name, updates, item['id'],
    )
    if status == 'invalid':
        raise HTTPException(400, message)
    if status == 'not_found':
        raise HTTPException(404, message)
    if status == 'missing_file':
        raise HTTPException(409, message)
    if status == 'error':
        raise HTTPException(500, message)
    return d


@app.post("/api/modules/{name}/versions/upload")
async def upload_version(
    name: str, request: Request, version: str = '', keeper: str = '', log: str = '',
    filename: str = '', source: str = '', user: dict = Depends(auth.require_user),
):
    sid = _effective_source_id(user, source)
    item = _module_item(sid)
    _require_module_maintain(user, name, item['id'])
    # 后端强制将操作人/keeper 写入当前登录用户，忽略前端伪造
    effective_keeper = user['display_name']
    incoming = module_ops.incoming_dir(item['backup']) / f'{uuid.uuid4().hex}.upload'
    total = 0
    try:
        with open(incoming, 'wb') as out:
            async for chunk in request.stream():
                if not chunk:
                    continue
                total += len(chunk)
                if total > 512 * 1024 * 1024:
                    raise HTTPException(413, '模块文件不能超过 512 MB')
                out.write(chunk)
        if total == 0:
            raise HTTPException(400, '请选择要上传的模块文件')
        status, message, d = module_ops.upload_module_file(
            item['dir'], item['backup'], DEFAULT_TEMPLATE_DIR,
            name, version, effective_keeper, log, incoming, filename, item['id'],
        )
    finally:
        if incoming.exists():
            incoming.unlink()
    if status == 'invalid':
        raise HTTPException(400, message)
    if status == 'not_found':
        raise HTTPException(404, message)
    if status in ('duplicate', 'missing_file'):
        raise HTTPException(409, message)
    return d


@app.post("/api/modules/{name}/rollback")
def rollback_module(name: str, source: str = '', user: dict = Depends(auth.require_user)):
    sid = _effective_source_id(user, source)
    item = _module_item(sid)
    _require_module_maintain(user, name, item['id'])
    status, message, d = module_ops.rollback_module(
        item['dir'], item['backup'], DEFAULT_TEMPLATE_DIR, name, item['id'],
    )
    if status == 'not_found':
        raise HTTPException(404, message)
    if status == 'no_backup':
        raise HTTPException(409, message)
    if status == 'missing_file':
        raise HTTPException(409, message)
    return d


@app.get("/api/modules/{name}/thumbnail")
def module_thumbnail(name: str, source: str = '', user: dict = Depends(auth.require_user)):
    sid = _effective_source_id(user, source)
    item = _module_item(sid)
    _sync_modules_from_directory(item['id'])
    module = next((row for row in db.all_modules(item['id']) if row['name'] == name), None)
    if not module:
        raise HTTPException(404, f"模块不存在: {name}")
    try:
        path = module_ops.module_thumbnail(item['dir'], os.path.join(THUMBNAIL_DIR, item['id']), module)
    except Exception as exc:
        raise HTTPException(503, f'缩略图暂不可用: {exc}')
    return FileResponse(path, media_type='image/png', headers={'Cache-Control': 'no-store'})


@app.post("/api/modules/{name}/versions")
def add_version(name: str, body: VersionIn, source: str = '', user: dict = Depends(auth.require_user)):
    sid = _effective_source_id(user, source)
    _require_module_maintain(user, name, sid)
    try:
        db.add_version(name, body.version, user['display_name'], body.log, body.file, sid)
    except KeyError:
        raise HTTPException(404, f"模块不存在: {name}")
    return {"ok": True, "name": name, "version": body.version}


# ---- 引擎回填联动（Step1 流水线后台任务）----
def _derive_tags(templates):
    """批量任务的 tag 从文件名自动推导（优先取“包05”这样的包号），冲突时加序号。"""
    used = set()
    tags = []
    for t in templates:
        stem = os.path.splitext(os.path.basename(t))[0]
        m = re.search(r'包\s*([0-9A-Za-z一二三四五六七八九十]+)', stem)
        base = (f'包{m.group(1)}' if m else stem).strip() or 'task'
        base = base[:60]
        tag = base
        i = 2
        while tag in used:
            tag = f'{base[:56]}_{i}'
            i += 1
        used.add(tag)
        tags.append(tag)
    return tags


def _normalize_modules(modules):
    if modules is None:
        return None
    names = list(dict.fromkeys(str(name).strip() for name in modules if str(name).strip()))
    if not names:
        raise HTTPException(400, "请至少选择一个填充模块")
    return names


def _resolve_out_dir(value):
    """成稿输出目录：相对路径统一相对项目根目录解析。"""
    out_dir = str(value or '').strip() or str(pathlib.Path(ROOT) / 'outputs')
    return out_dir if os.path.isabs(out_dir) else os.path.abspath(os.path.join(ROOT, out_dir))


@app.get("/api/templates")
def templates(dir: str = '', _user: dict = Depends(auth.require_user)):
    d = dir or str(DEFAULT_TEMPLATE_DIR)
    d = d if os.path.isabs(d) else os.path.join(ROOT, d)
    files = []
    if os.path.isdir(d):
        files = sorted(f for f in os.listdir(d) if f.lower().endswith('.docx'))
    return {"dir": d, "exists": os.path.isdir(d), "items": files}


@app.get("/api/fill/history")
def fill_history(_user: dict = Depends(auth.require_user)):
    return filljobs.list_jobs()


@app.post("/api/fill")
def fill(body: FillIn, user: dict = Depends(auth.require_user)):
    if not os.path.isfile(body.template):
        raise HTTPException(404, f"模板不存在: {body.template}")
    sid = _effective_source_id(user, body.source)
    item = _module_item(sid)
    tag = body.tag.strip() or _derive_tags([body.template])[0]
    modules = _normalize_modules(body.modules)
    out_dir = _resolve_out_dir(body.out_dir)
    job = filljobs.start(
        body.template, item['dir'], out_dir, tag,
        modules=modules, source=item['id'],
        created_by_id=user['id'], created_by_name=user['display_name'],
    )
    return job


@app.post("/api/fill/batch")
def fill_batch(body: BatchIn, user: dict = Depends(auth.require_user)):
    templates = [t for t in body.templates if t]
    if not templates:
        raise HTTPException(400, "未选择模板")
    sid = _effective_source_id(user, body.source)
    item = _module_item(sid)
    for t in templates:
        if not os.path.isfile(t):
            raise HTTPException(404, f"模板不存在: {t}")
    modules = _normalize_modules(body.modules)
    out_dir = _resolve_out_dir(body.out_dir)
    jobs = []
    for t, tag in zip(templates, _derive_tags(templates)):
        jobs.append(filljobs.start(
            t, item['dir'], out_dir, tag,
            modules=modules, source=item['id'],
            created_by_id=user['id'], created_by_name=user['display_name'],
        ))
    return {"jobs": jobs}


@app.post("/api/fill/preview")
def fill_preview(body: PreviewIn, user: dict = Depends(auth.require_user)):
    templates = [t for t in body.templates if t]
    if not templates:
        raise HTTPException(400, "未选择模板")
    sid = _effective_source_id(user, body.source)
    item = _module_item(sid)
    modules = _normalize_modules(body.modules)
    from engine.pipeline import preview as preview_pipeline
    items = []
    for t in templates:
        if not os.path.isfile(t):
            raise HTTPException(404, f"模板不存在: {t}")
        items.append(preview_pipeline(t, item['dir'], modules=modules))
    return {"items": items}


@app.post("/api/fill/{job_id}/cancel")
def fill_cancel(job_id: str, user: dict = Depends(auth.require_user)):
    existing = filljobs.get(job_id)
    if not existing:
        raise HTTPException(404, f"任务不存在: {job_id}")
    if user['role'] != 'admin' and existing.get('created_by_id') != user['id']:
        raise HTTPException(403, '仅任务发起人或超级管理员可取消该任务')
    job, err = filljobs.cancel(job_id)
    if err == "not_found":
        raise HTTPException(404, f"任务不存在: {job_id}")
    if err == "not_queued":
        raise HTTPException(409, "只有排队中的任务可以取消")
    return job


@app.delete("/api/fill/{job_id}")
def fill_delete(job_id: str, user: dict = Depends(auth.require_user)):
    existing = filljobs.get(job_id)
    if not existing:
        raise HTTPException(404, f"任务不存在: {job_id}")
    if user['role'] != 'admin' and existing.get('created_by_id') != user['id']:
        raise HTTPException(403, '仅任务发起人或超级管理员可删除该任务记录')
    job, err = filljobs.delete(job_id)
    if err == "not_found":
        raise HTTPException(404, f"任务不存在: {job_id}")
    if err == "active":
        raise HTTPException(409, "排队中或运行中的任务不能删除")
    return {"ok": True, "id": job_id}


@app.get("/api/fill/{job_id}")
def fill_status(job_id: str, _user: dict = Depends(auth.require_user)):
    job = filljobs.get(job_id)
    if not job:
        raise HTTPException(404, f"任务不存在: {job_id}")
    return job


def _fill_output(job_id, kind):
    job = filljobs.get(job_id)
    if not job:
        raise HTTPException(404, f"任务不存在: {job_id}")
    if job.get('state') != 'done':
        raise HTTPException(409, '任务尚未完成，暂不能下载文件')
    out_dir = os.path.realpath(_resolve_out_dir(job.get('out_dir')))
    tag = str(job.get('tag') or '')
    if kind == 'docx':
        candidate = job.get('out_docx') or os.path.join(out_dir, f'成稿_{tag}.docx')
        media = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
    elif kind == 'report':
        candidate = job.get('out_report') or os.path.join(out_dir, f'检查报告_{tag}.md')
        media = 'text/markdown; charset=utf-8'
    elif kind == 'json':
        candidate = job.get('out_json') or os.path.join(out_dir, f'检查报告_{tag}.json')
        media = 'application/json'
    else:
        raise HTTPException(400, '仅支持下载 docx / report / json')
    real = os.path.realpath(candidate)
    if os.path.commonpath([out_dir, real]) != out_dir:
        raise HTTPException(400, '输出文件不在任务目录内')
    if not os.path.isfile(real):
        raise HTTPException(404, '成稿或检查报告尚未生成')
    return job, real, media


@app.get("/api/fill/{job_id}/download")
def fill_download(job_id: str, kind: str = 'docx', _user: dict = Depends(auth.require_user)):
    _, path, media = _fill_output(job_id, kind)
    return FileResponse(path, media_type=media, filename=os.path.basename(path))


@app.post("/api/fill/{job_id}/reveal")
def fill_reveal(job_id: str, _user: dict = Depends(auth.require_user)):
    if sys.platform != 'darwin':
        raise HTTPException(501, '仅支持 macOS Finder 定位')
    _, path, _ = _fill_output(job_id, 'docx')
    subprocess.Popen(['open', '-R', path])
    return {'ok': True, 'path': path}


# ---- 单端口托管前端（生产构建 dist），避免前端 dev 进程单独常驻 ----
_DIST = pathlib.Path(ROOT) / 'frontend' / 'dist'
if _DIST.exists():
    app.mount('/', StaticFiles(directory=str(_DIST), html=True), name='web')
