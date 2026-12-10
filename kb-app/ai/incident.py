"""AI 转录 → incident 草稿（契约 §4.14）：只依据转录、走脱敏与预算、不写 vault。"""

import re

from . import client, redact

MAX_INPUT = 12000
MIN_EVIDENCE = 3
QUOTE_MAX = 80
PLACEHOLDER = "（转录中未体现）"
SECTION_TITLES = ("现象", "影响", "证据链", "根因（推断）", "处置", "待办")
HEADING_RE = re.compile(r"^##\s+(.+)$", re.M)

PROMPT = '你是运维事故草稿助手。只能依据用户给你的终端转录写，不许编造。\n输出两段，用下面两个标记分隔；不要解释、不要代码围栏：\n===EVIDENCE===\nL3 | 转录第 3 行的原文片段（逐字，<=80 字）\nL7 | 另一条证据\n（至少 3 条，格式就是 L行号 | 原文片段）\n===MARKDOWN===\n## 现象\n...\n## 影响\n...\n## 证据链\n...\n## 根因（推断）\n...\n## 处置\n...\n## 待办\n...\n六个小节必须按此顺序出现；转录里没有的信息写「（转录中未体现）」，不要猜。'


def _ensure_sections(markdown):
    """补齐缺失的小节，返回 (markdown, sections)。"""
    text = (markdown or "").strip()
    for title in SECTION_TITLES:
        if ("## " + title) not in text:
            text = text + "\n\n## " + title + "\n\n" + PLACEHOLDER
    text = text.strip() + "\n"
    sections = [title for title in SECTION_TITLES if ("## " + title) in text]
    return text, sections


def _validate_evidence(raw, transcripts):
    """quote 必须逐字出现在转录里，line 以真实命中行为准。"""
    prepared = []
    for text in transcripts:
        prepared.append([line.strip() for line in (text or "").split("\n")])
    out = []
    seen = set()
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        quote = str(item.get("quote") or "").strip()
        if not quote or len(quote) > QUOTE_MAX:
            continue
        for lines in prepared:
            hit = None
            for index, line in enumerate(lines, 1):
                if quote and quote in line:
                    hit = index
                    break
            if hit is not None:
                key = (hit, quote)
                if key not in seen:
                    seen.add(key)
                    out.append({"line": hit, "quote": quote})
                break
    return out



EVIDENCE_MARK = "===EVIDENCE==="
MARKDOWN_MARK = "===MARKDOWN==="
EVIDENCE_RE = re.compile('^\\s*L?(\\d+)\\s*[|:：]\\s*(.+)$')


def _parse_reply(content):
    """按标记切分模型输出；容错：标记被代码围栏包住、evidence 段缺失。"""
    text = (content or "").strip().replace(chr(96) * 3, "")
    upper = text.upper()
    md_at = upper.find(MARKDOWN_MARK)
    if md_at < 0:
        return None
    ev_at = upper.find(EVIDENCE_MARK)
    ev_text = text[ev_at + len(EVIDENCE_MARK):md_at] if 0 <= ev_at < md_at else ""
    md_text = text[md_at + len(MARKDOWN_MARK):].strip()
    evidence = []
    for line in ev_text.split(chr(10)):
        match = EVIDENCE_RE.match(line)
        if not match:
            continue
        evidence.append({"line": int(match.group(1)), "quote": match.group(2).strip()})
    return {"markdown": md_text, "evidence": evidence}

def handle(root, payload):
    if not client.enabled():
        return 503, {"error": "AI 未配置", "detail": "缺少 KB_AI_KEY 或 " + client.KEY_FILE}
    payload = payload if isinstance(payload, dict) else {}
    text = payload.get("text")
    text = text if isinstance(text, str) else ""
    if not text.strip():
        return 400, {"error": "缺少内容", "detail": "text 不能为空", "field": "text"}
    if len(text) > MAX_INPUT:
        return 413, {"error": "内容过大", "detail": "上限 12k 字符"}
    if client.budget_exceeded(root):
        client.record_usage(root, "incident-draft", 0, counted=False, ok=False)
        return 429, {"error": "超出今日预算", "detail": "上限 %d 次/天" % client.budget_limit()}

    mapping = {}
    redacted = redact.redact_text(text, mapping)
    messages = [
        {"role": "system", "content": PROMPT},
        {"role": "user", "content": "转录（逐行，行号从 1 开始）：\n" + redacted},
    ]
    try:
        reply = client.chat(messages)
    except client.ModelError as exc:
        client.record_usage(root, "incident-draft", 0, ok=False)
        return 502, {"error": "模型调用失败", "detail": exc.detail or exc.message}
    usage = (reply.get("usage") or {}).get("total_tokens", 0)
    client.record_usage(root, "incident-draft", usage)
    redact.save_mapping(root, mapping)

    try:
        parsed = _parse_reply(reply.get("content") or "")
        if parsed is None:
            return 502, {"error": "模型响应不可解析", "detail": "缺少 ===MARKDOWN=== 标记"}
        parsed = {"title": "", "markdown": parsed["markdown"], "evidence": parsed["evidence"]}
    except (ValueError, TypeError) as exc:
        return 502, {"error": "模型响应不可解析", "detail": str(exc)}

    markdown, sections = _ensure_sections(str(parsed.get("markdown") or ""))
    evidence = _validate_evidence(parsed.get("evidence"), [text, redacted])
    if len(evidence) < MIN_EVIDENCE:
        return 502, {"error": "草稿缺少证据引用",
                     "detail": "有效证据 %d 条，少于 %d 条" % (len(evidence), MIN_EVIDENCE)}
    title = str(parsed.get("title") or payload.get("title") or "").strip() or "未命名 incident 草稿"
    return 200, {"ok": True, "title": title, "markdown": markdown, "sections": sections,
                 "evidence": evidence, "truncated": False}
