"""个人知识库操作记录（仅元数据，不记录正文或请求内容）。"""

import datetime
import json
import os
import threading


ACTIVITY_DIR = "_derived"
ACTIVITY_FILE = "activity.jsonl"
ACTIVITY_MAX_BYTES = 1024 * 1024
ACTIVITY_KEEP = 1000
ACTIVITY_LOCK = threading.Lock()


def _path(root):
    return os.path.join(root, ACTIVITY_DIR, ACTIVITY_FILE)


def _read_rows(path):
    rows = []
    try:
        with open(path, "r", encoding="utf-8") as handle:
            for line in handle:
                try:
                    item = json.loads(line)
                    if isinstance(item, dict) and item.get("at"):
                        rows.append(item)
                except (ValueError, TypeError):
                    continue
    except OSError:
        pass
    return rows


def record(root, action, entry_id="", meta=None, detail=""):
    """追加一条安全的个人操作记录；失败不得影响知识写入。"""
    allowed = {"created", "updated", "deleted", "restored", "purged", "reverted",
               "runbook_reviewed", "tag_renamed", "tag_toggled", "component_generated"}
    if action not in allowed:
        return False
    meta = meta if isinstance(meta, dict) else {}
    row = {
        "at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "action": action,
        "id": str(entry_id or "")[:128],
        "title": str(meta.get("title") or "")[:200],
        "type": str(meta.get("type") or "")[:32],
    }
    if detail:
        row["detail"] = str(detail)[:120]
    path = _path(root)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with ACTIVITY_LOCK:
            rows = _read_rows(path)
            # 自动保存可能在短时间内连续触发；合并同一条目的连续更新事件。
            if action == "updated" and rows:
                last = rows[-1]
                try:
                    previous = datetime.datetime.fromisoformat(last["at"])
                    current = datetime.datetime.fromisoformat(row["at"])
                    same = (last.get("action") == action and last.get("id") == row["id"]
                            and (current - previous).total_seconds() < 60)
                except (ValueError, TypeError):
                    same = False
                if same:
                    rows[-1] = row
                else:
                    rows.append(row)
            else:
                rows.append(row)
            rows = rows[-ACTIVITY_KEEP:]
            payload = "".join(json.dumps(item, ensure_ascii=False, separators=(",", ":")) + "\n"
                              for item in rows)
            if len(payload.encode("utf-8")) > ACTIVITY_MAX_BYTES:
                rows = rows[-max(100, ACTIVITY_KEEP // 2):]
                payload = "".join(json.dumps(item, ensure_ascii=False, separators=(",", ":")) + "\n"
                                  for item in rows)
            temp = path + ".tmp"
            fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(temp, 0o600)
            os.replace(temp, path)
        return True
    except OSError:
        try:
            if os.path.exists(path + ".tmp"):
                os.unlink(path + ".tmp")
        except OSError:
            pass
        return False


def list_activity(root, limit=100, offset=0):
    """返回最近操作，最新在前；只读元数据，不加载 Markdown 正文。"""
    rows = _read_rows(_path(root))
    rows.reverse()
    start = max(0, int(offset or 0))
    size = min(200, max(1, int(limit or 100)))
    return {"items": rows[start:start + size], "total": len(rows),
            "limit": size, "offset": start, "has_more": start + size < len(rows)}
