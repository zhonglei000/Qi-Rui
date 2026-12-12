"""双向链接（契约 §4.12）：[[目标]] 解析、出链与反链。"""

import os
import re

from . import store  # 循环 import：store 的属性只在调用时读取

# ------------------------------------------------------ 双向链接（§4.12）

WIKI_RE = re.compile(r"\[\[([^\[\]\n]+)\]\]")
BACKLINK_LIMIT = 500
BACKLINK_BODY_BUDGET = 32 * 1024 * 1024
BT = chr(96)
FENCE_RE = re.compile("^\\s*(" + BT * 3 + "|~~~)")
CODE_SPAN_RE = re.compile(BT + "[^" + BT + "\n]*" + BT)
SHELL_CHARS = ("$", '"', "=", "<", ">", "|", ";", "(", ")", "{", "}", "&", "*", chr(92))
# 笔记名判据（U-04）：矩阵下标 [[0.07, 0.10]]、纯数字、日期、分隔线都不是链接。
NAME_CHAR_RE = re.compile(r"[A-Za-z\u4e00-\u9fff]")


def _strip_code(text):
    """去掉代码围栏与行内代码：[[ -z 判断 ]] 是 shell 语法，不是笔记链接。"""
    out, inside = [], False
    for line in (text or "").split("\n"):
        if FENCE_RE.match(line):
            inside = not inside
            continue
        out.append("" if inside else line)
    joined = "\n".join(out)
    return CODE_SPAN_RE.sub(lambda m: " " * len(m.group(0)), joined)


def link_targets(body):
    """提取 [[目标]] / [[目标|别名]] / [[目标#锚点]] 的目标部分，跳过代码、shell 表达式与非笔记名目标。"""
    targets = []
    for match in WIKI_RE.finditer(_strip_code(body)):
        raw = match.group(1).split("|", 1)[0].split("#", 1)[0].strip()
        if not raw or len(raw) > 120:
            continue
        # 目标必须像笔记名：至少一个 ASCII 字母或 CJK 汉字，且不含逗号（矩阵/坐标/参数列表）。
        if not NAME_CHAR_RE.search(raw) or "," in raw or "，" in raw:
            continue
        if any(ch in SHELL_CHARS for ch in raw):
            continue
        if raw != raw.strip():
            continue
        if raw not in targets:
            targets.append(raw)
    return targets


def _entry_index(root, limit=None):
    """扫描一次得到 {id: (path, title, body)} 与 {小写标题: id}，供链接匹配复用。"""
    by_id = {}
    by_title = {}
    for count, path in enumerate(store.iter_md_files(root)):
        if limit is not None and count >= limit:
            break
        entry_id = os.path.basename(path)[:-3]
        title = entry_id
        body = ""
        try:
            meta, body = store.read_entry(path)
            title = str(meta.get("title") or entry_id)
        except (store.StoreError, UnicodeDecodeError, OSError):
            pass
        by_id[entry_id] = (path, title, body)
        by_title.setdefault(title.strip().lower(), entry_id)
    return by_id, by_title


def resolve_link(target, by_id, by_title):
    """先按 id，再按精确标题，最后按唯一模糊标题。"""
    text = (target or "").strip()
    if not text:
        return None
    if text in by_id:
        return text, by_id[text][1]
    exact = by_title.get(text.lower())
    if exact:
        return exact, by_id[exact][1]
    lowered = text.lower()
    fuzzy = [entry_id for entry_id, value in by_id.items() if lowered in value[1].lower()]
    if len(fuzzy) == 1:
        return fuzzy[0], by_id[fuzzy[0]][1]
    return None


def outgoing_links(root, entry_id, body):
    by_id, by_title = _entry_index(root)
    items = []
    for target in link_targets(body):
        resolved = resolve_link(target, by_id, by_title)
        if resolved:
            items.append({"id": resolved[0], "title": resolved[1], "exists": True})
        else:
            items.append({"id": target, "title": target, "exists": False})
    return items


