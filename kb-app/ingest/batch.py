"""批量链接导入：一次给多个 URL，后台逐条抓取入库（CONTRACT §4.9）。

设计要点：
  - 单线程顺序执行 + 可配置间隔（公众号反爬对并发敏感）；
  - 每处理完一条就落盘 _derived/jobs/<id>.json，进程重启后仍能看到历史；
  - 同 source 已存在则跳过（skipped），不重复建条目；
  - 单条失败不影响后续（记录 status=error + 原因）；
  - 队列上限 50 条，避免一次灌爆额度/被封。
"""
import json
import os
import re
import threading
import time
import uuid

MAX_URLS = 50
DEFAULT_DELAY = 2.5
WECHAT_HOST = "mp.weixin.qq.com"

_LOCK = threading.Lock()
JOBS = {}


def _jobs_dir(root):
    path = os.path.join(root, "_derived", "jobs")
    os.makedirs(path, exist_ok=True)
    return path


def _persist(root, job):
    try:
        path = os.path.join(_jobs_dir(root), job["id"] + ".json")
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(job, fh, ensure_ascii=False)
        os.replace(tmp, path)
    except OSError:
        pass


def parse_urls(text):
    seen, out = set(), []
    for raw in re.split(r"[\s,;]+", text or ""):
        url = raw.strip().strip("<>()[]\"'")
        if not url:
            continue
        if not re.match(r"^https?://", url):
            continue
        if url in seen:
            continue
        seen.add(url)
        out.append(url)
    return out


def existing_sources(root):
    from server import store

    found = {}
    for path in store.iter_md_files(root):
        try:
            meta, _body = store.read_entry(path)
        except Exception:  # noqa: BLE001
            continue
        src = str(meta.get("source") or "").strip()
        if src:
            found[src] = str(meta.get("id") or os.path.basename(path)[:-3])
    return found


BATCH_ATTEMPTS = 2          # 批量时少重试：被拦就早点失败，别把队列拖死
BATCH_TIMEOUT = 12          # 单次抓取超时（秒）


def _save_wechat(root, url, delay):
    from wechat import preview, save

    status, payload = preview(root, {"url": url, "attempts": BATCH_ATTEMPTS,
                                     "timeout": BATCH_TIMEOUT})
    if status != 200:
        return "error", None, payload.get("error") or "解析失败"
    saved, saved_payload = save(root, {
        "title": payload.get("title"),
        "markdown": payload.get("markdown"),
        "author": payload.get("author"),
        "published_at": payload.get("published_at"),
        "source": url,
    })
    if saved != 200 and saved != 201:
        return "error", None, saved_payload.get("error") or "保存失败"
    return "ok", saved_payload.get("id"), ""


def _save_webpage(root, url):
    from wechat import save

    from ingest.webpage import to_markdown

    data = to_markdown(url)
    status, payload = save(root, {
        "title": data["title"],
        "markdown": data["markdown"],
        "source": data.get("source") or url,
    })
    if status != 200 and status != 201:
        return "error", None, payload.get("error") or "保存失败"
    return "ok", payload.get("id"), ""


def _process(root, url, delay):
    if WECHAT_HOST in url:
        kind = "wechat"
        status, entry_id, err = _save_wechat(root, url, delay)
    else:
        kind = "web"
        status, entry_id, err = _save_webpage(root, url)
    return kind, status, entry_id, err


def _run(root, job_id, delay):
    from server import store

    job = JOBS.get(job_id)
    if not job:
        return
    known = existing_sources(root)
    for item in job["items"]:
        if item["status"] != "pending":
            continue
        url = item["url"]
        if url in known:
            item.update({"status": "skipped", "entry_id": known[url], "error": "已存在"})
            _persist(root, job)
            continue
        item["status"] = "running"
        _persist(root, job)
        started = time.time()
        try:
            kind, status, entry_id, error = _process(root, url, delay)
        except Exception as exc:  # noqa: BLE001
            kind, status, entry_id, error = "unknown", "error", None, "%s: %s" % (type(exc).__name__, exc)
        item.update({
            "kind": kind, "status": status, "entry_id": entry_id, "error": error or "",
            "ms": int((time.time() - started) * 1000),
        })
        if status == "ok" and entry_id:
            known[url] = entry_id
        job["done"] = sum(1 for i in job["items"] if i["status"] in ("ok", "error", "skipped"))
        job["ok"] = sum(1 for i in job["items"] if i["status"] == "ok")
        job["failed"] = sum(1 for i in job["items"] if i["status"] == "error")
        _persist(root, job)
        st = store  # 保持引用，避免被裁剪时的误删
        del st
        time.sleep(delay)
    job["state"] = "finished"
    job["finished_at"] = int(time.time())
    _persist(root, job)


def create(root, urls, delay=None):
    clean = [u for u in (urls or []) if re.match(r"^https?://", u or "")]
    if not clean:
        return None, "没有可导入的链接（需要 http:// 或 https:// 开头）"
    if len(clean) > MAX_URLS:
        return None, "一次最多 %d 条，当前 %d 条" % (MAX_URLS, len(clean))
    job = {
        "id": time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6],
        "owner": os.getpid(),
        "state": "running",
        "created_at": int(time.time()),
        "delay": DEFAULT_DELAY if delay is None else max(0.0, float(delay)),
        "total": len(clean),
        "done": 0, "ok": 0, "failed": 0,
        "items": [{"url": u, "status": "pending", "entry_id": None, "error": "", "kind": "",
                   "ms": 0} for u in clean],
    }
    JOBS[job["id"]] = job
    _persist(root, job)
    thread = threading.Thread(target=_run, args=(root, job["id"], job["delay"]), daemon=True)
    thread.start()
    return job, ""


def _repair(root, job):
    """服务重启会让工作线程消失：running 但 owner 不是本进程 -> 标记中断。"""
    if not job or job.get("state") != "running":
        return job
    if job.get("owner") == os.getpid():
        return job
    job["state"] = "interrupted"
    job["reason"] = "服务重启导致任务中断，可点「继续」从剩余链接接着跑"
    for item in job.get("items") or []:
        if item.get("status") == "running":
            item["status"] = "pending"
    _persist(root, job)
    return job


def get(root, job_id):
    job = JOBS.get(job_id)
    if job:
        return _repair(root, job)
    try:
        with open(os.path.join(_jobs_dir(root), job_id + ".json"), encoding="utf-8") as fh:
            return _repair(root, json.load(fh))
    except (OSError, ValueError):
        return None


def resume(root, job_id):
    job = get(root, job_id)
    if not job:
        return None, "任务不存在"
    pending = [i for i in (job.get("items") or []) if i.get("status") == "pending"]
    if not pending:
        return job, "没有待处理的链接"
    job["state"] = "running"
    job["owner"] = os.getpid()
    job["reason"] = ""
    JOBS[job["id"]] = job
    _persist(root, job)
    thread = threading.Thread(target=_run, args=(root, job["id"], job.get("delay") or DEFAULT_DELAY), daemon=True)
    thread.start()
    return job, ""
