"""引擎回填任务管理：FIFO 队列 + 单 worker 串行执行；任务状态内存 + data/jobs.json 持久化。"""
import os, json, threading, uuid, traceback
from datetime import datetime

ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
JOBS_PATH = os.path.join(ROOT, "data", "jobs.json")
LOCK = threading.RLock()
_jobs = None
_queue = []          # 等待执行的 job_id（FIFO）
_worker = None


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _ts():
    return datetime.now().strftime("%H:%M:%S")


def _load_once():
    global _jobs
    if _jobs is None:
        try:
            with open(JOBS_PATH, encoding="utf-8") as f:
                _jobs = json.load(f)
        except Exception:
            _jobs = {}
        # 上次进程遗留的 queued/running 任务不会再有 worker 处理，标记为中断
        changed = False
        for j in _jobs.values():
            if j.get("state") in ("queued", "running"):
                j["state"] = "error"
                j["error"] = "服务重启，任务已中断"
                j["progress"] = {"pct": 0, "stage": "已中断", "detail": "服务重启，任务已中断", "updated": _ts()}
                changed = True
        if changed:
            try:
                _save()
            except Exception:
                pass


def _save():
    os.makedirs(os.path.dirname(JOBS_PATH), exist_ok=True)
    tmp = JOBS_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(_jobs, f, ensure_ascii=False, indent=2)
    os.replace(tmp, JOBS_PATH)


def _snapshot(job):
    """返回任务副本，并为排队任务补上当前队列位次（1 = 下一位）。"""
    d = dict(job)
    if d.get("state") == "queued":
        try:
            d["queue_pos"] = _queue.index(d["id"]) + 1
        except ValueError:
            pass
    return d


def list_jobs():
    _load_once()
    with LOCK:
        out = [_snapshot(j) for j in _jobs.values()]
    return sorted(out, key=lambda j: j.get("created", ""), reverse=True)


def get(job_id):
    _load_once()
    with LOCK:
        job = _jobs.get(job_id)
        return _snapshot(job) if job is not None else None


def _ensure_worker_locked():
    """调用方需持有 LOCK。"""
    global _worker
    if _worker is not None and _worker.is_alive():
        return
    _worker = threading.Thread(target=_worker_loop, name="fill-worker", daemon=True)
    _worker.start()


def start(template, module_dir, out_dir, tag, modules=None, source='local', created_by_id=None, created_by_name=''):
    """把任务加入队列，由单 worker 串行执行；返回任务快照。"""
    _load_once()
    job_id = uuid.uuid4().hex[:12]
    now = _now()
    ts = now.split(" ")[1]
    job = {"id": job_id, "state": "queued",
           "template": template, "module_dir": module_dir,
           "out_dir": out_dir, "tag": tag,
           "source": source,
           "created_by_id": created_by_id,
           "created_by_name": created_by_name or "",
           "modules": None if modules is None else list(modules),
           "created": now, "started": None, "finished": None,
           "progress": {"pct": 0, "stage": "排队中", "detail": "", "updated": ts},
           "logs": [f"{ts} 已进入队列"],
           "result": None, "error": None}
    with LOCK:
        _jobs[job_id] = job
        _queue.append(job_id)
        _ensure_worker_locked()
        try:
            _save()
        except Exception:
            pass
        return _snapshot(job)


def cancel(job_id):
    """取消排队中的任务。返回 (job_snapshot, error_code)；error_code=None 表示成功。"""
    _load_once()
    with LOCK:
        job = _jobs.get(job_id)
        if job is None:
            return None, "not_found"
        if job.get("state") != "queued":
            return _snapshot(job), "not_queued"
        job["state"] = "cancelled"
        job["progress"] = {"pct": 0, "stage": "已取消", "detail": "", "updated": _ts()}
        job.setdefault("logs", []).append(f"{_ts()} 已取消")
        try:
            _queue.remove(job_id)
        except ValueError:
            pass
        try:
            _save()
        except Exception:
            pass
        return _snapshot(job), None


def delete(job_id):
    """删除已结束任务的历史记录；不删除磁盘上的成稿或检查报告。"""
    _load_once()
    with LOCK:
        job = _jobs.get(job_id)
        if job is None:
            return None, "not_found"
        if job.get("state") in ("queued", "running"):
            return _snapshot(job), "active"
        _jobs.pop(job_id, None)
        try:
            _save()
        except Exception:
            _jobs[job_id] = job
            raise
        return job, None


def _worker_loop():
    global _worker
    while True:
        with LOCK:
            if not _queue:
                _worker = None
                return
            job_id = _queue.pop(0)
            job = _jobs.get(job_id)
            if job is None or job.get("state") != "queued":
                continue  # 已被取消
            job["state"] = "running"
            job["started"] = _now()
            job["progress"] = {"pct": 0, "stage": "准备中", "detail": "", "updated": _ts()}
            job.setdefault("logs", []).append(f"{_ts()} 开始执行")
        try:
            _run_job(job_id)
        except Exception:
            with LOCK:
                j = _jobs.get(job_id)
                if j is not None and j.get("state") == "running":
                    j["state"] = "error"
                    j["error"] = traceback.format_exc()
                    j["finished"] = _now()
                    j["progress"] = {"pct": 0, "stage": "失败", "detail": "执行出错，详见错误信息", "updated": _ts()}
                    j.setdefault("logs", []).append(f"{_ts()} 失败")
                    try:
                        _save()
                    except Exception:
                        pass


def _run_job(job_id):
    from engine.pipeline import run
    with LOCK:
        job = _jobs.get(job_id)
        if job is None:
            return
        template, module_dir, out_dir, tag = job["template"], job["module_dir"], job["out_dir"], job["tag"]
        modules = job.get("modules")

    def on_progress(pct, stage, detail=''):
        ts = _ts()
        line = f"{ts} {stage}" + (f" · {detail}" if detail else "")
        with LOCK:
            j = _jobs.get(job_id)
            if j is None or j.get("state") != "running":
                return
            j["progress"] = {"pct": round(float(pct), 1), "stage": stage, "detail": detail or "", "updated": ts}
            logs = j.setdefault("logs", [])
            logs.append(line)
            del logs[:-200]
            try:
                _save()
            except Exception:
                pass

    try:
        res = run(template, module_dir, out_dir, tag, progress=on_progress, modules=modules)
        with LOCK:
            j = _jobs.get(job_id)
            if j is not None:
                j["state"] = "done"
                j["result"] = res
                j["out_docx"] = os.path.join(out_dir, "成稿_%s.docx" % tag)
                j["out_report"] = os.path.join(out_dir, "检查报告_%s.md" % tag)
                j["out_json"] = os.path.join(out_dir, "检查报告_%s.json" % tag)
                j["finished"] = _now()
                j["progress"] = {"pct": 100, "stage": "完成", "detail": "", "updated": _ts()}
                logs = j.setdefault("logs", [])
                if not logs or not logs[-1].endswith(" 完成"):
                    logs.append(f"{_ts()} 完成")
    except Exception:
        with LOCK:
            j = _jobs.get(job_id)
            if j is not None:
                j["state"] = "error"
                j["error"] = traceback.format_exc()
                j["finished"] = _now()
                j["progress"] = {"pct": 0, "stage": "失败", "detail": "执行出错，详见错误信息", "updated": _ts()}
                j.setdefault("logs", []).append(f"{_ts()} 失败")
    with LOCK:
        try:
            _save()
        except Exception:
            pass


_load_once()
