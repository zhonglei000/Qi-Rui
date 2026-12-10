"""POST /api/ai/summarize：条目摘要（引用校验 + 缓存 + 预算）。"""

import hashlib
import json
import os
import re
import time

from server import store

from . import client, redact

MAX_INPUT = 8000
MAX_TLDR = 3
MAX_KEYWORDS = 8
TOKEN_RE = re.compile(r"[0-9A-Za-z_]{2,}|[\u4e00-\u9fff]{2,}")

PROMPT = (
    "你是运维知识库的摘要器。只依据给定正文，不要臆造。\n"
    "只输出严格 JSON（不要任何解释、不要代码围栏）：\n"
    '{"tldr": ["最多 3 条，每条一句话"], "keywords": ["最多 8 个"],'
    ' "cause": "一句话根因", "cites": ["<给定条目 id>"]}\n'
    "cites 必须非空且只能引用给定的条目 id。"
)

LEVEL_HINTS = {
    "brief": "要求：最多 2 条 tldr，每条不超过 25 个字，只说结论，不解释。",
    "standard": "要求：最多 3 条 tldr，每条 25-60 字，结论 + 一句依据。",
    "detail": "要求：4-5 条 tldr，每条 60-120 字，包含具体命令/参数/判据等可核查信息。",
}

VIEW_HINTS = {
    "tech": "视角：技术复盘（面向自己下次排障）。",
    "report": "视角：向上汇报（先结论、再影响与处置，不要罗列命令）。",
    "steps": "视角：操作清单（把可执行动作按顺序列出，每条以动词开头）。",
}


def _prompt(level, view):
    return PROMPT + LEVEL_HINTS.get(level, LEVEL_HINTS["standard"]) + VIEW_HINTS.get(view, VIEW_HINTS["tech"])


def digest_path(root, entry_id):
    return os.path.join(client.derived_dir(root, "digest"), entry_id + ".md")


def _source_hash(body):
    return hashlib.sha256((body or "").encode("utf-8")).hexdigest()[:32]


def _grounded(sentence, body, keywords):
    """一句结论要在原文里找得到依据：命中关键词，或含 ≥2 字的原文片段。"""
    for keyword in keywords:
        if keyword and keyword in sentence and keyword in body:
            return True
    for token in TOKEN_RE.findall(sentence or ""):
        if token in body:
            return True
    return False


def _valid_cites(cites, entry_id):
    cleaned = []
    for cite in cites or []:
        if not isinstance(cite, str):
            continue
        head = cite.split("#", 1)[0].strip()
        if head != entry_id and cite.strip() != entry_id:
            continue
        cleaned.append(cite.strip())
    return cleaned


def _render(data, entry_id, source_hash):
    lines = ["---", "id: " + entry_id, "source_hash: " + source_hash,
             "model: " + client.model_name(),
             "ts: " + time.strftime("%Y-%m-%dT%H:%M:%S"), "---", "", "## TL;DR"]
    lines += ["- " + item for item in data["tldr"]] or ["- (无)"]
    lines += ["", "## 关键词", ", ".join(data["keywords"])]
    lines += ["", "## 根因", data["cause"] or "(无)"]
    lines += ["", "## 引用"] + ["- " + cite for cite in data["cites"]]
    return "\n".join(lines) + "\n"


def _parse_digest(text):
    header, body = store.split_front_matter(text)
    meta = store.parse_header(header)
    data = {"tldr": [], "keywords": [], "cause": "", "cites": []}
    section = ""
    for line in body.split("\n"):
        if line.startswith("## "):
            section = line[3:].strip()
            continue
        stripped = line.strip()
        if not stripped:
            continue
        if section == "TL;DR" and stripped.startswith("- "):
            data["tldr"].append(stripped[2:].strip())
        elif section == "关键词":
            data["keywords"] = [item.strip() for item in stripped.split(",") if item.strip()]
        elif section == "根因":
            data["cause"] = stripped
        elif section == "引用" and stripped.startswith("- "):
            data["cites"].append(stripped[2:].strip())
    return meta, data


