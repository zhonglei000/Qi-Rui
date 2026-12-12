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


def set_active(root, tag, active):
    path = _path(root)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with _LOCK:
        try:
            with open(path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
            values = data.get("inactive", []) if isinstance(data, dict) else []
        except (OSError, ValueError, TypeError):
            values = []
        inactive = set(value for value in values if isinstance(value, str) and value)
        if active:
            inactive.discard(tag)
        else:
            inactive.add(tag)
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
    return not active
