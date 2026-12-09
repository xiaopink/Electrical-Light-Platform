"""引擎回填任务管理：后台线程跑 Step1 流水线，任务状态内存 + data/jobs.json 持久化。"""
import os, json, threading, uuid, traceback
from datetime import datetime

ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
JOBS_PATH = os.path.join(ROOT, "data", "jobs.json")
LOCK = threading.RLock()
_jobs = None


def _load_once():
    global _jobs
    if _jobs is None:
        try:
            _jobs = json.load(open(JOBS_PATH, encoding="utf-8"))
        except Exception:
            _jobs = {}


def _save():
    os.makedirs(os.path.dirname(JOBS_PATH), exist_ok=True)
    tmp = JOBS_PATH + ".tmp"
    json.dump(_jobs, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    os.replace(tmp, JOBS_PATH)


def list_jobs():
    _load_once()
    return sorted(_jobs.values(), key=lambda j: j.get("created", ""), reverse=True)


def get(job_id):
    _load_once()
    return _jobs.get(job_id)


def start(template, module_dir, out_dir, tag):
    from engine.pipeline import run
    _load_once()
    job_id = uuid.uuid4().hex[:12]
    job = {"id": job_id, "state": "running",
           "template": template, "module_dir": module_dir,
           "out_dir": out_dir, "tag": tag,
           "created": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
           "result": None, "error": None}
    with LOCK:
        _jobs[job_id] = job
        try:
            _save()
        except Exception:
            pass

    def worker():
        try:
            res = run(template, module_dir, out_dir, tag)
            job["state"] = "done"
            job["result"] = res
            job["out_docx"] = os.path.join(out_dir, "成稿_%s.docx" % tag)
        except Exception:
            job["state"] = "error"
            job["error"] = traceback.format_exc()
        with LOCK:
            try:
                _save()
            except Exception:
                pass

    threading.Thread(target=worker, daemon=True).start()
    return job


_load_once()
