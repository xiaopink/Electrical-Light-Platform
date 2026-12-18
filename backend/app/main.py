"""FastAPI 入口：模块库管理接口（Step2）。"""
import difflib
import os
import re
import subprocess
import sys
import uuid
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel
import app.database as db
import app.sources as sources_cfg

app = FastAPI(title="电网标书模块库管理", version="0.11.0")

# 前端 dev server (Vite :5173) 跨域访问 API (:8010)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.on_event("startup")
def startup():
    db.init_db()
    _sync_modules_from_directory(sources_cfg.default_source_id())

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

@app.get("/api/health")
def health(source: str = ''):
    item = sources_cfg.resolve_or_default(source)
    _sync_modules_from_directory(item['id'])
    return {
        "status": "ok",
        "modules": len(db.all_modules(item['id'])),
        "source": item['id'],
        "sources": [{'id': s['id'], 'name': s['name'], 'available': s['available'], 'dir': s['dir']}
                   for s in sources_cfg.all_sources()],
    }


@app.get("/api/sources")
def source_list():
    """列出所有模块库来源及可用状态（网盘未挂载时 available=False）。"""
    result = []
    for item in sources_cfg.all_sources():
        info = {'id': item['id'], 'name': item['name'], 'type': item['type'],
               'dir': item['dir'], 'available': item['available'],
               'modules': 0, 'default': item['id'] == sources_cfg.default_source_id()}
        if item['available']:
            _sync_modules_from_directory(item['id'])
            info['modules'] = len(db.all_modules(item['id']))
        result.append(info)
    return {'default': sources_cfg.default_source_id(), 'items': result}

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
def modules(q: str = '', category: str = '', keeper: str = '', source: str = ''):
    item = sources_cfg.resolve_or_default(source)
    _sync_modules_from_directory(item['id'])
    rows = db.all_modules(item['id'])
    if q:
        qn = _norm(q)
        scored = []
        for r in rows:
            # 只针对「模块名称」检索；支持模糊（漏字/错字/保序子序列）
            score = _match_score(qn, _norm(r.get('name', '')))
            if score >= 0.6:
                scored.append((score, r))
        # 按分数降序、同分按 id 升序
        scored.sort(key=lambda t: (-t[0], t[1].get('sort_order', 9999), t[1]['id']))
        rows = [r for _, r in scored]
    if category:
        rows = [r for r in rows if r['category'] == category]
    if keeper:
        rows = [r for r in rows if r['keeper'] == keeper]
    return {"total": len(rows), "items": rows}

@app.get("/api/modules/categories")
def categories(source: str = ''):
    item = sources_cfg.resolve_or_default(source)
    _sync_modules_from_directory(item['id'])
    rows = db.all_modules(item['id'])
    cats = []
    for r in rows:
        if r['category'] and r['category'] not in cats:
            cats.append(r['category'])
    return cats

@app.get("/api/modules/keepers")
def keepers(source: str = ''):
    item = sources_cfg.resolve_or_default(source)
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
    filename: str = '', source: str = '',
):
    item = _module_item(source)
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
def delete_module(name: str, source: str = ''):
    item = _module_item(source)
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
def detail(name: str, source: str = ''):
    item = _module_item(source)
    d = module_ops.detail_payload(name, item['backup'], item['id'])
    if not d:
        raise HTTPException(404, f"模块不存在: {name}")
    return d

@app.patch("/api/modules/{name}/rename")
def rename_module(name: str, body: RenameIn, source: str = ''):
    item = _module_item(source)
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
def update_module_meta(name: str, body: MetaIn, source: str = ''):
    item = _module_item(source)
    updates = body.model_dump(exclude_none=True)
    if not updates:
        raise HTTPException(400, '没有需要更新的字段')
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
    name: str, request: Request, version: str = '', keeper: str = '', log: str = '', filename: str = '', source: str = '',
):
    item = _module_item(source)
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
            name, version, keeper, log, incoming, filename, item['id'],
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
def rollback_module(name: str, source: str = ''):
    item = _module_item(source)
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
def module_thumbnail(name: str, source: str = ''):
    item = _module_item(source)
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
def add_version(name: str, body: VersionIn, source: str = ''):
    try:
        db.add_version(name, body.version, body.keeper, body.log, body.file, sources_cfg.resolve_or_default(source)['id'])
    except KeyError:
        raise HTTPException(404, f"模块不存在: {name}")
    return {"ok": True, "name": name, "version": body.version}

# ---- 引擎回填联动（Step1 流水线后台任务）----
import sys as _sys, pathlib
ROOT = str(pathlib.Path(__file__).resolve().parents[2])
if ROOT not in _sys.path:
    _sys.path.insert(0, ROOT)
import app.filljobs as filljobs
import app.module_ops as module_ops
from engine.module_catalog import load_module_manifest as load_module_catalog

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
            print(f"[modules] 模块库目录同步失败({item['id']}): {exc}", file=_sys.stderr)
            return None


