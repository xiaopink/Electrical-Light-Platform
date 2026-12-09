"""FastAPI 入口：模块库管理接口（Step2）。"""
import difflib
import os
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import app.database as db

app = FastAPI(title="电网标书模块库管理", version="0.1.0")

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

class VersionIn(BaseModel):
    version: str
    keeper: str = ''
    log: str = ''
    file: str = ''

@app.get("/api/health")
def health():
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
    rows = db.all_modules()
    if q:
        qn = _norm(q)
        scored = []
        for r in rows:
            # 多字段匹配：名称 / 文件名 / 分类 / 概要 / 维护人
            score = max(
                _match_score(qn, _norm(r.get('name', ''))),
                _match_score(qn, _norm(r.get('file', ''))),
                _match_score(qn, _norm(r.get('category', ''))),
                _match_score(qn, _norm(r.get('summary', ''))),
                _match_score(qn, _norm(r.get('keeper', ''))),
            )
            if score >= 0.6:
                scored.append((score, r))
        # 按分数降序、同分按 id 升序
        scored.sort(key=lambda t: (-t[0], t[1]['id']))
        rows = [r for _, r in scored]
    if category:
        rows = [r for r in rows if r['category'] == category]
    if keeper:
        rows = [r for r in rows if r['keeper'] == keeper]
    return {"total": len(rows), "items": rows}

@app.get("/api/modules/categories")
def categories():
    rows = db.all_modules()
    cats = []
    for r in rows:
        if r['category'] and r['category'] not in cats:
            cats.append(r['category'])
    return cats

@app.get("/api/modules/keepers")
def keepers():
    rows = db.all_modules()
    ks = []
    for r in rows:
        if r['keeper'] and r['keeper'] not in ks:
            ks.append(r['keeper'])
    return ks

@app.get("/api/modules/{name}")
def detail(name: str):
    d = db.module_detail(name)
    if not d:
        raise HTTPException(404, f"模块不存在: {name}")
    return d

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

DEFAULT_TEMPLATE_DIR = '/Users/visionwang/iCloud云盘（归档）/Documents/工作管理/投标/电网/测试/样本/模板解压/技术模板'
DEFAULT_MODULE_DIR = str(pathlib.Path(ROOT) / '模块库_demo')

class FillIn(BaseModel):
    template: str                    # 模板 .docx 路径
    tag: str                         # 包名/标识
    module_dir: str = DEFAULT_MODULE_DIR
    out_dir: str = str(pathlib.Path(ROOT) / 'outputs')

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
    if not body.tag.strip():
        raise HTTPException(400, "tag（包名）不能为空")
    if not os.path.isfile(body.template):
        raise HTTPException(404, f"模板不存在: {body.template}")
    job = filljobs.start(body.template, body.module_dir, body.out_dir, body.tag.strip())
    return job

@app.get("/api/fill/{job_id}")
def fill_status(job_id: str):
    job = filljobs.get(job_id)
    if not job:
        raise HTTPException(404, f"任务不存在: {job_id}")
    return job
