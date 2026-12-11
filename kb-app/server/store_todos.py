"""待办中心（契约 §4.13）：扫描 - [ ] / - [x]，跳过代码围栏。"""

import os
import re

from . import store  # 循环 import：store 的属性只在调用时读取

# ------------------------------------------------------ 待办 / 体检（§4.13）

TODO_RE = re.compile(r"^\s*[-*+]\s+\[([ xX])\]\s*(.*)$")
CODE_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
TODO_LIMIT = 200


def _todo_lines(body):
    """逐行提取待办，跳过代码围栏内部。返回 [(line_no, done, text)]。"""
    items = []
    fence = ""
    for number, line in enumerate((body or "").split("\n"), 1):
        marker = CODE_FENCE_RE.match(line)
        if fence:
            if (marker and marker.group(1)[0] == fence[0]
                    and len(marker.group(1)) >= len(fence) and not marker.group(2).strip()):
                fence = ""
            continue
        if marker:
            fence = marker.group(1)
            continue
        match = TODO_RE.match(line)
        if not match:
            continue
        items.append((number, match.group(1).lower() == "x", match.group(2).strip()))
    return items


def extract_todos(root, limit=TODO_LIMIT):
    """全库待办：未完成在前，其次 date 新→旧。"""
    items = []
    for path in store.iter_md_files(root):
        try:
            meta, body = store.read_entry(path)
        except (store.StoreError, UnicodeDecodeError, OSError):
            continue
        if "[ ]" not in body and "[x]" not in body.lower():
            continue
        entry_id = os.path.basename(path)[:-3]
        revision = store.entry_revision(meta, body)
        for number, done, text in _todo_lines(body):
            items.append({
                "id": entry_id,
                "title": str(meta.get("title") or entry_id),
                "text": text,
                "line": number,
                "revision": revision,
                "done": done,
                "date": str(meta.get("date") or ""),
                "type": str(meta.get("type") or ""),
                "tags": store.as_list(meta.get("tags")),
            })
    items.sort(key=lambda item: (item["done"], _neg_date(item["date"]), item["id"], item["line"]))
    total = len(items)
    open_count = sum(1 for item in items if not item["done"])
    payload = {"total": total, "open": open_count, "items": items[:limit]}
    if total > limit:
        payload["truncated"] = True
    return payload



def _neg_date(date_str):
    """date 新→旧：把 YYYY-MM-DD 取负数排序（空串排最后）。"""
    text = (date_str or "").replace("-", "")
    if not text.isdigit():
        return (0, 0)
    return (-int(text), 1)


