"""HTTP /api/* 处理器：纯函数，入参 (root, payload)，返回 (status, obj)。

契约 §4 接口、§7 incident 正文模板、§5.1 parse 耦合点。
"""

import base64
import datetime
import difflib
import hashlib
import json
import os
import time

from server import export as _export
from server import folder_registry as _folder_registry
from server import store as _store
from server import store_activity as _activity
from server import store_tag_state as _tag_state
from server import store_trash as _trash

STATUS_ENUM = {
    "incident": ("open", "mitigated", "closed"),
    "problem": ("open", "known-error", "fixed"),
    "change": ("planned", "done", "rolled-back"),
    "runbook": ("draft", "verified", "deprecated"),
    "guide": ("draft", "active", "archived"),
    "command": ("draft", "verified", "deprecated"),
}
DEFAULT_STATUS = {
    "incident": "open",
    "problem": "open",
    "change": "planned",
    "runbook": "draft",
    "guide": "draft",
    "command": "draft",
    "scratch": "",
}
MAX_BODY_BYTES = 16 * 1024 * 1024

# 契约 §4.3 附件只读访问：只允许 <vault>/99-attachments/ 子树 + 图片扩展名白名单
ASSET_ROUTE = "/a/"
ASSET_TREE = "99-attachments"
ASSET_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
}
ASSET_CHUNK_BYTES = 8192


def err(status, message, detail="", field=None, hint=None):
    payload = {"error": message, "detail": detail}
    if field:
        payload["field"] = field
    if hint:
        payload["hint"] = hint
    return status, payload


def today():
    return datetime.date.today().isoformat()


def _record_activity(root, action, entry_id="", meta=None, detail=""):
    """活动日志是辅助信息，写失败不能影响知识正文和主业务结果。"""
    try:
        _activity.record(root, action, entry_id, meta, detail)
    except Exception as exc:  # noqa: BLE001
        _index_log("activity-hook: %s: %s" % (type(exc).__name__, exc))


def activity_report(root, params=None):
    params = params or {}
    limit = _int_arg(params.get("limit"), 100, 1, 200)
    offset = _int_arg(params.get("offset"), 0, 0, 10 ** 9)
    return 200, _activity.list_activity(root, limit, offset)


# ------------------------------------------------------------------ health

def rss_mb():
    """实测常驻内存（/proc/self/status VmRSS），失败回退 getrusage。"""
    try:
        with open("/proc/self/status", "r", encoding="utf-8") as handle:
            for line in handle:
                if line.startswith("VmRSS:"):
                    kb = int(line.split()[1])
                    return round(kb / 1024.0, 1)
    except (OSError, ValueError, IndexError):
        pass
    try:
        import resource

        usage = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return round(usage / 1024.0, 1) if usage > 0 else 0.0
    except Exception:
        return 0.0


def health(root):
    return 200, {
        "ok": True,
        "rss_mb": rss_mb(),
        "vault": root,
        "count": _store.count_entries(root),
        "version": os.environ.get("KB_VERSION", "0.1"),
    }


# -------------------------------------------------------------- 索引钩子

def _index_log(message):
    import sys

    sys.stderr.write("ERROR index-hook: %s\n" % message)
    sys.stderr.flush()


def _index_after_save(root, entry_id):
    """契约 §4.5：保存后增量更新索引，失败只记日志（绝不影响写盘结果）。"""
    try:
        from search import index_entry
    except Exception as exc:  # noqa: BLE001
        _index_log("search 模块不可用: %s: %s" % (type(exc).__name__, exc))
        return
    try:
        index_entry(root, entry_id)
    except Exception as exc:  # noqa: BLE001
        _index_log("%s: %s" % (type(exc).__name__, exc))


def _index_after_delete(entry_id):
    try:
        from search import unindex_entry
    except Exception as exc:  # noqa: BLE001
        _index_log("search 模块不可用: %s: %s" % (type(exc).__name__, exc))
        return
    try:
        unindex_entry(entry_id)
    except Exception as exc:  # noqa: BLE001
        _index_log("%s: %s" % (type(exc).__name__, exc))


# ---------------------------------------------------------------------- ai

def _ai_module():
    try:
        import importlib

        return importlib.import_module("ai")
    except Exception as exc:  # noqa: BLE001
        return exc


def _ai_error(exc):
    return err(500, "ai 模块不可用", "%s: %s" % (type(exc).__name__, exc))


def ai_status(root):
    """契约 §4.6：AI 状态（无 key 时 enabled=false，端点本身仍 200）。"""
    module = _ai_module()
    if isinstance(module, Exception):
        return _ai_error(module)
    code, data = module.status(root)
    data = dict(data)
    try:
        from ai import redact

        disabled = redact.ai_disabled()
        detail = redact.disabled_detail() if disabled else ""
    except Exception:  # noqa: BLE001 - 状态端点不因开关判定失败而 500
        disabled, detail = False, ""
    data["ai_disabled"] = disabled
    data["ai_disabled_detail"] = detail
    if disabled:
        data["enabled"] = False
    return code, data


def ai_summarize(root, payload):
    module = _ai_module()
    if isinstance(module, Exception):
        return _ai_error(module)
    return module.summarize_entry(root, payload)


def ai_citation_versions(root, payload):
    from ai import ask

    return ask.citation_versions(root, payload)


def ai_ask(root, payload):
    module = _ai_module()
    if isinstance(module, Exception):
        return _ai_error(module)
    return module.ask_question(root, payload)


# ------------------------------------------------------------------ search

def search_entries(root, params):
    """契约 §4.5：GET /api/search；folder/subtree 见 folders-spec §2。"""
    try:
        from search import search as _search
    except Exception as exc:  # noqa: BLE001
        return err(500, "search 模块不可用", "%s: %s" % (type(exc).__name__, exc))
    try:
        folder, subtree = _folder_arg(params)
    except _store.InvalidFolder as exc:
        return err(400, "文件夹名非法", str(exc), "folder")
    risk = params.get("risk") or None
    unknown = [value for value in _multi_arg(risk) if value not in RISK_VALUES]
    if unknown:
        return err(400, "未知 risk", "允许: " + ", ".join(RISK_VALUES), "risk")
    system = (params.get("system") or "").strip() or None
    return _search(root, params.get("q", ""), params.get("type") or None,
                   params.get("limit", 20), folder, subtree,
                   system=system, risk=risk)


def reindex_entries(root):
    """契约 §4.5：POST /api/reindex 全量重建。"""
    try:
        from search import rebuild
    except Exception as exc:  # noqa: BLE001
        return err(500, "search 模块不可用", "%s: %s" % (type(exc).__name__, exc))
    try:
        docs, ms, _path = rebuild(root)
    except Exception as exc:  # noqa: BLE001
        return err(500, "重建索引失败", "%s: %s" % (type(exc).__name__, exc))
    return 200, {"ok": True, "docs": docs, "ms": ms}


# ----------------------------------------------------------------- entries

def _int_arg(raw, default, low, high):
    try:
        value = int(str(raw))
    except (TypeError, ValueError):
        return default
    return max(low, min(high, value))


def _folder_arg(params):
    """解析 folder / subtree 参数：返回 (folder, subtree)。

    folder=None 表示请求里没这个参数（不过滤）；"" 是显式未分类。
    query 参数在 URL 里天然是字符串，解析与校验全部交给 store 层。
    """
    if "folder" not in params:
        return None, False
    raw = params.get("folder")
    if isinstance(raw, (list, tuple)):
        raw = raw[-1] if raw else ""
    return _store.normalize_folder(raw), _store.truthy(params.get("subtree"))


FOLDER_LIMIT = 500  # 与 /api/entries 一致的扫描上限（folders-spec §2）


def folders(root, params=None):
    """folders-spec §2：GET /api/folders 聚合。

    父级不累加子级计数：前端要合计自己算。排序按 path 字典序。
    """
    params = params or {}
    limit = _int_arg(params.get("limit"), FOLDER_LIMIT, 1, FOLDER_LIMIT)
    items = _store.list_entries(root, None)
    counts = {}
    unfiled = 0
    for item in items:
        path = item.get("folder") or ""
        if not path:
            unfiled += 1
            continue
        counts[path] = counts.get(path, 0) + 1
    # 「新建文件夹」登记过但还没有笔记的路径也要出现，count 为 0；同名由
    # setdefault 去重，不会和笔记派生的计数相加。
    for path in _folder_registry.load(limit if "limit" in params else None):
        counts.setdefault(path, 0)
    return 200, {
        "folders": [{"path": path, "count": counts[path]} for path in sorted(counts)],
        "unfiled": unfiled,
        "total": len(items),
        "pinned": sum(1 for item in items if item["pinned"]),
    }


def create_folder(root, payload):
    """POST /api/folder：登记一个空文件夹，幂等；校验规则复用 store。"""
    raw = payload.get("path") if isinstance(payload, dict) else None
    try:
        path = _store.normalize_folder(raw)
    except _store.InvalidFolder as exc:
        return err(400, "文件夹名非法", str(exc))
    if not path:
        return err(400, "文件夹名非法", "文件夹路径不能为空")
    try:
        created = _folder_registry.add(path)
    except OSError as exc:
        return err(500, "文件夹登记失败", "%s: %s" % (type(exc).__name__, exc))
    return 200, {"ok": True, "path": path, "created": created}


@_store.serialize_entry_write
def delete_folder(root, params):
    """DELETE /api/folder?path=...：注销一个空文件夹。

    里面还有笔记或登记过的子文件夹时拒绝，避免用户以为删了个空壳、其实连内容
    一起没了。只动登记表，永远不碰笔记文件。
    """
    params = params or {}
    raw = params.get("path")
    if isinstance(raw, (list, tuple)):
        raw = raw[-1] if raw else ""
    try:
        path = _store.normalize_folder(raw)
    except _store.InvalidFolder as exc:
        return err(400, "文件夹名非法", str(exc))
    if not path:
        return err(400, "文件夹名非法", "文件夹路径不能为空")
    children = [p for p in _folder_registry.load() if p != path and p.startswith(path + "/")]
    if children:
        return err(400, "文件夹里还有子文件夹", "先删除：" + "、".join(sorted(children)[:3]))
    count = 0
    for item in _store.list_entries(root, None):
        folder = item.get("folder") or ""
        if folder == path or folder.startswith(path + "/"):
            count += 1
    if count:
        return err(400, "文件夹里还有笔记", "共 %d 篇，先把它们移到别的文件夹再删" % count)
    try:
        removed = _folder_registry.remove(path)
    except OSError as exc:
        return err(500, "文件夹注销失败", "%s: %s" % (type(exc).__name__, exc))
    return 200, {"ok": True, "path": path, "removed": removed}


