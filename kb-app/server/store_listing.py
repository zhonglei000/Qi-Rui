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


REVIEW_BODY = "正文已修改"
REVIEW_ENV = "适用环境变化"
REVIEW_VERSION = "适用版本变化"


def verify_reason(meta, body):
    """待复核判据（契约 §4.19）：只用派生值判断，不写盘；"" 表示无需复核。

    status 未被验证过（verify_body_hash 缺省为 ""）时必然与正文 hash 不等，
    因此同样落入「正文已修改」——即「标了已验证但没走过验证入口」。
    """
    meta = meta or {}
    if str(meta.get("type") or "") != "runbook":
        return ""
    if str(meta.get("status") or "") != "verified":
        return ""
    if str(meta.get("verify_body_hash") or "") != store.body_hash(body):
        return REVIEW_BODY
    # 条目自己没声明适用环境/版本（"": 通吃）时不做比较，否则刚验证完就误报待复核
    env = str(meta.get("env") or "")
    if env and str(meta.get("verify_env") or "") != env:
        return REVIEW_ENV
    version = str(meta.get("version") or "")
    if version and str(meta.get("verify_version") or "") != version:
        return REVIEW_VERSION
    return ""


def summarize(meta, body, path, mtime=None):
    stem = os.path.basename(path)[:-3]
    reason = verify_reason(meta, body)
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
        "verify_at": str(meta.get("verify_at") or ""),
        "verify_body_hash": str(meta.get("verify_body_hash") or ""),
        "verify_env": str(meta.get("verify_env") or ""),
        "verify_version": str(meta.get("verify_version") or ""),
        "verify_evidence": as_list(meta.get("verify_evidence")),
        "review_pending": bool(reason),
        "review_reason": reason,
        "mtime": int(mtime if mtime is not None else os.path.getmtime(path)),
    }


def _unparsed_item(path, mtime, exc):
    """解析失败的投影：契约 §3.2 要求保留占位，不能静默丢弃文件。"""
    return {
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
        "verify_at": "",
        "verify_body_hash": "",
        "verify_env": "",
        "verify_version": "",
        "verify_evidence": [],
        "review_pending": False,
        "review_reason": "",
        "mtime": int(mtime),
        "unparsed": str(exc),
    }


def _meta_item(meta, path, mtime):
    """只读过 front-matter 的投影：excerpt/chars/review 留待读正文时补。"""
    item = summarize(meta, "", path, mtime)
    item["excerpt"] = ""
    item["chars"] = 0
    item["review_pending"] = False
    item["review_reason"] = ""
    return item


def _matches(item, type_, tag, system_name, risk_values, env_values,
             folder, subtree, needle, statuses=(), pinned=False, component_name=""):
    """筛选判据（与 list_entries 完全同口径，q 只比 id/title/excerpt/tags/systems）。"""
    if type_ and item["type"] != type_:
        return False
    if tag and tag not in item["tags"]:
        return False
    if statuses and item["status"].strip().lower() not in statuses:
        return False
    if pinned and not item["pinned"]:
        return False
    if system_name or component_name:
        names = {name.strip().lower() for name in item["systems"]}
        if any(name and name not in names for name in (system_name, component_name)):
            return False
    if risk_values and item["risk"].strip().lower() not in risk_values:
        return False
    if env_values and item["env"].strip().lower() not in env_values:
        return False
    if not folder_matches(item["folder"], folder, subtree):
        return False
    if needle:
        haystack = " ".join([
            item["id"], item["title"], item["excerpt"],
            " ".join(item["tags"]), " ".join(item["systems"]),
        ]).lower()
        if needle not in haystack:
            return False
    return True


def list_entries(root, limit=50, type_=None, tag=None, q=None, folder=None,
                 subtree=False, system=None, risk=None, env=None, statuses=(),
                 pinned=False, component=None):
    """列表投影；system / risk / env / component 过滤见设计文档 §5.2 / §5.7。

    system 与 component 都按 systems 的大小写不敏感子集匹配（AND）；
    risk / env 支持逗号分隔多值（ANY）。
    """
    system_name = str(system or "").strip().lower()
    risk_values = _multi_values(risk) if risk is not None else []
    env_values = _multi_values(env) if env is not None else []
    needle = q.lower() if q else None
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
            items.append(_unparsed_item(path, mtime, exc))
            continue
        item = summarize(meta, body, path, mtime)
        if not _matches(item, type_, tag, system_name, risk_values, env_values,
                        folder, subtree, needle):
            continue
        if component_name:
            names = {name.strip().lower() for name in item["systems"]}
            if not required_systems.issubset(names):
                continue
        if statuses and item["status"].strip().lower() not in statuses:
            continue
        if pinned and not item["pinned"]:
            continue
        items.append(item)
    items.sort(key=lambda e: (e.get("date") or "", e.get("mtime") or 0, e["id"]), reverse=True)
    if limit is not None and limit >= 0:
        items = items[:limit]
    return items


def list_entries_page(root, page=1, page_size=50, type_=None, tag=None, q=None,
                      folder=None, subtree=False, system=None, risk=None, env=None,
                      statuses=(), pinned=False, component=None):
    """先只读 front-matter 筛选/计数，再只给当页读正文（契约 §4.21）。

    q 需要 excerpt 才能匹配，带 q 时退回逐篇读正文；body_reads 如实统计本次
    成功读取正文的篇数。total 是筛选后的真实总数（无扫描上限，不截断）。
    """
    page = max(1, int(page or 1))
    page_size = max(1, int(page_size or 50))
    system_name = str(system or "").strip().lower()
    risk_values = _multi_values(risk) if risk is not None else []
    env_values = _multi_values(env) if env is not None else []
    needle = (q or "").strip().lower() or None
    component_name = str(component or "").strip().lower()
    body_reads = 0
    rows = []  # (item, path, meta, body)；body 非 None 表示筛选阶段已读过
    for path in store.iter_md_files(root):
        try:
            mtime = os.path.getmtime(path)
        except FileNotFoundError:
            continue
        try:
            if needle:
                meta, body = store.read_entry(path)
                body_reads += 1
                item = summarize(meta, body, path, mtime)
            else:
                meta = store.read_meta(path)
                body = None
                item = _meta_item(meta, path, mtime)
        except (store.StoreError, UnicodeDecodeError, OSError) as exc:
            if not any((type_, tag, system_name, risk_values, env_values, needle, statuses, pinned, component_name)) and folder is None:
                rows.append((_unparsed_item(path, mtime, exc), path, None, None))
            continue
        if not _matches(item, type_, tag, system_name, risk_values, env_values,
                        folder, subtree, needle, statuses, pinned, component_name):
            continue
        rows.append((item, path, meta, body))
    rows.sort(key=lambda row: ((row[0].get("date") or ""), (row[0].get("mtime") or 0), row[0]["id"]),
              reverse=True)
    total = len(rows)
    start = (page - 1) * page_size
    page_rows = rows[start:start + page_size]
    entries = []
    for item, path, meta, body in page_rows:
        if body is None and meta is not None:
            try:
                meta, body = store.read_entry(path)
                body_reads += 1
                item = summarize(meta, body, path, os.path.getmtime(path))
            except (store.StoreError, UnicodeDecodeError, OSError):
                pass  # 读正文失败：保留 meta-only 投影，不虚报 body_reads
        entries.append(item)
    return {
        "entries": entries,
        "total": total,
        "page": page,
        "page_size": page_size,
        "has_more": start + len(entries) < total,
        "body_reads": body_reads,
    }
