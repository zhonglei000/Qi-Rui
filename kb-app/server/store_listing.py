"""列表与检索投影（契约 §3.2 / §4.7）：把条目投影成 /api/entries 需要的形状。

与存储原语（front-matter / 原子写 / 路径）分开：这一层只关心「列表 API 看到什么」。
"""

import os
import re

from . import store  # 循环 import：store 的属性只在调用时读取


# ------------------------------------------------------------ 列表与检索

def as_list(value):
    if isinstance(value, (list, tuple)):
        return ["" if v is None else str(v) for v in value]
    if value is None or value == "":
        return []
    return [str(value)]


def body_chars(body):
    """正文字符数：去掉所有空白字符后计数（契约 §4.7）。"""
    return sum(1 for char in (body or "") if not char.isspace())


def excerpt(body, limit=120):
    for line in (body or "").splitlines():
        line = line.strip().lstrip("#").strip()
        if not line or line.startswith("---"):
            continue
        line = re.sub(r"[*_" + chr(96) + r">\[\]]", "", line).strip()
        if line:
            return line[:limit]
    return ""


def folder_matches(value, folder, subtree=False):
    """folder 过滤的唯一判据（folders-spec §2）。

    folder=None 表示不过滤；"" 表示未分类（缺键/空串）；subtree 时前缀匹配
    path + "/"（父级不自动包含子级以外的内容）。
    """
    if folder is None:
        return True
    if not folder:
        return value == ""
    if value == folder:
        return True
    return bool(subtree) and value.startswith(folder + "/")


def _multi_values(value):
    """逗号分隔多值 / 列表统一成小写去空值，供 risk / env 的 ANY 过滤。"""
    if isinstance(value, (list, tuple)):
        raw = value
    else:
        raw = str(value or "").split(",")
    return [str(item).strip().lower() for item in raw if str(item).strip()]


def summarize(meta, body, path, mtime=None):
    stem = os.path.basename(path)[:-3]
    return {
        "id": str(meta.get("id") or stem),
        "type": str(meta.get("type") or ""),
        "folder": store.read_folder(meta),
        "title": str(meta.get("title") or ""),
        "date": str(meta.get("date") or ""),
        "status": str(meta.get("status") or ""),
        "systems": as_list(meta.get("systems")),
        "tags": as_list(meta.get("tags")),
        "excerpt": excerpt(body),
        "chars": body_chars(body),
        "pinned": store.truthy(meta.get("pinned")),
        "risk": str(meta.get("risk") or ""),
        "readonly": store.truthy(meta.get("readonly")),
        "env": str(meta.get("env") or ""),
        "expires": str(meta.get("expires") or ""),
        "severity": str(meta.get("severity") or ""),
        "signature": as_list(meta.get("signature")),
        "command": str(meta.get("command") or ""),
        "mtime": int(mtime if mtime is not None else os.path.getmtime(path)),
    }


def list_entries(root, limit=50, type_=None, tag=None, q=None, folder=None,
                 subtree=False, system=None, risk=None, env=None, statuses=(),
                 pinned=False, component=None):
    """列表投影；system / risk / env 过滤见设计文档 §5.2 / §5.7。

    system 大小写不敏感匹配 systems 任一项；risk / env 支持逗号分隔多值（ANY）。
    """
    system_name = str(system or "").strip().lower()
    risk_values = _multi_values(risk) if risk is not None else []
    env_values = _multi_values(env) if env is not None else []
    component_name = str(component or "").strip().lower()
    required_systems = {name for name in (system_name, component_name) if name}
    items = []
    for path in store.iter_md_files(root):
        try:
            mtime = os.path.getmtime(path)
        except FileNotFoundError:
            continue
        try:
            meta, body = store.read_entry(path)
        except (store.StoreError, UnicodeDecodeError, OSError) as exc:
            # 在未过滤的清单仍显示损坏笔记；无法判断它符合有条件的清单。
            if any((type_, tag, q, required_systems, risk_values, env_values, statuses, pinned)) or folder is not None:
                continue
            items.append({
                "id": os.path.basename(path)[:-3],
                "type": "",
                "folder": "",
                "title": os.path.basename(path)[:-3],
                "date": "",
                "status": "",
                "systems": [],
                "tags": [],
                "excerpt": "",
                "chars": 0,
                "pinned": False,
                "risk": "",
                "readonly": False,
                "env": "",
                "expires": "",
                "severity": "",
                "signature": [],
                "command": "",
                "mtime": int(mtime),
                "unparsed": str(exc),
            })
            continue
        item = summarize(meta, body, path, mtime)
        if type_ and item["type"] != type_:
            continue
        if tag and tag not in item["tags"]:
            continue
        if required_systems:
            names = {name.strip().lower() for name in item["systems"]}
            if not required_systems.issubset(names):
                continue
        if statuses and item["status"].strip().lower() not in statuses:
            continue
        if pinned and not item["pinned"]:
            continue
        if risk_values and item["risk"].strip().lower() not in risk_values:
            continue
        if env_values and item["env"].strip().lower() not in env_values:
            continue
        if not folder_matches(item["folder"], folder, subtree):
            continue
        if q:
            needle = q.lower()
            haystack = " ".join([
                item["id"], item["title"], item["excerpt"],
                " ".join(item["tags"]), " ".join(item["systems"]),
            ]).lower()
            if needle not in haystack:
                continue
        items.append(item)
    items.sort(key=lambda e: (e.get("date") or "", e.get("mtime") or 0, e["id"]), reverse=True)
    if limit is not None and limit >= 0:
        items = items[:limit]
    return items