@_store.serialize_entry_write
def rename_folder(root, payload):
    """PUT /api/folder：重命名文件夹，登记表与前缀相同的子夹、笔记一起改。

    meta.updated 不动，避免改名把整库按时间排序打乱。
    """
    payload = payload if isinstance(payload, dict) else {}
    try:
        path = _store.normalize_folder(payload.get("path"))
        to = _store.normalize_folder(payload.get("to"))
    except _store.InvalidFolder as exc:
        return err(400, "文件夹名非法", str(exc))
    if not path or not to:
        return err(400, "文件夹名非法", "文件夹路径不能为空")
    if to == path:
        return 200, {"ok": True, "path": to, "renamed": 0}
    if to.startswith(path + "/"):
        return err(400, "不能把文件夹改名到它自己的子目录下", to)

    matches = []
    target_taken = False
    for md_path in _store.iter_md_files(root):
        try:
            meta, body = _store.read_entry(md_path)
        except (_store.StoreError, UnicodeDecodeError, OSError):
            continue
        folder = _store.read_folder(meta)
        if folder == to or folder.startswith(to + "/"):
            target_taken = True
        if folder == path or folder.startswith(path + "/"):
            matches.append((md_path, meta, body, folder))

    registered = _folder_registry.load()
    if not matches and not any(p == path or p.startswith(path + "/") for p in registered):
        return err(404, "文件夹不存在", path)
    if target_taken or any(p == to or p.startswith(to + "/") for p in registered):
        return err(409, "目标文件夹已存在", to)

    try:
        _folder_registry.rename(path, to)
        for md_path, meta, body, folder in matches:
            _set_folder(meta, to + folder[len(path):])
            entry_id = str(meta.get("id") or os.path.basename(md_path)[:-3])
            _store.write_entry(root, entry_id, meta, body, path=md_path)
            _index_after_save(root, entry_id)
    except OSError as exc:
        return err(500, "文件夹重命名失败", "%s: %s" % (type(exc).__name__, exc))
    return 200, {"ok": True, "path": to, "renamed": len(matches)}


RISK_VALUES = ("low", "medium", "high")
ENV_VALUES = ("prod", "staging", "lab", "any")

# 契约 §4.19：Runbook 验证入口的入参上限
VERIFY_SCOPE_MAX = 120
VERIFY_EVIDENCE_MAX = 20
VERIFY_EVIDENCE_CHARS = 200


def _multi_arg(raw):
    """逗号分隔多值归一（risk / env），空串返回 []。"""
    return [value.strip().lower() for value in str(raw or "").split(",") if value.strip()]


def entries(root, params):
    limit = _int_arg(params.get("limit"), 50, 1, 500)
    type_ = (params.get("type") or "").strip() or None
    tag = (params.get("tag") or "").strip() or None
    q = (params.get("q") or "").strip() or None
    system = (params.get("system") or "").strip() or None
    risk = params.get("risk") or None
    env = params.get("env") or None
    if type_ and type_ not in _store.TYPE_DIRS:
        return err(400, "未知 type", "允许: " + ", ".join(sorted(_store.TYPE_DIRS)), "type")
    if [value for value in _multi_arg(risk) if value not in RISK_VALUES]:
        return err(400, "未知 risk", "允许: " + ", ".join(RISK_VALUES), "risk")
    if [value for value in _multi_arg(env) if value not in ENV_VALUES]:
        return err(400, "未知 env", "允许: " + ", ".join(ENV_VALUES), "env")
    try:
        folder, subtree = _folder_arg(params)
    except _store.InvalidFolder as exc:
        return err(400, "文件夹名非法", str(exc), "folder")
    if "page" in params or "page_size" in params:
        # 契约 §4.21：先按 front-matter 筛选计数，再只给当页读正文
        page = _int_arg(params.get("page"), 1, 1, 10 ** 9)
        page_size = _int_arg(params.get("page_size"), 50, 1, 200)
        return 200, _store.list_entries_page(root, page, page_size, type_, tag, q,
                                             folder, subtree, system=system,
                                             risk=risk, env=env, statuses=_multi_arg(params.get("status")),
                                             pinned=_store.truthy(params.get("pinned")), component=params.get("component"))
    offset = _int_arg(params.get("offset"), 0, 0, 2 ** 31 - 1)
    items = _store.list_entries(
        root, None, type_, tag, q, folder, subtree, system=system,
        risk=risk, env=env, statuses=_multi_arg(params.get("status")),
        pinned=_store.truthy(params.get("pinned")), component=params.get("component"),
    )
    next_offset = offset + limit if offset + limit < len(items) else None
    return 200, {"entries": items[offset:offset + limit], "total": len(items),
                 "next_offset": next_offset}


def tags(root):
    counts = {}
    for row in _store.list_entries(root, None):
        for name in set(row["tags"]):
            if name:
                counts[name] = counts.get(name, 0) + 1
    inactive = _tag_state.inactive_tags(root)
    return 200, {"items": [{"name": name, "count": count, "active": name not in inactive} for name, count in
                           sorted(counts.items(), key=lambda item: (-item[1], item[0]))]}


@_store.serialize_entry_write
def set_tag_active(root, payload):
    if not isinstance(payload, dict):
        return err(400, "请求体必须是对象", "")
    name = payload.get("name")
    active = payload.get("active")
    if not isinstance(name, str) or not name.strip() or type(active) is not bool:
        return err(400, "请提供标签名和布尔类型 active", "", "name")
    name = name.strip()
    current = tags(root)[1]["items"]
    if not any(item["name"] == name for item in current):
        return err(404, "标签不存在", name, "name")
    try:
        inactive = _tag_state.set_active(root, name, active)
    except OSError as exc:
        return err(500, "标签状态保存失败", str(exc))
    _record_activity(root, "tag_toggled", "", {}, ("停用" if inactive else "启用") + "标签：" + name)
    return 200, {"ok": True, "name": name, "active": not inactive}


@_store.serialize_entry_write
def rename_tag(root, payload):
    if not isinstance(payload, dict):
        return err(400, "请求体必须是对象", "")
    source = payload.get("from")
    target = payload.get("to")
    if not isinstance(source, str) or not source or not isinstance(target, str):
        return err(400, "请选择原标签并填写目标标签", "")
    target = target.strip()
    if not target or len(target) > 80 or any(ord(ch) < 32 or ch in '\"\\' for ch in target):
        return err(400, "目标标签须为 1–80 字，不能包含控制字符、双引号或反斜线", "", "to")
    if source == target:
        return 200, {"updated": 0, "failed": []}
    updated = 0
    failed = []
    for path in _store.iter_md_files(root):
        try:
            meta, body = _store.read_entry(path)
        except (_store.StoreError, UnicodeDecodeError, OSError):
            continue
        labels = _store.as_list(meta.get("tags"))
        if source not in labels:
            continue
        entry_id = os.path.basename(path)[:-3]
        meta["tags"] = list(dict.fromkeys(target if name == source else name for name in labels))
        try:
            _store.write_entry(root, entry_id, meta, body, path=path)
        except OSError:
            failed.append(entry_id)
            continue
        _index_after_save(root, entry_id)
        updated += 1
    if updated:
        _record_activity(root, "tag_renamed", "", {}, "%s → %s（%d 篇）" % (source, target, updated))
    return 200, {"updated": updated, "failed": failed}


COMPONENT_SCAN_LIMIT = 500  # 标签生成候选的扫描预算


def components(root):
    """GET /api/components：按 front-matter 的 systems 聚合组件目录。

    只做一次全库扫描，不建索引。docId 关联 type=system 的组件笔记：
    component 字段优先，其次标题、systems 命中。
    """
    buckets = {}
    doc_ids = {}
    scanned = 0
    degraded = False
    for path in _store.iter_md_files(root):
        scanned += 1
        try:
            meta, _body = _store.read_entry(path)
        except (_store.StoreError, UnicodeDecodeError, OSError):
            degraded = True
            continue
        entry_id = str(meta.get("id") or os.path.basename(path)[:-3])
        type_ = str(meta.get("type") or "")
        updated = str(meta.get("updated") or meta.get("date") or "")[:10]
        names = _store.as_list(meta.get("systems"))
        if type_ == "system":
            aliases = [str(meta.get("component") or "").strip(),
                       str(meta.get("title") or "").strip()] + names
            for alias in aliases:
                if alias.strip():
                    doc_ids.setdefault(alias.strip().lower(), entry_id)
        seen = set()
        for name in names:
            name = name.strip()
            key = name.lower()
            if not key or key in seen:
                continue
            seen.add(key)
            bucket = buckets.setdefault(key, {"name": name, "count": 0, "types": {}, "updated": ""})
            bucket["count"] += 1
            bucket["types"][type_] = bucket["types"].get(type_, 0) + 1
            if updated > bucket["updated"]:
                bucket["updated"] = updated
    items = [{"name": bucket["name"], "count": bucket["count"],
              "types": bucket["types"], "docId": doc_ids.get(name),
              "updated": bucket["updated"]}
             for name, bucket in buckets.items()]
    items.sort(key=lambda item: (-item["count"], item["name"]))
    return 200, {"items": items, "scanned": scanned, "degraded": degraded}


# ------------------------------------------------- 故障—问题—变更关联（§4.19）

RELATION_TYPES = ("incident", "problem", "change", "runbook", "guide", "system")
RELATION_SCAN_LIMIT = 500
CHAIN_AGGREGATE_TYPES = ("incident", "problem", "change", "runbook")


def _split_relation(value):
    """'type:id' -> (type, id)；无冒号 / 未知 type / 空 id 视为解析失败（None）。"""
    text = str(value or "").strip()
    if ":" not in text:
        return None
    type_, _, target_id = text.partition(":")
    type_ = type_.strip().lower()
    target_id = target_id.strip()
    if type_ not in RELATION_TYPES or not target_id:
        return None
    return type_, target_id


