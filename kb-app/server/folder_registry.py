"""「新建文件夹」创建的空文件夹注册表。

虚拟文件夹只存在于笔记 front-matter，空的文件夹没有可聚合的来源，因此单独
登记。状态文件默认 <KB_STATE_DIR>/folders.json（KB_STATE_DIR 缺省 /var/lib/kb），
可用 KB_FOLDER_STATE_FILE 覆盖（测试用）；内容 {"folders": ["a/b", ...]}。
"""

import json
import os
import tempfile
import threading

DEFAULT_STATE_DIR = "/var/lib/kb"
STATE_FILE_NAME = "folders.json"

_LOCK = threading.RLock()


def _path():
    override = os.environ.get("KB_FOLDER_STATE_FILE")
    if override:
        return os.path.abspath(override)
    state_dir = os.environ.get("KB_STATE_DIR") or DEFAULT_STATE_DIR
    return os.path.join(os.path.abspath(state_dir), STATE_FILE_NAME)


def _load_unlocked():
    """读注册表；文件缺失、JSON 损坏、形状不对一律当空表（不能让 /api/folders 500）。"""
    try:
        with open(_path(), "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return []
    raw = data.get("folders") if isinstance(data, dict) else None
    if not isinstance(raw, list):
        return []
    paths = []
    for value in raw:
        if not isinstance(value, str):
            continue
        value = value.strip()
        if value and value not in paths:
            paths.append(value)
    return paths


def load(limit=None):
    """已登记的文件夹路径：字典序、去重，最多 limit 条。"""
    with _LOCK:
        paths = sorted(_load_unlocked())
    return paths[:limit] if limit is not None else paths


def add(path):
    """登记一个文件夹；已存在返回 False（幂等），新建返回 True。"""
    if not isinstance(path, str) or not path.strip():
        raise ValueError("文件夹路径为空")
    path = path.strip()
    with _LOCK:
        paths = _load_unlocked()
        if path in paths:
            return False
        _write_unlocked(sorted(set(paths) | {path}))
        return True


def remove(path):
    """注销一个已登记的文件夹；没登记过返回 False（幂等）。"""
    if not isinstance(path, str) or not path.strip():
        raise ValueError("文件夹路径为空")
    path = path.strip()
    with _LOCK:
        paths = _load_unlocked()
        if path not in paths:
            return False
        _write_unlocked([p for p in paths if p != path])
        return True


def rename(old, new):
    """把 old 及所有 old/ 前缀的登记路径替换成 new 前缀。

    没有匹配项返回 False（幂等），有则写回并返回 True。
    """
    if not isinstance(old, str) or not old.strip():
        raise ValueError("文件夹路径为空")
    if not isinstance(new, str) or not new.strip():
        raise ValueError("文件夹路径为空")
    old = old.strip()
    new = new.strip()
    prefix = old + "/"
    with _LOCK:
        paths = _load_unlocked()
        matches = [p for p in paths if p == old or p.startswith(prefix)]
        if not matches:
            return False
        renamed = []
        for path in paths:
            if path == old or path.startswith(prefix):
                path = new + path[len(old):]
            if path not in renamed:
                renamed.append(path)
        _write_unlocked(sorted(renamed))
        return True


def _write_unlocked(paths):
    """临时文件 + os.replace 原子替换，避免半截 JSON。"""
    target = _path()
    directory = os.path.dirname(target) or "."
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".folders-", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump({"folders": paths}, handle, ensure_ascii=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
