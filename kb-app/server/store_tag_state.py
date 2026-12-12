"""标签停用状态；只影响新标签候选，不改写既有知识。"""

import json
import os
import threading


_LOCK = threading.Lock()
_FILE = os.path.join("_derived", "tag-state.json")


def _path(root):
    return os.path.join(root, _FILE)


def inactive_tags(root):
    try:
        with open(_path(root), "r", encoding="utf-8") as handle:
            data = json.load(handle)
        tags = data.get("inactive", []) if isinstance(data, dict) else []
        return set(value for value in tags if isinstance(value, str) and value)
    except (OSError, ValueError, TypeError):
        return set()


def _load_inactive(path):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        values = data.get("inactive", []) if isinstance(data, dict) else []
        return set(value for value in values if isinstance(value, str) and value)
    except (OSError, ValueError, TypeError):
        return set()


def _save_inactive(path, inactive):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    payload = json.dumps({"inactive": sorted(inactive)}, ensure_ascii=False,
                         separators=(",", ":")) + "\n"
    temp = path + ".tmp"
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())
    os.chmod(temp, 0o600)
    os.replace(temp, path)


def set_active(root, tag, active):
    path = _path(root)
    with _LOCK:
        inactive = _load_inactive(path)
        if active:
            inactive.discard(tag)
        else:
            inactive.add(tag)
        _save_inactive(path, inactive)
    return not active


def rename_tag(root, source, target, target_exists):
    """标签完整重命名时迁移停用状态；合并到已有目标时保留目标状态。"""
    path = _path(root)
    with _LOCK:
        inactive = _load_inactive(path)
        source_inactive = source in inactive
        inactive.discard(source)
        if target_exists:
            # 目标标签本身的开关状态优先，不能被来源标签覆盖。
            pass
        elif source_inactive:
            inactive.add(target)
        else:
            inactive.discard(target)
        _save_inactive(path, inactive)