def _chain_node(type_, entry_id, meta=None, exists=True):
    meta = meta or {}
    status = str(meta.get("status") or "")
    return {
        "type": type_,
        "id": entry_id,
        "title": "" if not exists else str(meta.get("title") or entry_id),
        "status": status,
        "exists": bool(exists),
        "verified": bool(exists and status == "verified"),
    }


def _chain_scan(root, entry_id, meta):
    """链路口径：出边（relations）在前，指向本条的入边（全库反查）在后。

    解析失败或目标不存在的关系同时进 broken（保留原始 "type:id"）；全库扫描
    上限 RELATION_SCAN_LIMIT=500，超限 degraded=True。只读，不写盘。
    """
    index = {}
    scanned = 0
    degraded = False
    for path in _store.iter_md_files(root):
        if scanned >= RELATION_SCAN_LIMIT:
            degraded = True
            break
        scanned += 1
        try:
            item_meta, _item_body = _store.read_entry(path)
        except (_store.StoreError, UnicodeDecodeError, OSError):
            continue
        item_id = str(item_meta.get("id") or os.path.basename(path)[:-3])
        index[item_id] = item_meta

    nodes = []
    seen = set()
    broken = []
    for raw in _store.as_list(meta.get("relations")):
        parsed = _split_relation(raw)
        if parsed is None:
            broken.append(str(raw).strip())
            continue
        type_, target_id = parsed
        target_meta = index.get(target_id)
        node = _chain_node(type_, target_id, target_meta, target_meta is not None)
        key = (node["type"], node["id"])
        if key in seen:
            continue
        seen.add(key)
        nodes.append(node)
        if target_meta is None:
            broken.append(str(raw).strip())

    for item_id, item_meta in index.items():
        if item_id == entry_id:
            continue
        for raw in _store.as_list(item_meta.get("relations")):
            parsed = _split_relation(raw)
            if parsed is None or parsed[1] != entry_id:
                continue
            node = _chain_node(str(item_meta.get("type") or parsed[0]), item_id, item_meta)
            key = (node["type"], node["id"])
            if key in seen:
                continue
            seen.add(key)
            nodes.append(node)
    return nodes, broken, scanned, degraded


def entry_chain(root, entry_id):
    """GET /api/entry/<id>/chain：出边在前 + 入边在后，附 broken / scanned。"""
    path = _store.find_path(root, entry_id)
    if not path:
        return err(404, "条目不存在", entry_id)
    try:
        meta, _body = _store.read_entry(path)
    except (_store.StoreError, UnicodeDecodeError, OSError) as exc:
        return err(422, "条目解析失败", str(exc))
    nodes, broken, scanned, degraded = _chain_scan(root, entry_id, meta)
    payload = {"id": entry_id, "chain": nodes, "broken": broken, "scanned": scanned}
    if degraded:
        payload["degraded"] = True
    return 200, payload


AGGREGATE_GROUP_ORDER = ("incident", "runbook", "command", "guide",
                         "problem", "change", "scratch", "system")


def entry_aggregate(root, entry_id):
    """GET /api/entry/<id>/aggregate：组件页按 type 聚合 systems 命中（§5.6）。

    只对 type=system 生效；组件名取 component，缺失回落 title；扫描范围
    与 components() 一致，无法读取的条目标记 degraded。计数口径与 components() /
    entries?system= 完全一致：组件笔记自身的 systems 命中同样计入。
    """
    path = _store.find_path(root, entry_id)
    if not path:
        return err(404, "条目不存在", entry_id)
    try:
        meta, _body = _store.read_entry(path)
    except (_store.StoreError, UnicodeDecodeError, OSError) as exc:
        return err(422, "条目解析失败", str(exc))
    if str(meta.get("type") or "") != "system":
        return err(400, "仅 system 条目支持聚合", entry_id, "type")
    component = (str(meta.get("component") or "").strip()
                 or str(meta.get("title") or "").strip())
    needle = component.lower()
    groups = {}
    total = 0
    degraded = False
    for file_path in _store.iter_md_files(root):
        try:
            item_meta, _item_body = _store.read_entry(file_path)
        except (_store.StoreError, UnicodeDecodeError, OSError):
            degraded = True
            continue
        item_id = str(item_meta.get("id") or os.path.basename(file_path)[:-3])
        names = [str(name).strip().lower()
                 for name in _store.as_list(item_meta.get("systems"))]
        if not needle or needle not in names:
            continue
        type_ = str(item_meta.get("type") or "")
        groups.setdefault(type_, []).append({
            "id": item_id,
            "title": str(item_meta.get("title") or item_id),
            "type": type_,
            "status": str(item_meta.get("status") or ""),
            "date": str(item_meta.get("date") or ""),
        })
        total += 1
    order = {name: pos for pos, name in enumerate(AGGREGATE_GROUP_ORDER)}
    keys = sorted(groups, key=lambda name: (order.get(name, len(order)), name))
    for name in keys:
        groups[name].sort(key=lambda item: (item["date"], item["id"]), reverse=True)
    chain_nodes, _chain_broken, _chain_scanned, _chain_degraded = _chain_scan(
        root, entry_id, meta)
    chain_counts = {name: 0 for name in CHAIN_AGGREGATE_TYPES}
    for node in chain_nodes:
        if node["type"] in chain_counts:
            chain_counts[node["type"]] += 1
    payload = {"component": component, "total": total,
               "groups": {name: groups[name] for name in keys},
               "chain": chain_counts}
    if degraded:
        payload["degraded"] = True
    return 200, payload


COMPONENT_TAG_LIMIT = 30  # 标签候选最多返回条数
COMPONENT_GEN_MAX_TAGS = 20  # 一次合并的标签数上限，防止请求体把 systems 撑爆


def _meta_list(meta, field):
    return [str(value).strip() for value in _store.as_list(meta.get(field)) if str(value).strip()]


def tag_candidates(root):
    """GET /api/components/tag-candidates：全库标签候选，供「从标签生成组件」勾选。"""
    counts = {}
    linked = set()
    inactive = _tag_state.inactive_tags(root)
    scanned = 0
    degraded = False
    for index, path in enumerate(_store.iter_md_files(root)):
        if index >= COMPONENT_SCAN_LIMIT:
            degraded = True
            break
        scanned += 1
        try:
            meta, _body = _store.read_entry(path)
        except (_store.StoreError, UnicodeDecodeError, OSError):
            continue
        for name in _meta_list(meta, "systems"):
            linked.add(name)
        for tag in _meta_list(meta, "tags"):
            if tag in inactive:
                continue
            counts[tag] = counts.get(tag, 0) + 1
    items = [{"tag": tag, "count": count, "linked": tag in linked}
             for tag, count in counts.items()]
    items.sort(key=lambda item: (-item["count"], item["tag"]))
    return 200, {"items": items[:COMPONENT_TAG_LIMIT], "scanned": scanned,
                 "degraded": degraded}


def _requested_tags(value):
    """请求里的 tags：必须是字符串数组；返回去重后的列表，非法返回 None。"""
    if not isinstance(value, list):
        return None
    tags = []
    for raw in value:
        if not isinstance(raw, str):
            return None
        tag = raw.strip()
        if tag and tag not in tags:
            tags.append(tag)
    return tags


@_store.serialize_entry_write
def from_tags(root, payload):
    """POST /api/components/from-tags：把选定标签并进命中笔记的 systems。

    刻意不改 meta["updated"]：批量补元数据不该把笔记顶到「最近更新」第一位，
    所以不走 update_entry（它会把 updated 改成今天），而是 read_entry 后
    用 write_entry(..., path=path) 原地覆盖，正文与其它字段照旧。
    """
    if not isinstance(payload, dict):
        return err(400, "请求体必须是 JSON 对象", "")
    tags = _requested_tags(payload.get("tags"))
    if tags is None:
        return err(400, "tags 必须是字符串数组", "", "tags")
    if not tags:
        return err(400, "缺少要生成的标签", "至少提供一个标签", "tags")
    if len(tags) > COMPONENT_GEN_MAX_TAGS:
        return err(400, "一次最多合并 %d 个标签" % COMPONENT_GEN_MAX_TAGS,
                   "本次传入 %d 个" % len(tags), "tags")
    dry_run = payload.get("dry_run") is True

    rows = []
    known = set()
    for path in _store.iter_md_files(root):
        try:
            meta, body = _store.read_entry(path)
        except (_store.StoreError, UnicodeDecodeError, OSError):
            continue
        rows.append((path, meta, body))
        known.update(_meta_list(meta, "tags"))
    unknown = [tag for tag in tags if tag not in known]
    if unknown:
        return err(400, "未知标签", "全库没有这些标签: " + ", ".join(unknown), "tags")
    inactive = sorted(set(tags).intersection(_tag_state.inactive_tags(root)))
    if inactive:
        return err(400, "包含已停用标签", "请先启用：" + ", ".join(inactive), "tags")

    updated = 0
    skipped = 0
    for path, meta, body in rows:
        own = _meta_list(meta, "tags")
        wanted = [tag for tag in tags if tag in own]
        if not wanted:
            continue
        merged = _meta_list(meta, "systems")
        missing = [tag for tag in wanted if tag not in merged]
        if not missing:
            skipped += 1
            continue
        updated += 1
        if dry_run:
            continue
        meta["systems"] = merged + missing
        entry_id = str(meta.get("id") or os.path.basename(path)[:-3])
        meta["id"] = entry_id
        _store.write_entry(root, entry_id, meta, body, path=path)
        _index_after_save(root, entry_id)
    if updated and not dry_run:
        _record_activity(root, "component_generated", "", {}, "%d 篇笔记 · %s" % (updated, ", ".join(sorted(tags))))
    return 200, {"updated": updated, "skipped": skipped,
                 "components": sorted(tags), "dry_run": dry_run}