def entry_link_snapshot(root, entry_id, body, limit=BACKLINK_LIMIT,
                        body_budget=BACKLINK_BODY_BUDGET):
    """一次扫描构建出链、反链和 front-matter 索引，限制反链正文内存。

    标题/id 索引读取全库 front-matter；反链只扫描前 limit 篇，且正文总量不超过
    body_budget。超出任一上限会返回 degraded=True，避免在小内存单人部署上载入整库正文。
    返回的 index: id -> (path, title, body-or-empty, meta)。
    """
    by_id = {}
    by_title = {}
    backlink_rows = []
    body_bytes = 0
    total = 0
    degraded = False
    for path in store.iter_md_files(root):
        other_id = os.path.basename(path)[:-3]
        title = other_id
        meta = {}
        note_body = ""
        in_backlink_window = total < limit
        try:
            file_size = os.path.getsize(path)
            read_body = in_backlink_window and body_bytes + file_size <= body_budget
            if read_body:
                meta, note_body = store.read_entry(path)
                body_bytes += file_size
            else:
                meta = store.read_meta(path)
                if in_backlink_window:
                    degraded = True
        except (store.StoreError, UnicodeDecodeError, OSError):
            degraded = True
            meta = {}
            note_body = ""
        title = str(meta.get("title") or other_id)
        # 图谱和链接解析只需要这些字段；不要把大型 front-matter 扩展字段留在索引里。
        meta = {"title": title, "type": str(meta.get("type") or ""),
                "systems": store.as_list(meta.get("systems")),
                "tags": store.as_list(meta.get("tags"))}
        by_id[other_id] = (path, title, note_body, meta)
        by_title.setdefault(title.strip().lower(), other_id)
        if in_backlink_window:
            backlink_rows.append((other_id, title, note_body))
        total += 1

    outgoing = []
    for target in link_targets(body):
        resolved = resolve_link(target, by_id, by_title)
        if resolved:
            outgoing.append({"id": resolved[0], "title": resolved[1], "exists": True})
        else:
            outgoing.append({"id": target, "title": target, "exists": False})

    if total > limit:
        degraded = True
    backlinks_result = []
    for other_id, title, other_body in backlink_rows:
        if other_id == entry_id or not other_body:
            continue
        hits = 0
        contexts = []
        for line in (other_body or "").split("\n"):
            resolved = [resolve_link(raw, by_id, by_title) for raw in link_targets(line)]
            if any(item and item[0] == entry_id for item in resolved):
                hits += line.count("[[") or 1
                if len(contexts) < 2:
                    stripped = line.strip()
                    contexts.append(stripped if len(stripped) <= 60 else stripped[:60] + "…")
        if hits:
            backlinks_result.append({"id": other_id, "title": title,
                                     "count": hits, "contexts": contexts})
    backlinks_result.sort(key=lambda item: (-item["count"], item["id"]))
    return outgoing, backlinks_result, degraded, by_id


def backlinks(root, entry_id, limit=BACKLINK_LIMIT):
    """全库扫描（上限 limit 篇），返回 (items, degraded)。"""
    by_id, by_title = _entry_index(root)
    degraded = len(by_id) > limit
    scan_ids = list(by_id)[:limit] if degraded else list(by_id)
    items = []
    for other_id in scan_ids:
        if other_id == entry_id:
            continue
        _path, title, body = by_id[other_id]
        hits = 0
        contexts = []
        for line in (body or "").split("\n"):
            resolved = [resolve_link(raw, by_id, by_title) for raw in link_targets(line)]
            if any(item and item[0] == entry_id for item in resolved):
                hits += line.count("[[") or 1
                if len(contexts) < 2:
                    stripped = line.strip()
                    contexts.append(stripped if len(stripped) <= 60 else stripped[:60] + "…")
        if hits:
            items.append({"id": other_id, "title": title, "count": hits, "contexts": contexts})
    items.sort(key=lambda item: (-item["count"], item["id"]))
    return items, degraded


