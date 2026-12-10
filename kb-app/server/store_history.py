"""历史快照（契约 §4.11）：把旧文件字节级复制到 _derived/history/<id>/。"""

import os
import re
import tempfile
import time

from . import store  # 循环 import：store 的属性只在调用时读取

# ------------------------------------------------------ 版本历史（§4.11）

HISTORY_KEEP = 20
HISTORY_TS = re.compile(r"^\d{8}-\d{6}(?:-\d{1,3})?$")




def history_dir(root, entry_id):
    return os.path.join(root, store.DERIVED_DIR, "history", entry_id)


def _prune_history(directory, keep=HISTORY_KEEP):
    try:
        names = sorted((name for name in os.listdir(directory) if HISTORY_TS.match(name[:-3])
                        and name.endswith(".md")), reverse=True)
    except OSError:
        return
    for name in names[keep:]:
        try:
            os.unlink(os.path.join(directory, name))
        except OSError:
            pass


def snapshot_history(root, entry_id, path, stamp=None):
    """把 path 的当前字节复制成一份历史；失败只记日志（不阻断保存）。"""
    try:
        with open(path, "rb") as handle:
            data = handle.read()
        directory = history_dir(root, entry_id)
        os.makedirs(directory, mode=0o700, exist_ok=True)
        os.chmod(directory, 0o700)
        stamp = stamp or time.strftime("%Y%m%d-%H%M%S")
        target = os.path.join(directory, stamp + ".md")
        seq = 1
        while os.path.exists(target):  # 并发/同秒：加序号，绝不覆盖已有历史
            target = os.path.join(directory, "%s-%d.md" % (stamp, seq))
            seq += 1
        tmp = target + ".tmp"
        with open(tmp, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, target)
        _prune_history(directory)
        return os.path.basename(target)[:-3]
    except OSError as exc:
        store.log_error("snapshot %s failed: %s" % (entry_id, exc))
        return ""


def list_history(root, entry_id):
    """新 → 旧，带 size / chars / title。"""
    directory = history_dir(root, entry_id)
    items = []
    try:
        names = os.listdir(directory)
    except OSError:
        return items
    for name in names:
        if not name.endswith(".md"):
            continue
        ts = name[:-3]
        if not HISTORY_TS.match(ts):
            continue
        path = os.path.join(directory, name)
        try:
            size = os.path.getsize(path)
        except OSError:
            continue
        title = ""
        chars = 0
        try:
            meta, body = store.read_entry(path)
            title = str(meta.get("title") or "")
            chars = store.body_chars(body)
        except (store.StoreError, UnicodeDecodeError, OSError):
            pass
        items.append({"ts": ts, "size": size, "chars": chars, "title": title})
    items.sort(key=lambda item: item["ts"], reverse=True)
    return items


def history_path(root, entry_id, ts):
    """校验 ts 后返回历史文件路径（越界返回 None）。"""
    if not HISTORY_TS.match(ts or ""):
        return None
    directory = os.path.realpath(history_dir(root, entry_id))
    target = os.path.realpath(os.path.join(directory, ts + ".md"))
    if not target.startswith(directory + os.sep):
        return None
    return target


def atomic_write_bytes(path, data):
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".tmp-", suffix=".swp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    store._fsync_dir(directory)
    return path