def get_entry(root, entry_id):
    path = _store.find_path(root, entry_id)
    if not path:
        return err(404, "条目不存在", entry_id)
    try:
        meta, body = _store.read_entry(path)
    except (_store.StoreError, UnicodeDecodeError, OSError) as exc:
        return err(422, "条目解析失败", str(exc))
    reason = _store.verify_reason(meta, body)
    task_lines = _store._todo_lines(body) if "[" in body else []
    tasks = [{"line": line, "done": done, "text": text} for line, done, text in task_lines]
    result = {
        "id": entry_id,
        # 顶层 mtime（秒）：前端打开编辑时记下真实基线，PUT 的 base_mtime 用它做冲突检测
        "mtime": int(os.path.getmtime(path)),
        "meta": meta,
        "body": body,
        "revision": _store.entry_revision(meta, body),
        "tasks": tasks,
        # 契约 §4.21：阅读页「当前版本待复核」横幅只需这一个字段，判据复用列表投影
        "review": {
            "pending": bool(reason),
            "reason": reason,
            "verified_at": str(meta.get("verify_at") or ""),
            "verify_env": str(meta.get("verify_env") or ""),
            "verify_version": str(meta.get("verify_version") or ""),
        },
    }
    if meta.get("type") == "runbook":
        result["reviews"] = []
        for record in _store.as_list(meta.get("review_log")):
            try:
                item = json.loads(base64.b64decode(record, validate=True))
            except (ValueError, UnicodeError):
                continue
            if isinstance(item, dict):
                result["reviews"].append(item)
    return 200, result


def _base_meta(type_, title, date_str, extra):
    meta = {}
    for key, value in (extra or {}).items():
        if key not in ("id", "type", "title", "date", "updated"):
            meta[str(key)] = _store.pinned_value(value) if key == "pinned" else value
    meta["type"] = type_
    meta["title"] = title
    meta["date"] = date_str
    meta["updated"] = date_str
    for field in _store.LIST_FIELDS:
        meta[field] = _store.as_list(meta.get(field))
    if type_ in STATUS_ENUM and not meta.get("status"):
        meta["status"] = DEFAULT_STATUS[type_]
    return meta


def _set_folder(meta, folder):
    """folder 写进 meta 的唯一出口：空串 = 未分类，不写键（folders-spec §1）。"""
    if folder:
        meta["folder"] = folder
    else:
        meta.pop("folder", None)
    return folder


def _folder_from(payload, extra=None):
    """取请求里的 folder 并规范化；顶层优先于 meta。非法抛 InvalidFolder。"""
    if "folder" in payload:
        raw = payload.get("folder")
    else:
        raw = (extra or {}).get("folder")
    return _store.normalize_folder(raw)


@_store.serialize_entry_write
def create_entry(root, payload):
    if not isinstance(payload, dict):
        return err(400, "请求体必须是 JSON 对象", "", None)
    type_ = str(payload.get("type") or "").strip()
    if not type_:
        return err(400, "缺少必填字段 type", "允许: " + ", ".join(sorted(_store.TYPE_DIRS)), "type")
    if type_ not in _store.TYPE_DIRS:
        return err(400, "未知 type", "允许: " + ", ".join(sorted(_store.TYPE_DIRS)), "type")
    title = payload.get("title")
    if not isinstance(title, str) or not title.strip():
        return err(400, "缺少必填字段 title", "", "title")
    body = payload.get("body")
    if body is None:
        body = ""
    if not isinstance(body, str):
        return err(400, "body 必须是字符串", "", "body")
    date_str = str(payload.get("date") or today())[:10]
    extra = payload.get("meta") or {}
    if not isinstance(extra, dict):
        return err(400, "meta 必须是对象", "", "meta")
    try:
        folder = _folder_from(payload, extra)
    except _store.InvalidFolder as exc:
        return err(400, "文件夹名非法", str(exc), "folder")

    _store.ensure_vault(root)
    entry_id = _store.make_id(root, date_str, title.strip(), type_)
    meta = _base_meta(type_, title.strip(), date_str, extra)
    meta["id"] = entry_id
    _set_folder(meta, folder)
    ordered = {"id": entry_id}
    ordered.update({k: v for k, v in meta.items() if k != "id"})
    created_path = _store.write_entry(root, entry_id, ordered, body)
    _index_after_save(root, entry_id)
    created_meta, created_body = _store.read_entry(created_path)
    _record_activity(root, "created", entry_id, created_meta)
    return 201, {"id": entry_id, "folder": folder,
                 "revision": _store.entry_revision(created_meta, created_body)}


@_store.serialize_entry_write
def update_entry(root, entry_id, payload, internal=False):
    path = _store.find_path(root, entry_id)
    if not path:
        return err(404, "条目不存在", entry_id)
    if not isinstance(payload, dict):
        return err(400, "请求体必须是 JSON 对象", "")
    base_mtime = payload.get("base_mtime")
    if base_mtime is not None:
        # 契约 §4.21：草稿保护用乐观锁；不提供时行为与旧版完全一致
        try:
            base_mtime = int(base_mtime)
        except (TypeError, ValueError):
            return err(400, "base_mtime 必须是整数秒", "", "base_mtime")
        server_mtime = int(os.path.getmtime(path))
        if server_mtime != base_mtime:
            conflict = err(409, "条目已被外部修改",
                           "服务器上的版本比你打开时新", "base_mtime")[1]
            conflict["server_mtime"] = server_mtime
            return 409, conflict
    try:
        meta, body = _store.read_entry(path)
    except (_store.StoreError, UnicodeDecodeError, OSError) as exc:
        return err(422, "条目解析失败", str(exc))

    revision = _store.entry_revision(meta, body)
    if "revision" in payload and payload["revision"] != revision:
        status, conflict = err(409, "笔记已更新，请比较最新版本后再保存", "", "revision")
        conflict["server_revision"] = revision
        return status, conflict

    patch = payload.get("meta") or {}
    if not isinstance(patch, dict):
        return err(400, "meta 必须是对象", "", "meta")
    try:
        folder = None  # None = 本次没改 folder
        if "folder" in payload:
            folder = _store.normalize_folder(payload.get("folder"))
        elif "folder" in patch:
            folder = _store.normalize_folder(patch.get("folder"))
    except _store.InvalidFolder as exc:
        return err(400, "文件夹名非法", str(exc), "folder")
    for key, value in patch.items():
        key = str(key)
        if key in ("id", "date"):  # id/date 是条目身份，PUT 只允许改 updated
            continue
        if key == "folder":  # 已被上面收口（含 400），不要再当普通标量写
            continue
        if key == "pinned":  # 契约 §4.14：pinned 只存 true/false 字符串
            meta["pinned"] = _store.pinned_value(value)
            continue
        if key in _store.LIST_FIELDS:
            meta[key] = _store.as_list(value)
        else:
            meta[key] = "" if value is None else value
    new_body = payload.get("body")
    if new_body is not None:
        if not isinstance(new_body, str):
            return err(400, "body 必须是字符串", "", "body")
        body = new_body
    # 契约 §4.21：不带 body 且不改落盘路径字段时，只重写 front-matter，
    # 正文原始字节（含 CRLF）原样保留；folder 是虚拟目录，不换路径。
    meta_only = "body" not in payload and not any(
        str(key) in ("type", "date") for key in patch)
    meta["id"] = meta.get("id") or entry_id
    meta["updated"] = today()
    meta.setdefault("date", today())
    for field in _store.LIST_FIELDS:
        meta[field] = _store.as_list(meta.get(field))
    if folder is not None:
        _set_folder(meta, folder)
    # 契约 §3.1：写盘前按「合并后的最终 type + 最终 status」校验，非法即拒（不落盘）。
    type_ = str(meta.get("type") or "")
    status_value = meta.get("status")
    status_value = "" if status_value is None else str(status_value)
    allowed = STATUS_ENUM.get(type_)
    if allowed is None:
        if status_value:
            return err(400, "非法状态值",
                       "允许: 空字符串（%s 无状态枚举）" % (type_ or "未知 type"), "status")
    elif status_value and status_value not in allowed:
        return err(400, "非法状态值", "允许: " + ", ".join(allowed), "status")
    # 契约 §4.19：Runbook 的 verified 只能由验证入口写；请求显式把 status 置为
    # verified 而验证指纹与当前正文不符时一律 400 且不落盘（正文/标题/标签的普通
    # 保存不受影响——否则「正文已修改」的待复核态永远无法产生）。
    if (not internal and type_ == "runbook" and status_value == "verified"
            and "status" in patch
            and str(meta.get("verify_body_hash") or "") != _store.body_hash(body)):
        return err(400, "请通过验证入口标记", "POST /api/entry/<id>/verify", "status")
    if meta_only:
        _store.write_meta_only(path, meta, root, entry_id)
    else:
        _store.write_entry(root, entry_id, meta, body, path=path)
    _index_after_save(root, entry_id)
    saved_meta, saved_body = _store.read_entry(path)
    if not internal:
        _record_activity(root, "updated", entry_id, saved_meta)
    return 200, {"ok": True, "id": entry_id, "folder": _store.read_folder(saved_meta),
                 "revision": _store.entry_revision(saved_meta, saved_body)}


def _verification_snapshot(body, env, version, evidence):
    return {"verify_at": time.strftime("%Y-%m-%d %H:%M"),
            "verify_body_hash": _store.body_hash(body), "verify_env": env,
            "verify_version": version, "verify_evidence": evidence}


REVIEW_OUTCOMES = {"verified": "verified", "changes": "draft", "deprecated": "deprecated"}


def _verification_text(raw, optional=False):
    if raw is None and optional:
        return ""
    if not isinstance(raw, str):
        return None
    value = raw.strip()
    if not value:
        return "" if optional else None
    if len(value) > VERIFY_SCOPE_MAX or len(value.splitlines()) != 1:
        return None
    return value


