"""知识库体检（契约 §4.13）：untagged / deadlinks / duplicates / stale / expiring。"""

import datetime
import os
import re
import time
import unicodedata

from .store_links import link_targets, resolve_link

from . import store  # 循环 import：store 的属性只在调用时读取

AUDIT_LIMIT = 200
STALE_DAYS = 90
EXPIRING_DAYS = 30  # 今日复核：已过期或 30 天内到期（设计文档 §5.1）


def normalize_title(text):
    """标题归一化：全半角、大小写、空白、常见标点。"""
    value = unicodedata.normalize("NFKC", text or "").strip().lower()
    value = re.sub(r"[\s\u3000]+", "", value)
    return re.sub(r"[，。、；：！？,.;:!?·\-—_()（）\[\]【】]+", "", value)


def _expires_days(value, today_date):
    """expires 距今天数：已过期为负；缺键或非法日期返回 None。"""
    text = str(value or "").strip()
    if not text:
        return None
    try:
        due = datetime.date.fromisoformat(text[:10])
    except (ValueError, TypeError):
        return None
    return (due - today_date).days


def audit(root, limit=AUDIT_LIMIT, pending_page=None):
    """知识库体检，待复核项可按页取回。"""
    entries = []
    now = time.time()
    today_date = datetime.date.today()
    for path in store.iter_md_files(root):
        try:
            meta, body = store.read_entry(path)
            mtime = os.path.getmtime(path)
        except (store.StoreError, UnicodeDecodeError, OSError):
            continue
        entry_id = os.path.basename(path)[:-3]
        entries.append({
            "id": entry_id,
            "title": str(meta.get("title") or entry_id),
            "date": str(meta.get("date") or ""),
            "type": str(meta.get("type") or ""),
            "tags": store.as_list(meta.get("tags")),
            "systems": store.as_list(meta.get("systems")),
            "body": body or "",
            "mtime": mtime,
            "expires": str(meta.get("expires") or "").strip(),
            "expires_days": _expires_days(meta.get("expires"), today_date),
            "folder": store.read_folder(meta),
            "verify_at": str(meta.get("verify_at") or ""),
            "reason": store.verify_reason(meta, body or ""),
        })

    by_id = {}
    by_title = {}
    for entry in entries:
        by_id[entry["id"]] = ("", entry["title"], entry["body"])
        by_title.setdefault(entry["title"].strip().lower(), entry["id"])

    untagged = []
    deadlinks = []
    stale = []
    expiring = []
    groups = {}
    for entry in entries:
        if not entry["tags"] and not entry["systems"]:
            untagged.append({"id": entry["id"], "title": entry["title"],
                             "date": entry["date"], "chars": store.body_chars(entry["body"])})
        if "[[" in entry["body"]:
            for target in link_targets(entry["body"]):
                if resolve_link(target, by_id, by_title) is None:
                    deadlinks.append({"from": entry["id"], "from_title": entry["title"],
                                      "target": target})
        days = int((now - entry["mtime"]) // 86400)
        if days >= STALE_DAYS:
            stale.append({"id": entry["id"], "title": entry["title"],
                          "date": entry["date"], "days": days})
        if (entry["expires_days"] is not None
                and entry["expires_days"] <= EXPIRING_DAYS):
            expiring.append({"id": entry["id"], "title": entry["title"],
                             "type": entry["type"], "expires": entry["expires"][:10],
                             "days": entry["expires_days"]})
        groups.setdefault(normalize_title(entry["title"]), []).append(entry["id"])

    duplicates = [{"title": key, "ids": ids} for key, ids in sorted(groups.items())
                  if len(ids) > 1 and key]
    if not duplicates:
        duplicates = []
    for item in duplicates:
        first = next((entry for entry in entries if entry["id"] == item["ids"][0]), None)
        item["title"] = first["title"] if first else item["title"]

    stale.sort(key=lambda item: -item["days"])
    expiring.sort(key=lambda item: item["days"])
    # 契约 §4.19：待复核 = runbook 已验证但正文/环境/版本已偏离验证快照（只用派生值）。
    pending_review = [{"id": entry["id"], "title": entry["title"],
                       "folder": entry["folder"], "verify_at": entry["verify_at"],
                       "reason": entry["reason"]}
                      for entry in entries if entry["reason"]]
    pending_review.sort(key=lambda item: item["id"])
    # 审计 C2：stats 补 expiring，体检页「即将到期」才能与首页「今日复核」对齐。
    stats = {"total": len(entries), "untagged": len(untagged),
             "deadlinks": len(deadlinks), "duplicates": len(duplicates),
             "stale": len(stale), "expiring": len(expiring),
             "pending_review": len(pending_review)}
    truncated = any(value > limit for key, value in stats.items() if key != "total")
    last_page = max(1, (len(pending_review) + limit - 1) // limit)
    page = min(max(1, pending_page or 1), last_page)
    offset = (page - 1) * limit
    payload = {
        "untagged": untagged[:limit],
        "deadlinks": deadlinks[:limit],
        "duplicates": duplicates[:limit],
        "stale": stale[:limit],
        "expiring": expiring[:limit],
        "pending_review": pending_review[offset:offset + limit],
        "stats": stats,
    }
    if pending_page is not None:
        payload["pending_review_pagination"] = {"page": page, "pages": last_page}
    if truncated:
        payload["truncated"] = True
    return payload