def read_cache(root, entry_id, source_hash):
    path = digest_path(root, entry_id)
    try:
        with open(path, "r", encoding="utf-8") as handle:
            text = handle.read()
    except OSError:
        return None
    try:
        meta, data = _parse_digest(text)
    except (store.StoreError, ValueError):
        return None
    if meta.get("source_hash") != source_hash:
        return None
    return data


def handle(root, payload):
    if redact.ai_disabled():
        return 503, {"error": "AI 已关闭", "detail": redact.disabled_detail()}
    if not client.enabled():
        return 503, {"error": "AI 未配置",
                     "detail": "缺少 KB_AI_KEY 或 " + client.KEY_FILE}
    entry_id = str((payload or {}).get("id") or "").strip()
    if not entry_id:
        return 400, {"error": "缺少必填字段 id", "detail": "", "field": "id"}
    path = store.find_path(root, entry_id)
    if not path:
        return 404, {"error": "条目不存在", "detail": entry_id}
    try:
        meta, body = store.read_entry(path)
    except (store.StoreError, OSError) as exc:
        return 422, {"error": "条目解析失败", "detail": str(exc)}

    payload = payload or {}
    force = bool(payload.get("force"))
    level = str(payload.get("level") or "standard")
    view = str(payload.get("view") or "tech")
    if level not in LEVEL_HINTS:
        level = "standard"
    if view not in VIEW_HINTS:
        view = "tech"

    truncated = len(body) > MAX_INPUT
    source_hash = _source_hash(body + "|" + level + "|" + view)
    cached = None if force else read_cache(root, entry_id, source_hash)
    if cached is not None:
        return 200, {"ok": True, "tldr": cached["tldr"][:MAX_TLDR],
                     "keywords": cached["keywords"][:MAX_KEYWORDS],
                     "cause": cached["cause"], "cites": cached["cites"],
                     "cached": True, "truncated": truncated,
                     "level": level, "view": view,
                     "sent_chars": 0, "redacted": 0}

    if client.budget_exceeded(root):
        client.record_usage(root, "summarize", 0, counted=False, ok=False)
        return 429, {"error": "超出今日预算",
                     "detail": "上限 %d 次/天" % client.budget_limit()}

    mapping = {}
    stats = {"redacted": 0}
    title = str(meta.get("title") or "")
    excerpt = body[:MAX_INPUT]
    user_text = "条目 id: " + entry_id + "\n标题: " + title + "\n正文:\n" + excerpt
    messages = [
        {"role": "system", "content": _prompt(level, view)},
        {"role": "user", "content": redact.redact_text(user_text, mapping, stats)},
    ]
    sent_chars = redact.message_chars(messages)  # 实际送出字数（脱敏后）
    try:
        reply = client.chat(messages)
    except client.ModelError as exc:
        client.record_usage(root, "summarize", 0, ok=False)
        return 502, {"error": "模型调用失败", "detail": exc.detail or exc.message}
    client.record_usage(root, "summarize", (reply.get("usage") or {}).get("total_tokens", 0))
    redact.save_mapping(root, mapping)

    try:
        parsed = client.parse_json_reply(reply["content"])
    except (ValueError, TypeError) as exc:
        return 502, {"error": "模型响应不可解析", "detail": str(exc)}

    keywords = [str(item).strip() for item in parsed.get("keywords") or [] if str(item).strip()][:MAX_KEYWORDS]
    cites = _valid_cites(parsed.get("cites"), entry_id)
    if not cites:
        return 502, {"error": "模型未给出有效引用",
                     "detail": "cites 必须非空且引用 " + entry_id}
    tldr = []
    for sentence in (parsed.get("tldr") or [])[:MAX_TLDR]:
        text = str(sentence).strip()
        if text and _grounded(text, body, keywords):
            tldr.append(text)
    cause = str(parsed.get("cause") or "").strip()
    if cause and not _grounded(cause, body, keywords):
        cause = ""

    data = {"tldr": tldr, "keywords": keywords, "cause": cause, "cites": cites}
    with open(digest_path(root, entry_id), "w", encoding="utf-8") as handle:
        handle.write(_render(data, entry_id, source_hash))
    return 200, {"ok": True, "tldr": tldr, "keywords": keywords, "cause": cause,
                 "cites": cites, "cached": False, "truncated": truncated,
                 "sent_chars": sent_chars, "redacted": stats["redacted"]}