def _write_runbook_review(root, entry, review, evidence_lines):
    log = _store.as_list(entry["meta"].get("review_log"))
    encoded = json.dumps(review, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    patch = {"review_log": [*log, base64.b64encode(encoded).decode("ascii")],
             "status": REVIEW_OUTCOMES[review["outcome"]]}
    if "next_review" in review:
        patch["expires"] = review["next_review"]
    if review["outcome"] == "verified":
        patch.update(_verification_snapshot(entry["body"], review["environment"],
                                            review["version"], evidence_lines))
    status, result = update_entry(root, entry["id"],
                                  {"revision": entry["revision"], "meta": patch},
                                  internal=True)
    return get_entry(root, entry["id"]) if status == 200 else (status, result)


@_store.serialize_entry_write
def review_runbook(root, entry_id, payload):
    if not isinstance(payload, dict) or not isinstance(payload.get("revision"), str):
        return err(400, "请重新读取笔记后提交复核", "", "revision")
    status, entry = get_entry(root, entry_id)
    if status != 200:
        return status, entry
    if entry["meta"].get("type") != "runbook":
        return err(400, "仅运行手册支持复核", "", "type")
    if entry["revision"] != payload["revision"]:
        return err(409, "手册已更新，请重新阅读后复核", "", "revision")

    outcome = payload.get("outcome")
    if not isinstance(outcome, str) or outcome not in REVIEW_OUTCOMES:
        return err(400, "请选择复核结论", "", "outcome")
    review = {"at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
              "outcome": outcome, "revision": entry["revision"]}
    for field, limit in (("reviewer", 80), ("evidence", 2000)):
        raw = payload.get(field)
        value = raw.strip() if isinstance(raw, str) else ""
        if not value or len(value) > limit:
            return err(400, "请填写复核字段，长度不得超过 %d 字" % limit, "", field)
        review[field] = value
    if outcome == "verified":
        environment = _verification_text(payload.get("environment"))
        version = _verification_text(payload.get("version"), optional=True)
        if environment is None:
            return err(400, "验证环境须为非空单行文本，最多 %d 字" % VERIFY_SCOPE_MAX, "", "environment")
        if version is None:
            return err(400, "适用版本须为单行文本，最多 %d 字" % VERIFY_SCOPE_MAX, "", "version")
        review.update(environment=environment, version=version)

    expires = ""
    if outcome != "deprecated":
        raw = payload.get("next_review")
        try:
            due = datetime.date.fromisoformat(raw) if isinstance(raw, str) else None
        except ValueError:
            due = None
        if due is None or due <= datetime.date.today():
            return err(400, "下次复核日期必须晚于今天", "", "next_review")
        expires = due.isoformat()
    review["next_review"] = expires
    evidence_lines = [line.strip() for line in review["evidence"].splitlines() if line.strip()]
    result = _write_runbook_review(root, entry, review, evidence_lines)
    if result[0] == 200:
        fresh = result[1]
        _record_activity(root, "runbook_reviewed", entry_id, fresh.get("meta"),
                         REVIEW_OUTCOMES[outcome])
    return result


@_store.serialize_entry_write
def set_task_done(root, entry_id, payload):
    if (not isinstance(payload, dict) or type(payload.get("line")) is not int
            or type(payload.get("done")) is not bool or not isinstance(payload.get("revision"), str)):
        return err(400, "缺少有效的待办行号、状态或笔记版本", "")
    status, entry = get_entry(root, entry_id)
    if status != 200:
        return status, entry
    if payload["revision"] != entry["revision"]:
        return err(409, "笔记已更新，刷新待办后再试", "", "revision")
    line = payload["line"]
    task = next((item for item in entry["tasks"] if item["line"] == line), None)
    if task is None:
        return err(409, "待办已不存在，刷新后再试", "", "line")
    if task["done"] != payload["done"]:
        lines = entry["body"].split("\n")
        source = lines[line - 1]
        marker = _store.TODO_RE.match(source).start(1)
        lines[line - 1] = source[:marker] + ("x" if payload["done"] else " ") + source[marker + 1:]
        status, result = update_entry(root, entry_id, {
            "revision": entry["revision"], "body": "\n".join(lines),
        })
        if status != 200:
            return status, result
        return get_entry(root, entry_id)
    return 200, entry


# ------------------------------------------------ Runbook 验证闭环（§4.19）

def _verify_evidence(raw):
    """evidence 入参校验：字符串数组、≤20 条、每条 ≤200 字；非法返回 None。"""
    if raw is None:
        return []
    if not isinstance(raw, list):
        return None
    evidence = []
    for item in raw:
        if not isinstance(item, str):
            return None
        text = item.strip()
        if len(text) > VERIFY_EVIDENCE_CHARS or len(text.splitlines()) > 1:
            return None
        if text:
            evidence.append(text)
    if len(evidence) > VERIFY_EVIDENCE_MAX:
        return None
    return evidence


@_store.serialize_entry_write
def verify_entry(root, entry_id, payload):
    """POST /api/entry/<id>/verify：写验证指纹并把 runbook 置为 verified。"""
    status, entry = get_entry(root, entry_id)
    if status != 200:
        return status, entry
    if not isinstance(payload, dict):
        return err(400, "请求体必须是 JSON 对象", "")
    if entry["meta"].get("type") != "runbook":
        return err(400, "仅 Runbook 支持验证", "")
    if "revision" not in payload:
        return err(428, "复核需要读取时的笔记版本", "", "revision")
    if payload["revision"] != entry["revision"]:
        return err(409, "手册已更新，请重新阅读后验证", "", "revision")
    env = _verification_text(payload.get("env"))
    if env is None:
        return err(400, "验证环境须为非空单行文本，最多 %d 字" % VERIFY_SCOPE_MAX, "", "env")
    version = _verification_text(payload.get("version"), optional=True)
    if version is None:
        return err(400, "适用版本须为单行文本，最多 %d 字" % VERIFY_SCOPE_MAX, "", "version")
    evidence = _verify_evidence(payload.get("evidence"))
    if evidence is None:
        return err(400, "evidence 条目非法",
                   "最多 %d 条、每条最多 %d 字，且必须是单行字符串数组"
                   % (VERIFY_EVIDENCE_MAX, VERIFY_EVIDENCE_CHARS), "evidence")

    review = {"at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
              "outcome": "verified", "revision": entry["revision"], "source": "quick_verify",
              "environment": env, "version": version, "evidence": "\n".join(evidence)}
    status, saved = _write_runbook_review(root, entry, review, evidence)
    if status != 200:
        return status, saved
    path = _store.find_path(root, entry_id)
    _record_activity(root, "runbook_reviewed", entry_id, saved.get("meta"), "verified")
    return 200, {"entry": _store.summarize(saved["meta"], saved["body"], path, saved["mtime"]),
                 "runbook": saved}


# ------------------------------------------------------ 版本对比（§4.14）

def _version_body(root, entry_id, ref, current_path):
    """ref: 空 / current -> 当前正文；否则必须是合法 ts 且历史文件存在。"""
    if ref in ("", "current"):
        _meta, body = _store.read_entry(current_path)
        return body
    path = _store.history_path(root, entry_id, ref)
    if path is None:
        raise ValueError(ref)
    if not os.path.isfile(path):
        raise FileNotFoundError(ref)
    _meta, body = _store.read_entry(path)
    return body


def _diff_lines(old_body, new_body):
    """difflib 逐行比较：replace 拆成 del 行 + add 行，不吞行。"""
    old_lines = (old_body or "").split("\n")
    new_lines = (new_body or "").split("\n")
    matcher = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False)
    lines = []
    stats = {"add": 0, "del": 0, "same": 0}
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for line in old_lines[i1:i2]:
                lines.append({"op": "same", "text": line})
                stats["same"] += 1
        elif tag == "delete":
            for line in old_lines[i1:i2]:
                lines.append({"op": "del", "text": line})
                stats["del"] += 1
        elif tag == "insert":
            for line in new_lines[j1:j2]:
                lines.append({"op": "add", "text": line})
                stats["add"] += 1
        else:  # replace
            for line in old_lines[i1:i2]:
                lines.append({"op": "del", "text": line})
                stats["del"] += 1
            for line in new_lines[j1:j2]:
                lines.append({"op": "add", "text": line})
                stats["add"] += 1
    return lines, stats


def entry_diff(root, entry_id, params):
    path = _store.find_path(root, entry_id)
    if not path:
        return err(404, "条目不存在", entry_id)
    history = _store.list_history(root, entry_id)
    from_ref = str((params or {}).get("from") or "").strip()
    to_ref = str((params or {}).get("to") or "").strip()
    if not from_ref:
        from_ref = history[0]["ts"] if history else "current"  # 上一版 -> 当前
    if not to_ref:
        to_ref = "current"
    try:
        old_body = _version_body(root, entry_id, from_ref, path)
        new_body = _version_body(root, entry_id, to_ref, path)
    except ValueError:
        return err(400, "from/to 不合法", "%s -> %s" % (from_ref, to_ref), "from")
    except FileNotFoundError as exc:
        return err(404, "版本不存在", str(exc))
    except (_store.StoreError, UnicodeDecodeError, OSError) as exc:
        return err(422, "版本解析失败", str(exc))
    lines, stats = _diff_lines(old_body, new_body)
    return 200, {"from": from_ref, "to": to_ref, "lines": lines, "stats": stats,
                 "from_lines": len(old_body.split("\n")),
                 "to_lines": len(new_body.split("\n"))}


# ------------------------------------------------------------------- AI 草稿

def ai_incident_draft(root, payload):
    """契约 §4.14：转录 -> incident 草稿（走脱敏与预算，不写 vault）。"""
    try:
        from ai import incident
    except Exception as exc:  # noqa: BLE001
        return err(500, "ai 模块不可用", "%s: %s" % (type(exc).__name__, exc))
    return incident.handle(root, payload)


# ------------------------------------------------------ 待办 / 体检（§4.13）

def todos(root):
    return 200, _store.extract_todos(root)


def audit_report(root, params=None):
    raw = (params or {}).get("pending_page")
    page = None if raw is None else _int_arg(raw, 1, 1, 10**9)
    return 200, _store.audit(root, pending_page=page)


# ------------------------------------------------------ 导出 / 链接 / 模板

def _download_headers(filename, fallback):
    return [("Content-Disposition", _export.content_disposition(filename, fallback)),
            ("X-Content-Type-Options", "nosniff")]