def _module_item(source):
    """解析来源参数；未知来源直接 400。"""
    item = sources_cfg.resolve(source)
    if item is None:
        raise HTTPException(400, f"未知模块库来源: {source}")
    if not item['available']:
        raise HTTPException(503, f"模块库不可用：{item['name']}（目录不可访问，请检查网盘是否已连接）")
    return item

class FillIn(BaseModel):
    template: str                    # 模板 .docx 路径
    tag: str = ''                    # 包名/标识；留空时从文件名推导
    module_dir: str = DEFAULT_MODULE_DIR
    out_dir: str = str(pathlib.Path(ROOT) / 'outputs')
    modules: list[str] | None = None  # None=使用全部模块；列表=仅使用勾选模块
    source: str = ''                 # 模块库来源（local/cloud）；留空=默认来源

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
def templates(dir: str = ''):
    d = dir or str(DEFAULT_TEMPLATE_DIR)
    d = d if os.path.isabs(d) else os.path.join(ROOT, d)
    files = []
    if os.path.isdir(d):
        files = sorted(f for f in os.listdir(d) if f.lower().endswith('.docx'))
    return {"dir": d, "exists": os.path.isdir(d), "items": files}

@app.get("/api/fill/history")
def fill_history():
    return filljobs.list_jobs()

@app.post("/api/fill")
def fill(body: FillIn):
    if not os.path.isfile(body.template):
        raise HTTPException(404, f"模板不存在: {body.template}")
    item = _module_item(body.source or sources_cfg.default_source_id())
    tag = body.tag.strip() or _derive_tags([body.template])[0]
    modules = _normalize_modules(body.modules)
    out_dir = _resolve_out_dir(body.out_dir)
    job = filljobs.start(body.template, item['dir'], out_dir, tag, modules=modules, source=item['id'])
    return job

@app.post("/api/fill/batch")
def fill_batch(body: BatchIn):
    templates = [t for t in body.templates if t]
    if not templates:
        raise HTTPException(400, "未选择模板")
    item = _module_item(body.source or sources_cfg.default_source_id())
    for t in templates:
        if not os.path.isfile(t):
            raise HTTPException(404, f"模板不存在: {t}")
    modules = _normalize_modules(body.modules)
    out_dir = _resolve_out_dir(body.out_dir)
    jobs = []
    for t, tag in zip(templates, _derive_tags(templates)):
        jobs.append(filljobs.start(t, item['dir'], out_dir, tag, modules=modules, source=item['id']))
    return {"jobs": jobs}

@app.post("/api/fill/preview")
def fill_preview(body: PreviewIn):
    templates = [t for t in body.templates if t]
    if not templates:
        raise HTTPException(400, "未选择模板")
    item = _module_item(body.source or sources_cfg.default_source_id())
    modules = _normalize_modules(body.modules)
    from engine.pipeline import preview as preview_pipeline
    items = []
    for t in templates:
        if not os.path.isfile(t):
            raise HTTPException(404, f"模板不存在: {t}")
        items.append(preview_pipeline(t, item['dir'], modules=modules))
    return {"items": items}

@app.post("/api/fill/{job_id}/cancel")
def fill_cancel(job_id: str):
    job, err = filljobs.cancel(job_id)
    if err == "not_found":
        raise HTTPException(404, f"任务不存在: {job_id}")
    if err == "not_queued":
        raise HTTPException(409, "只有排队中的任务可以取消")
    return job

@app.delete("/api/fill/{job_id}")
def fill_delete(job_id: str):
    job, err = filljobs.delete(job_id)
    if err == "not_found":
        raise HTTPException(404, f"任务不存在: {job_id}")
    if err == "active":
        raise HTTPException(409, "排队中或运行中的任务不能删除")
    return {"ok": True, "id": job_id}

@app.get("/api/fill/{job_id}")
def fill_status(job_id: str):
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
def fill_download(job_id: str, kind: str = 'docx'):
    _, path, media = _fill_output(job_id, kind)
    return FileResponse(path, media_type=media, filename=os.path.basename(path))

@app.post("/api/fill/{job_id}/reveal")
def fill_reveal(job_id: str):
    if sys.platform != 'darwin':
        raise HTTPException(501, '仅支持 macOS Finder 定位')
    _, path, _ = _fill_output(job_id, 'docx')
    subprocess.Popen(['open', '-R', path])
    return {'ok': True, 'path': path}

# ---- 单端口托管前端（生产构建 dist），避免前端 dev 进程单独常驻 ----
from fastapi.staticfiles import StaticFiles
_DIST = pathlib.Path(ROOT) / 'frontend' / 'dist'
if _DIST.exists():
    app.mount('/', StaticFiles(directory=str(_DIST), html=True), name='web')
