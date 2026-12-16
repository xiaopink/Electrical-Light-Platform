"""FastAPI 入口：模块库管理接口（Step2）。"""
import difflib
import os
import re
import uuid
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel
import app.database as db

app = FastAPI(title="电网标书模块库管理", version="0.7.0")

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
    _sync_modules_from_directory()

class VersionIn(BaseModel):
    version: str
    keeper: str = ''
    log: str = ''
    file: str = ''

class RenameIn(BaseModel):
    name: str

@app.get("/api/health")
def health():
    _sync_modules_from_directory()
    return {"status": "ok", "modules": len(db.all_modules())}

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
def modules(q: str = '', category: str = '', keeper: str = ''):
    _sync_modules_from_directory()
    rows = db.all_modules()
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
def categories():
    _sync_modules_from_directory()
    rows = db.all_modules()
    cats = []
    for r in rows:
        if r['category'] and r['category'] not in cats:
            cats.append(r['category'])
    return cats

@app.get("/api/modules/keepers")
def keepers():
    _sync_modules_from_directory()
    rows = db.all_modules()
    ks = []
    for r in rows:
        if r['keeper'] and r['keeper'] not in ks:
            ks.append(r['keeper'])
    return ks

@app.get("/api/modules/{name}")
def detail(name: str):
    d = module_ops.detail_payload(name, MODULE_BACKUP_DIR)
    if not d:
        raise HTTPException(404, f"模块不存在: {name}")
    return d

@app.patch("/api/modules/{name}/rename")
def rename_module(name: str, body: RenameIn):
    status, message, d = module_ops.rename_module(
        DEFAULT_MODULE_DIR, MODULE_BACKUP_DIR, DEFAULT_TEMPLATE_DIR, name, body.name,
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

@app.post("/api/modules/{name}/versions/upload")
async def upload_version(
    name: str, request: Request, version: str = '', keeper: str = '', log: str = '', filename: str = '',
):
    incoming = module_ops.incoming_dir(MODULE_BACKUP_DIR) / f'{uuid.uuid4().hex}.upload'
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
            DEFAULT_MODULE_DIR, MODULE_BACKUP_DIR, DEFAULT_TEMPLATE_DIR,
            name, version, keeper, log, incoming, filename,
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
def rollback_module(name: str):
    status, message, d = module_ops.rollback_module(
        DEFAULT_MODULE_DIR, MODULE_BACKUP_DIR, DEFAULT_TEMPLATE_DIR, name,
    )
    if status == 'not_found':
        raise HTTPException(404, message)
    if status == 'no_backup':
        raise HTTPException(409, message)
    if status == 'missing_file':
        raise HTTPException(409, message)
    return d

@app.get("/api/modules/{name}/thumbnail")
def module_thumbnail(name: str):
    _sync_modules_from_directory()
    module = next((row for row in db.all_modules() if row['name'] == name), None)
    if not module:
        raise HTTPException(404, f"模块不存在: {name}")
    try:
        path = module_ops.module_thumbnail(DEFAULT_MODULE_DIR, THUMBNAIL_DIR, module)
    except Exception as exc:
        raise HTTPException(503, f'缩略图暂不可用: {exc}')
    return FileResponse(path, media_type='image/png', headers={'Cache-Control': 'no-store'})

@app.post("/api/modules/{name}/versions")
def add_version(name: str, body: VersionIn):
    try:
        db.add_version(name, body.version, body.keeper, body.log, body.file)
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

DEFAULT_TEMPLATE_DIR = '/Users/visionwang/iCloud云盘（归档）/Documents/工作管理/投标/电网/测试/样本/技术文件初版'
DEFAULT_MODULE_DIR = str(pathlib.Path(ROOT) / '模块库_demo')
MODULE_BACKUP_DIR = str(pathlib.Path(ROOT) / '模块库备份')
THUMBNAIL_DIR = str(pathlib.Path(MODULE_BACKUP_DIR) / '缩略图')

def _sync_modules_from_directory():
    """以模块库_demo 实际 .docx 文件为准，自动同步 manifest 与 SQLite。"""
    with module_ops.ADMIN_LOCK:
        try:
            records = load_module_catalog(DEFAULT_MODULE_DIR, template_dir=DEFAULT_TEMPLATE_DIR)
            return db.sync_modules(records)
        except Exception as exc:
            print(f"[modules] 模块库目录同步失败: {exc}", file=_sys.stderr)
            return None

class FillIn(BaseModel):
    template: str                    # 模板 .docx 路径
    tag: str = ''                    # 包名/标识；留空时从文件名推导
    module_dir: str = DEFAULT_MODULE_DIR
    out_dir: str = str(pathlib.Path(ROOT) / 'outputs')
    modules: list[str] | None = None  # None=使用全部模块；列表=仅使用勾选模块

class BatchIn(BaseModel):
    templates: list[str]
    module_dir: str = DEFAULT_MODULE_DIR
    out_dir: str = str(pathlib.Path(ROOT) / 'outputs')
    modules: list[str] | None = None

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
    tag = body.tag.strip() or _derive_tags([body.template])[0]
    modules = _normalize_modules(body.modules)
    job = filljobs.start(body.template, body.module_dir, body.out_dir, tag, modules=modules)
    return job

@app.post("/api/fill/batch")
def fill_batch(body: BatchIn):
    templates = [t for t in body.templates if t]
    if not templates:
        raise HTTPException(400, "未选择模板")
    for t in templates:
        if not os.path.isfile(t):
            raise HTTPException(404, f"模板不存在: {t}")
    modules = _normalize_modules(body.modules)
    jobs = []
    for t, tag in zip(templates, _derive_tags(templates)):
        jobs.append(filljobs.start(t, body.module_dir, body.out_dir, tag, modules=modules))
    return {"jobs": jobs}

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

# ---- 单端口托管前端（生产构建 dist），避免前端 dev 进程单独常驻 ----
from fastapi.staticfiles import StaticFiles
_DIST = pathlib.Path(ROOT) / 'frontend' / 'dist'
if _DIST.exists():
    app.mount('/', StaticFiles(directory=str(_DIST), html=True), name='web')