def entry_export(root, entry_id, fmt="md"):
    """契约 §4.12：md 原样下载；html 生成独立可打印页面（内联 CSS、零外链）。"""
    path = _store.find_path(root, entry_id)
    if not path:
        return err(404, "条目不存在", entry_id)
    fmt = str(fmt or "md").strip().lower()
    if fmt not in ("md", "html"):
        return err(400, "format 只支持 md|html", fmt, "format")
    try:
        meta, body = _store.read_entry(path)
    except (_store.StoreError, UnicodeDecodeError, OSError) as exc:
        return err(422, "条目解析失败", str(exc))
    if fmt == "md":
        with open(path, "rb") as handle:
            data = handle.read()
        filename, fallback = _export.export_name(entry_id, meta.get("title"), "md")
        return 200, {"data": data, "content_type": "text/markdown; charset=utf-8",
                     "headers": _download_headers(filename, fallback)}
    page = _export.render_entry_page(meta, body).encode("utf-8")
    filename, fallback = _export.export_name(entry_id, meta.get("title"), "html")
    return 200, {"data": page, "content_type": "text/html; charset=utf-8",
                 "headers": _download_headers(filename, fallback)}


def export_archive(root):
    """契约 §4.12：整库 zip（排除 _derived / _trash / 隐藏目录）。"""
    try:
        data, count = _export.archive_bytes(root)
    except OSError as exc:
        return err(500, "打包失败", "%s: %s" % (type(exc).__name__, exc))
    name = _export.archive_name()
    return 200, {"data": data, "content_type": "application/zip",
                 "headers": _download_headers(name, name), "files": count}


def entry_links(root, entry_id):
    """契约 §4.12：出链 + 反链（全库扫描，上限 500 篇）。"""
    path = _store.find_path(root, entry_id)
    if not path:
        return err(404, "条目不存在", entry_id)
    try:
        _meta, body = _store.read_entry(path)
    except (_store.StoreError, UnicodeDecodeError, OSError) as exc:
        return err(422, "条目解析失败", str(exc))
    outgoing = _store.outgoing_links(root, entry_id, body)
    items, degraded = _store.backlinks(root, entry_id)
    payload = {"id": entry_id, "outgoing": outgoing, "backlinks": items}
    if degraded:
        payload["degraded"] = True
    return 200, payload


def entry_graph(root, entry_id):
    """当前条目的一跳关系图：显式链接、反链、同组件与同标签邻居。"""
    path = _store.find_path(root, entry_id)
    if not path:
        return err(404, "条目不存在", entry_id)
    try:
        meta, body = _store.read_entry(path)
    except (_store.StoreError, UnicodeDecodeError, OSError) as exc:
        return err(422, "条目解析失败", str(exc))

    center = {"id": entry_id, "title": str(meta.get("title") or entry_id),
              "type": str(meta.get("type") or ""), "center": True}
    nodes = {entry_id: center}
    edges = []
    seen_edges = set()
    degraded = False
    truncated = False

    def add_node(target_id, title="", relation=""):
        nonlocal truncated
        target_id = str(target_id or "").strip()
        if not target_id or target_id == entry_id:
            return False
        if target_id not in nodes:
            target_path = _store.find_path(root, target_id)
            target_meta = {}
            if target_path:
                try:
                    target_meta = _store.read_meta(target_path)
                except (_store.StoreError, UnicodeDecodeError, OSError):
                    pass
            if len(nodes) >= 31:
                truncated = True
                return False
            nodes[target_id] = {"id": target_id,
                                "title": str(target_meta.get("title") or title or target_id),
                                "type": str(target_meta.get("type") or "")}
        edge_key = (entry_id, target_id, relation)
        if edge_key not in seen_edges:
            edges.append({"from": entry_id, "to": target_id, "kind": relation})
            seen_edges.add(edge_key)
        return True

    for item in _store.outgoing_links(root, entry_id, body):
        if item.get("exists"):
            add_node(item.get("id"), item.get("title"), "outgoing")
    backlinks, degraded = _store.backlinks(root, entry_id)
    for item in backlinks:
        add_node(item.get("id"), item.get("title"), "backlink")

    systems = [str(value).strip() for value in _store.as_list(meta.get("systems")) if str(value).strip()]
    tags = [str(value).strip() for value in _store.as_list(meta.get("tags")) if str(value).strip()]
    system_ids = set()
    tag_ids = set()
    scanned = 0
    scan_limit = 2000
    if systems or tags:
        for candidate_path in _store.iter_md_files(root):
            if scanned >= scan_limit:
                truncated = True
                break
            scanned += 1
            candidate_id = os.path.basename(candidate_path)[:-3]
            if candidate_id == entry_id:
                continue
            try:
                candidate = _store.read_meta(candidate_path)
            except (_store.StoreError, UnicodeDecodeError, OSError):
                degraded = True
                continue
            if systems and set(_store.as_list(candidate.get("systems"))).intersection(systems):
                system_ids.add((candidate_id, str(candidate.get("title") or candidate_id)))
            if tags and set(_store.as_list(candidate.get("tags"))).intersection(tags):
                tag_ids.add((candidate_id, str(candidate.get("title") or candidate_id)))

    for relation, candidates, per_group_limit in (
            ("system", sorted(system_ids), 10), ("tag", sorted(tag_ids), 8)):
        added = 0
        for candidate_id, title in candidates:
            if candidate_id in nodes:
                edge_key = (entry_id, candidate_id, relation)
                if edge_key not in seen_edges:
                    edges.append({"from": entry_id, "to": candidate_id, "kind": relation})
                    seen_edges.add(edge_key)
                continue
            if added >= per_group_limit:
                truncated = True
                break
            if add_node(candidate_id, title, relation):
                added += 1

    return 200, {"center": entry_id, "nodes": list(nodes.values()), "edges": edges,
                 "truncated": truncated, "degraded": degraded}


def templates(root):
    return 200, {"items": _store.list_templates(root)}


def instantiate_template(root, name, payload):
    if not _store.valid_template_name(name):
        return err(400, "模板名只允许 [a-z0-9-]+", name, "name")
    template = _store.read_template(root, name)
    if template is None:
        return err(404, "模板不存在", name)
    if payload is not None and not isinstance(payload, dict):
        return err(400, "请求体必须是 JSON 对象", "")
    payload = payload or {}
    tmeta, tbody = template
    title = str(payload.get("title") or tmeta.get("title") or name).strip() or name
    type_ = str(tmeta.get("type") or "incident")
    if type_ not in _store.TYPE_DIRS:
        type_ = "incident"
    date_str = today()
    entry_id = _store.make_id(root, date_str, title, type_)
    meta = {"id": entry_id, "type": type_, "title": title, "date": date_str,
            "updated": date_str, "status": DEFAULT_STATUS.get(type_, ""),
            "systems": _store.as_list(tmeta.get("systems")),
            "tags": _store.as_list(tmeta.get("tags")), "related": []}
    extra = payload.get("meta") or {}
    if isinstance(extra, dict):
        for key, value in extra.items():
            if key in _store.LIST_FIELDS:
                meta[key] = _store.as_list(value)
            elif key not in ("id", "type", "title", "date", "updated"):
                meta[key] = "" if value is None else value
    try:
        _store.ensure_vault(root)
        _store.write_entry(root, entry_id, meta, tbody)
    except OSError as exc:
        return err(500, "创建失败", "%s: %s" % (type(exc).__name__, exc))
    _index_after_save(root, entry_id)
    _record_activity(root, "created", entry_id, meta)
    rel = os.path.relpath(_store.find_path(root, entry_id) or "", root).replace(os.sep, "/")
    return 201, {"id": entry_id, "path": rel}


# ------------------------------------------------------ 版本历史 / 回收站

def entry_history(root, entry_id):
    if not _store.find_path(root, entry_id):
        return err(404, "条目不存在", entry_id)
    return 200, {"id": entry_id, "items": _store.list_history(root, entry_id)}


def entry_history_version(root, entry_id, ts):
    path = _store.history_path(root, entry_id, ts)
    if path is None:
        return err(400, "ts 不合法", ts, "ts")
    if not os.path.isfile(path):
        return err(404, "历史版本不存在", ts)
    try:
        meta, body = _store.read_entry(path)
    except (_store.StoreError, UnicodeDecodeError, OSError) as exc:
        return err(422, "历史版本解析失败", str(exc))
    return 200, {"ok": True, "ts": ts, "meta": meta, "body": body}


@_store.serialize_entry_write
def entry_revert(root, entry_id, payload):
    if not isinstance(payload, dict):
        return err(400, "请求体必须是 JSON 对象", "")
    ts = str(payload.get("ts") or "").strip()
    if not ts:
        return err(400, "缺少必填字段 ts", "", "ts")
    history = _store.history_path(root, entry_id, ts)
    if history is None:
        return err(400, "ts 不合法", ts, "ts")
    path = _store.find_path(root, entry_id)
    if not path:
        return err(404, "条目不存在", entry_id)
    if not os.path.isfile(history):
        return err(404, "历史版本不存在", ts)
    with open(history, "rb") as handle:
        data = handle.read()
    _store.snapshot_history(root, entry_id, path)  # 恢复前先给当前版本存一份
    try:
        _store.atomic_write_bytes(path, data)
    except OSError as exc:
        return err(500, "恢复失败", "%s: %s" % (type(exc).__name__, exc))
    _index_after_save(root, entry_id)
    restored_meta = _store.read_meta(path)
    _record_activity(root, "reverted", entry_id, restored_meta, "历史版本 " + ts)
    return 200, {"ok": True, "id": entry_id, "restored_from": ts}


def trash_list(root):
    """契约 §4.18：每项含 path/id/title/type/folder/deleted_at/size/mtime。"""
    return 200, {"items": _trash.list_trash(root)}


@_store.serialize_entry_write
def trash_restore(root, payload):
    if not isinstance(payload, dict):
        return err(400, "请求体必须是 JSON 对象", "")
    relative = str(payload.get("path") or "").strip()
    if not relative:
        return err(400, "缺少必填字段 path", "", "path")
    if _store.resolve_trash_path(root, relative) is None:
        return err(400, "path 不在 _trash/ 下", relative, "path")
    try:
        entry_id, restored = _store.restore_from_trash(root, relative)
    except FileNotFoundError:
        return err(404, "文件不存在", relative)
    except (ValueError, _store.StoreError, UnicodeDecodeError, OSError) as exc:
        return err(400, "恢复失败", str(exc))
    _index_after_save(root, entry_id)
    restored_meta = {}
    restored_path = _store.find_path(root, entry_id)
    if restored_path:
        try:
            restored_meta = _store.read_meta(restored_path)
        except (_store.StoreError, UnicodeDecodeError, OSError):
            pass
    _record_activity(root, "restored", entry_id, restored_meta)
    return 200, {"ok": True, "id": entry_id, "path": restored}


def trash_purge(root, payload):
    """契约 §4.18：彻底删除。{"path": "..."} 单条 / {"all": true} 清空，二选一。

    返回 {ok, removed, failed:[{path,error}]}；越界、非 .md → 400，不存在 → 404。
    """
    if not isinstance(payload, dict):
        return err(400, "请求体必须是 JSON 对象", "")
    relative = str(payload.get("path") or "").strip()
    purge_all = payload.get("all") is True
    if relative and purge_all:
        return err(400, "path 与 all 只能二选一", "", "path")
    if not relative and not purge_all:
        return err(400, "缺少必填字段 path 或 all", "", "path")
    if purge_all:
        removed, failed = _trash.purge_trash_all(root)
        if removed:
            _record_activity(root, "purged", "", {}, "%d 条回收站条目" % removed)
        return 200, {"ok": not failed, "removed": removed, "failed": failed}
    if _trash.resolve_trash_path(root, relative) is None:
        return err(400, "path 不在 _trash/ 下", "只允许 _trash/ 下的 .md 文件", "path")
    try:
        removed_path = _trash.purge_trash_entry(root, relative)
    except FileNotFoundError:
        return err(404, "文件不存在", relative)
    except (ValueError, OSError) as exc:
        return err(400, "彻底删除失败", str(exc))
    _record_activity(root, "purged", os.path.basename(removed_path).removesuffix(".md"), {})
    return 200, {"ok": True, "removed": 1, "failed": [], "path": removed_path}


@_store.serialize_entry_write
def delete_entry(root, entry_id):
    """契约 §4.1：软删除进 _trash/<YYYY-MM-DD>/，不做硬删。"""
    path = _store.find_path(root, entry_id)
    if not path:
        return err(404, "条目不存在", entry_id)
    try:
        deleted_meta = _store.read_meta(path)
    except (_store.StoreError, UnicodeDecodeError, OSError):
        deleted_meta = {}
    try:
        trashed = _store.trash_entry(root, path)
    except FileNotFoundError:
        # 并发删除：源文件已被别的请求移走，本次按不存在处理（不得 500）
        return err(404, "条目不存在", entry_id)
    except OSError as exc:
        return err(500, "删除失败", "%s: %s" % (type(exc).__name__, exc))
    _index_after_delete(entry_id)
    _record_activity(root, "deleted", entry_id, deleted_meta)
    return 200, {"ok": True, "trashed": trashed}


# ------------------------------------------------------------------- parse

def parse_text(payload):
    """调用 S2 的 parse 包（契约 §5.1）；不可用或抛异常一律 501。"""
    try:
        from parse.transcript import parse_transcript  # noqa: WPS433
        from parse.review import build_review  # noqa: WPS433
    except Exception as exc:  # ImportError 及其他加载错误
        return err(501, "parser not ready", "%s: %s" % (type(exc).__name__, exc))
    text = (payload or {}).get("text")
    if not isinstance(text, str) or not text.strip():
        return err(400, "缺少必填字段 text", "", "text")
    try:
        session = parse_transcript(text)
        review = build_review(session)
    except Exception as exc:  # 契约 §5.1：不得 500 崩溃
        return err(501, "parser not ready", "%s: %s" % (type(exc).__name__, exc))
    return 200, {"session": session, "review": review}


# ------------------------------------------------------------------ import

def _fallback_review(session):
    """parse.review 不可用时的最小兜底：只用 session 已有事件，不编造。"""
    events = session.get("events") or []
    timeline, changes = [], []
    stats = {"cmds": 0, "outputs": 0, "hosts": 0, "gaps": 0}
    hosts = set()
    for idx, event in enumerate(events):
        if not isinstance(event, dict):
            continue
        kind = event.get("kind")
        seq = event.get("seq", idx + 1)
        host = event.get("host") or ""
        text = str(event.get("text") or "")
        if host:
            hosts.add(host)
        if kind == "cmd":
            stats["cmds"] += 1
            line = text
            nxt = events[idx + 1] if idx + 1 < len(events) else None
            if isinstance(nxt, dict) and nxt.get("kind") == "out":
                first = next((ln.strip() for ln in str(nxt.get("text") or "").splitlines() if ln.strip()), "")
                if first:
                    line = "%s → %s" % (text, first[:80])
            timeline.append({"seq": seq, "host": host, "text": line})
            lowered = text.lower()
            if any(k in lowered for k in ("restart", "systemctl", "rm ", "mv ", "chmod", "chown", "kill")):
                changes.append({"seq": seq, "cmd": text})
        elif kind == "out":
            stats["outputs"] += 1
    stats["hosts"] = len(hosts)
    stats["gaps"] = len(session.get("gaps") or [])
    unknowns = ["时间未知，按命令顺序还原"]
    unknowns.append("复盘草稿由服务端兜底生成（parse.review 不可用）")
    return {
        "title": "疑似：" + (timeline[0]["text"][:40] if timeline else "未命名事件"),
        "timeline": timeline,
        "phases": [],
        "evidence": [],
        "changes": changes,
        "unknowns": unknowns,
        "stats": stats,
    }


def _review_for(session, explicit):
    if isinstance(explicit, dict) and explicit:
        return explicit
    try:
        from parse.review import build_review
    except Exception:
        return _fallback_review(session)
    try:
        return build_review(session)
    except Exception:
        return _fallback_review(session)


def render_incident_body(review, impact=""):
    """契约 §7 的固定模板。"""
    lines = ["## 现象", (impact or "").strip(), "", "## 证据链"]
    for item in review.get("evidence") or []:
        if not isinstance(item, dict):
            continue
        lines.append("- [seq %s] %s —— %s" % (
            item.get("seq", "?"),
            str(item.get("excerpt") or "").strip(),
            str(item.get("why") or "").strip(),
        ))
    lines += ["", "## 时间线"]
    for index, item in enumerate(review.get("timeline") or [], 1):
        if not isinstance(item, dict):
            continue
        lines.append("%d. [seq %s] %s: %s" % (
            index, item.get("seq", "?"),
            item.get("host") or "", str(item.get("text") or "").strip(),
        ))
    lines += ["", "## 变更点"]
    for item in review.get("changes") or []:
        if not isinstance(item, dict):
            continue
        lines.append("- [seq %s] %s" % (item.get("seq", "?"), str(item.get("cmd") or "").strip()))
    lines += ["", "## 未解与下一步"]
    for item in review.get("unknowns") or []:
        lines.append("- %s" % str(item).strip())
    lines.append("")
    return "\n".join(lines)


def import_incident(root, payload):
    if not isinstance(payload, dict):
        return err(400, "请求体必须是 JSON 对象", "")
    session = payload.get("session")
    if not isinstance(session, dict) or not session:
        return err(400, "缺少必填字段 session", "需为 §5 的 session 对象", "session")
    review = _review_for(session, payload.get("review"))
    title = payload.get("title")
    if not isinstance(title, str) or not title.strip():
        title = str(review.get("title") or "").strip()
    if not title:
        title = "未命名 incident"
    impact = payload.get("impact")
    impact = impact.strip() if isinstance(impact, str) else ""
    systems = _store.as_list(payload.get("systems"))
    if not systems:
        systems = _store.as_list((session.get("session") or {}).get("hosts"))
    body = render_incident_body(review, impact)

    date_str = today()
    _store.ensure_vault(root)
    entry_id = _store.make_id(root, date_str, title, "incident")
    meta = {"id": entry_id, "type": "incident", "title": title, "date": date_str,
            "updated": date_str, "status": "closed"}
    if impact:
        meta["impact"] = impact
    meta["systems"] = systems
    meta["tags"] = []
    meta["related"] = []
    _store.write_entry(root, entry_id, meta, body)
    return 201, {"id": entry_id}


# ------------------------------------------------------------------ upload

_IMAGE_SIGS = (
    (b"\x89PNG\r\n\x1a\n", "png"),
    (b"\xff\xd8\xff", "jpg"),
    (b"GIF87a", "gif"),
    (b"GIF89a", "gif"),
)


def _image_ext(data, content_type):
    for sig, ext in _IMAGE_SIGS:
        if data.startswith(sig):
            return ext
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    ctype = (content_type or "").lower()
    for ext in ("png", "jpg", "jpeg", "gif", "webp"):
        if ext in ctype:
            return "jpg" if ext == "jpeg" else ext
    return "bin"


def upload(root, data, content_type):
    if not data:
        return err(400, "空上传", "请求体为空", "body")
    ext = _image_ext(data, content_type)
    digest = hashlib.sha256(data).hexdigest()[:32]
    date_str = today()
    rel = "%s/%s/%s/%s.%s" % (_store.ATTACH_DIR, date_str[:4], date_str[5:7], digest, ext)
    target = os.path.join(root, *rel.split("/"))
    os.makedirs(os.path.dirname(target), exist_ok=True)
    _atomic_bytes(target, data)
    return 201, {"path": rel}


# ------------------------------------------------------------------ 粘贴转换

INGEST_TEXT_MAX_BYTES = 8 * 1024 * 1024


HTML_IMPORT_MAX_BYTES = 8 * 1024 * 1024

FILE_IMPORT_MAX_BYTES = 70 * 1024 * 1024
FILE_IMPORT_MAX_LABEL = "%dMB" % (FILE_IMPORT_MAX_BYTES // (1024 * 1024))


def import_file(root, raw, filename, save=True):
    """本地文件导入：md / txt / html / pdf / docx 原始字节 → Markdown → 入库。"""
    try:
        from ingest import docs
    except Exception as exc:  # noqa: BLE001
        return err(500, "docs 模块不可用", "%s: %s" % (type(exc).__name__, exc))
    name = (filename or "").strip()
    if not name:
        return err(400, "缺少文件名", "用 ?name=<文件名> 传入原始文件名", field="name")
    if not raw:
        return err(400, "空文件", "请求体为空", field="body")
    if len(raw) > FILE_IMPORT_MAX_BYTES:
        return err(413, "文件过大", "上限 %s" % FILE_IMPORT_MAX_LABEL)
    if not docs.kind_of(name):
        return err(415, "不支持的文件类型",
                   "支持的扩展名：%s" % "、".join(docs.SUPPORTED_EXTS), field="name")
    try:
        data = docs.convert(raw, name)
    except docs.ConvertError as exc:
        return err(422, exc.message, exc.detail)
    except Exception as exc:  # noqa: BLE001
        return err(422, "解析失败", "%s: %s" % (type(exc).__name__, exc))
    if save and data["kind"] == "pdf":
        from ingest import pdfpages
        markdown, page_warnings = pdfpages.append_original_pages(
            root, raw, data["markdown"])
        data["markdown"] = markdown
        data["warnings"] = list(data["warnings"]) + page_warnings
    summary = {"ok": True, "title": data["title"], "chars": data["chars"],
               "kind": data["kind"], "warnings": data["warnings"]}
    if not save:
        summary["sample"] = data["markdown"][:4000]
        return 200, summary
    from wechat import save as save_entry

    status, saved = save_entry(root, {"title": data["title"],
                                      "markdown": data["markdown"],
                                      "source": name,
                                      "origin": "import:" + data["kind"]})
    if status not in (200, 201):
        return status, saved
    summary["id"] = saved.get("id")
    return 200, summary


def import_html(root, payload):
    """契约 §4.10：导入本地 HTML 文件（已保存的网页）→ Markdown → 入库。"""
    try:
        from ingest import webpage
    except Exception as exc:  # noqa: BLE001
        return err(500, "webpage 模块不可用", "%s: %s" % (type(exc).__name__, exc))
    payload = payload or {}
    html = payload.get("html")
    if not isinstance(html, str) or not html.strip():
        return err(400, "缺少 HTML 内容", "", field="html")
    if len(html.encode("utf-8")) > HTML_IMPORT_MAX_BYTES:
        return err(413, "文件过大", "上限 8MB")
    filename = str(payload.get("filename") or "").strip() or "本地网页"
    try:
        data = webpage.parse_html(html, source=filename)
    except Exception as exc:  # noqa: BLE001
        return err(422, "解析失败", "%s: %s" % (type(exc).__name__, exc))
    if not payload.get("save", True):
        return 200, {"ok": True, "title": data["title"], "markdown": data["markdown"][:4000],
                     "chars": data["chars"], "images": data.get("images", 0)}
    from wechat import save

    status, saved = save(root, {"title": data["title"], "markdown": data["markdown"],
                                "source": filename, "origin": "import:html"})
    if status not in (200, 201):
        return status, saved
    return 200, {"ok": True, "id": saved.get("id"), "title": data["title"],
                 "chars": data["chars"], "images": data.get("images", 0)}


def batch_import(root, payload):
    """契约 §4.9：批量链接导入（公众号 / 普通网页自动区分）。"""
    try:
        from ingest import batch
    except Exception as exc:  # noqa: BLE001
        return err(500, "batch 模块不可用", "%s: %s" % (type(exc).__name__, exc))
    payload = payload or {}
    urls = payload.get("urls")
    if not isinstance(urls, list):
        urls = batch.parse_urls(payload.get("text") or "")
    job, problem = batch.create(root, urls, payload.get("delay"))
    if job is None:
        return err(400, "无法开始批量导入", problem, field="urls")
    return 200, {"job_id": job["id"], "total": job["total"], "state": job["state"]}


def batch_resume(root, job_id):
    try:
        from ingest import batch
    except Exception as exc:  # noqa: BLE001
        return err(500, "batch 模块不可用", "%s: %s" % (type(exc).__name__, exc))
    job, problem = batch.resume(root, job_id)
    if job is None:
        return err(404, "任务不存在", problem)
    if problem:
        return err(409, problem, job_id)
    return 200, {"job_id": job["id"], "state": job["state"], "total": job.get("total")}


def batch_status(root, job_id):
    try:
        from ingest import batch
    except Exception as exc:  # noqa: BLE001
        return err(500, "batch 模块不可用", "%s: %s" % (type(exc).__name__, exc))
    job = batch.get(root, job_id)
    if job is None:
        return err(404, "任务不存在", job_id)
    return 200, job


@_store.serialize_entry_write
def reformat_entry(root, entry_id, payload):
    """契约 §4.8：对已有条目重新推断结构（只加结构标记，不改写文字）。"""
    path = _store.find_path(root, entry_id)
    if not path:
        return err(404, "条目不存在", entry_id)
    try:
        meta, body = _store.read_entry(path)
    except (_store.StoreError, UnicodeDecodeError, OSError) as exc:
        return err(422, "条目解析失败", str(exc))
    try:
        from ingest.reformat import reformat, repair_headings
    except Exception as exc:  # noqa: BLE001
        return err(500, "reformat 模块不可用", "%s: %s" % (type(exc).__name__, exc))
    repair_only = bool((payload or {}).get("repair_only"))
    if repair_only:
        stats = {}
        new_body, repair_stats = repair_headings(body)
        stats.update(repair_stats)
    else:
        new_body, stats = reformat(body)
        new_body, repair_stats = repair_headings(new_body)
        stats.update(repair_stats)
    changed = new_body != body
    dry = bool((payload or {}).get("dry_run"))
    if dry or not changed:
        return 200, {"ok": True, "applied": False, "changed": changed,
                     "stats": stats, "preview": new_body[:4000]}
    try:
        _store.write_entry(root, entry_id, meta, new_body, path=path)
    except OSError as exc:
        return err(500, "写入失败", str(exc))
    return 200, {"ok": True, "applied": True, "changed": True, "stats": stats}


def ingest_text(root, payload, raw_size=None):
    """契约 §4.7：粘贴内容 -> Markdown（复用 wechat.h2md / 纯文本结构推断）。"""
    try:
        from ingest import text2md
    except Exception as exc:  # noqa: BLE001
        return err(500, "ingest 模块不可用", "%s: %s" % (type(exc).__name__, exc))
    return text2md.handle(payload, raw_size=raw_size)


# ---------------------------------------------------------------- assets

def _asset_error(reason):
    return err(403, "路径不被允许", reason)


def resolve_asset(root, url_path):
    """契约 §4.3：把 /a/<rel> 解析成可流式发送的文件。

    200 时返回 {path, size, content_type, name}；越界/穿越/非附件子树/扩展名
    不在白名单一律 403，文件不存在 404。
    """
    if not isinstance(url_path, str) or not url_path.startswith(ASSET_ROUTE):
        return _asset_error("只接受 %s 开头的路径" % ASSET_ROUTE)
    relative = url_path[len(ASSET_ROUTE):]
    if not relative or "\x00" in relative:
        return _asset_error("路径为空或含非法字符")

    base = os.path.realpath(os.path.join(root, ASSET_TREE))
    # 先规范化（展开 .. 与符号链接），再判前缀；绝对路径会被 join 落到 vault 内别处
    target = os.path.realpath(os.path.join(root, *relative.split("/")))
    if target != base and not target.startswith(base + os.sep):
        return _asset_error("路径越出 %s 子树" % ASSET_TREE)

    ext = os.path.splitext(target)[1].lower()
    if ext not in ASSET_TYPES:
        return _asset_error("扩展名不在白名单（png/jpg/jpeg/webp/gif）: %r" % ext)
    if not os.path.isfile(target):
        return err(404, "附件不存在", relative)
    try:
        size = os.path.getsize(target)
    except OSError as exc:
        return err(404, "附件不存在", "%s: %s" % (type(exc).__name__, exc))
    return 200, {
        "path": target,
        "size": size,
        "content_type": ASSET_TYPES[ext],
        "name": os.path.basename(target),
    }


# ---------------------------------------------------------------- wechat

def _wechat_module(name):
    try:
        import importlib

        module = importlib.import_module("wechat")
        return getattr(module, name)
    except Exception as exc:
        return exc


def wechat_preview(root, payload):
    """契约 §4.2：公众号文章解析预览（不落 md；图片按内容寻址落附件）。"""
    handler = _wechat_module("preview")
    if isinstance(handler, Exception):
        return err(500, "wechat 模块不可用", "%s: %s" % (type(handler).__name__, handler),
                   "检查 wechat/ 包是否完整")
    return handler(root, payload)


INGEST_MAX_BODY_BYTES = 16 * 1024 * 1024
INGEST_CORS_ORIGIN = "https://mp.weixin.qq.com"  # 与 wechat/ingest.py ALLOWED_ORIGIN 一致
INGEST_CORS_HEADERS = (
    ("Access-Control-Allow-Origin", INGEST_CORS_ORIGIN),
    ("Vary", "Origin"),
)


def _ingest_module():
    try:
        import importlib

        return importlib.import_module("wechat.ingest")
    except Exception as exc:
        return exc


def wechat_ingest(root, raw_body, content_type, headers):
    """契约 §4.4：一键入库（书签跨域调用，只认 X-KB-Token）。"""
    module = _ingest_module()
    if isinstance(module, Exception):
        return err(500, "ingest 模块不可用", "%s: %s" % (type(module).__name__, module),
                   "检查 wechat/ingest.py 是否完整")
    return module.handle(root, raw_body, content_type, headers)


def wechat_bookmarklet_info(root, headers):
    """契约 §4.4：书签信息（base_url + token），由 nginx basic auth 保护。"""
    module = _ingest_module()
    if isinstance(module, Exception):
        return err(500, "ingest 模块不可用", "%s: %s" % (type(module).__name__, module),
                   "检查 wechat/ingest.py 是否完整")
    return module.bookmarklet_info(headers)


def wechat_save(root, payload):
    """契约 §4.2：存为 guide（50-guides/<Y>/<M>/<id>.md，带 source/origin）。"""
    handler = _wechat_module("save")
    if isinstance(handler, Exception):
        return err(500, "wechat 模块不可用", "%s: %s" % (type(handler).__name__, handler),
                   "检查 wechat/ 包是否完整")
    return handler(root, payload)


def _atomic_bytes(path, data):
    import tempfile

    directory = os.path.dirname(path) or "."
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
    return path
