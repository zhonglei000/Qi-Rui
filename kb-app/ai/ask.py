"""POST /api/ai/ask：检索增强问答（无引用即拒答）。"""

import json

from . import client, redact

MAX_EVIDENCE = 6000
DEFAULT_TOP_K = 8
MAX_TOP_K = 10
MAX_HISTORY = 4
MAX_OBSERVATION = 12000
PROMPT = (
    "你只能依据给定的检索证据回答问题，不许凭常识补充。\n"
    "只输出严格 JSON（不要解释、不要代码围栏）：\n"
    '{"answer": "回答，或空串表示证据不足", "cites": [{"id": "条目 id", "seq": 1}]}\n'
    "每个结论都必须带 cites；证据不足时 answer 给空串且 cites 给空数组。"
)

MODE_PROMPTS = {
    "qa": "作答取向：结论先行，再给依据；引用证据时用引号标出原话。",
    "diagnose": (
        "作答取向：首行写「初步判断：一句话结论。」，随后每步严格按下列骨架输出。"
        "骨架写在 JSON 的 answer 字符串内（JSON 外壳本身不带围栏），换行用 \\n 转义，"
        "不要在 JSON 字符串外输出任何东西：\n"
        "### 1. 短标题\n"
        "目的：这一步要看什么。\n"
        "命令：\n"
        "```\n"
        "sudo systemctl status jenkins\n"
        "```\n"
        "判断：输出满足什么就说明什么。\n"
        "### 2. 短标题\n"
        "…\n"
        "硬约束：每步一个小标题行（### N. 标题），标题不超过 24 个汉字、不写命令、不用反引号；"
        "命令必须放进 ``` 围栏代码块，不要写进正文句子；"
        "「目的：」「判断：」各自独立成行并以这两个词开头；"
        "只读优先，写操作在命令行后标注「需确认」。"
        "长度约束：最多 3 步，每步命令不超过 2 条，判断只写一句。"
    ),
    "command": (
        "作答取向：先给一个 ``` 围栏命令块（可多行），随后逐条说明参数（每行「- 参数：作用」），"
        "再给一行「风险：只读|需确认|危险」与一行「回滚：…」（没有回滚就写「回滚：无」）。"
        "每条命令都必须放在 ``` 围栏代码块里，不要写进正文句子；"
        "骨架写在 JSON 的 answer 字符串内（JSON 外壳本身不带围栏），换行用 \\n 转义，"
        "不要在 JSON 字符串外输出任何东西。"
    ),
    "runbook": (
        "作答取向：输出可勾选的步骤清单，每步一行「- [ ] 步骤」；"
        "清单后另起「验收：」与「回滚：」各一行（没有回滚写「回滚：无」）。"
        "每条命令都必须放在 ``` 围栏代码块里，不要写进正文句子；"
        "骨架写在 JSON 的 answer 字符串内（JSON 外壳本身不带围栏），换行用 \\n 转义，"
        "不要在 JSON 字符串外输出任何东西。"
        "长度约束：最多 6 条，每条不超过两句。"
    ),
}

# 各模式给模型的输出预算：骨架越复杂越容易在 512 token 处被截断成半个 JSON。
MODE_MAX_TOKENS = {"qa": 512, "command": 900, "diagnose": 1600, "runbook": 1600}
DEFAULT_MAX_TOKENS = 512


PER_ENTRY_CHARS = 1200


def _terms(question):
    """把查询拆成扁平词表（parse_terms 返回的是分组列表，必须拍平）。"""
    flat = []
    try:
        from search.query import parse_terms
        groups = parse_terms(question)
        for group in groups:
            if isinstance(group, str):
                group = [group]
            for term in group or []:
                if isinstance(term, str) and term and term not in flat:
                    flat.append(term)
    except Exception:
        flat = [t for t in question.replace("\n", " ").split(" ") if t]
    strong = [t for t in flat if len(t) >= 2]
    return strong or flat


def _relevant_chunk(body, terms, budget=PER_ENTRY_CHARS):
    """从正文里挑与问题相关的段落（比检索 snippet 信息量大得多）。"""
    import re as _re
    blocks = [b.strip() for b in _re.split(r"\n\s*\n", body or "") if b.strip()]
    if not blocks:
        return ""
    lowered = [b.lower() for b in blocks]
    scored = []
    for idx, block in enumerate(blocks):
        low = lowered[idx]
        score = sum(low.count(t.lower()) for t in terms if isinstance(t, str) and t)
        if score:
            scored.append((score, idx))
    if not scored:
        return blocks[0][:budget]
    scored.sort(key=lambda item: (-item[0], item[1]))
    picked, used = [], 0
    for _, idx in scored:
        block = blocks[idx]
        if used + len(block) > budget and picked:
            continue
        picked.append(idx)
        used += len(block)
        if used >= budget * 0.8:
            break
    picked.sort()
    return "\n\n".join(blocks[i] for i in picked)[:budget]


def _evidence(root, hits, question):
    from server import store

    terms = _terms(question)
    blocks = []
    passages = []
    total = 0
    for hit in hits:
        text = ""
        revision = ""
        try:
            path = store.find_path(root, hit["id"])
            meta, body = store.read_entry(path)
            text = _relevant_chunk(body, terms)
            revision = store.entry_revision(meta, body)
        except Exception:
            text = ""
        if not text:
            text = (hit.get("snippet") or "").replace("<mark>", "").replace("</mark>", "")[:600]
        block = "- id: %s\n  标题: %s\n  正文摘录: %s" % (
            hit["id"], hit["title"] or "", text)
        if total + len(block) > MAX_EVIDENCE:
            break
        blocks.append(block)
        total += len(block)
        # 前端要能把「答案」与「证据原文」并排看：这里把真正发给模型的摘录原样带回去
        passages.append({"id": hit["id"], "title": hit.get("title") or "", "text": text, "revision": revision})
    return "\n".join(blocks), passages


def _normalize_cites(raw, allowed_ids):
    cites = []
    for item in raw or []:
        if isinstance(item, dict):
            entry_id = str(item.get("id") or "").split("#", 1)[0].strip()
            seq = item.get("seq")
        elif isinstance(item, str):
            entry_id = item.split("#", 1)[0].strip()
            seq = None
        else:
            continue
        if entry_id not in allowed_ids:
            continue
        cite = {"id": entry_id}
        if isinstance(seq, int):
            cite["seq"] = seq
        cites.append(cite)
    return cites


def _mode(payload):
    """白名单之外（空串/非字符串/未知值）一律视为无模式。"""
    value = (payload or {}).get("mode")
    if isinstance(value, str) and value in MODE_PROMPTS:
        return value
    return ""


def _system_prompt(mode):
    if not mode:
        return PROMPT
    return PROMPT + "\n\n" + MODE_PROMPTS[mode]


def _history(payload):
    history = payload.get("history")
    if not isinstance(history, list):
        return []
    return [
        {"q": turn["q"].strip()[:500],
         "answer": turn["answer"][:750] if isinstance(turn.get("answer"), str) else ""}
        for turn in history[-MAX_HISTORY:]
        if isinstance(turn, dict) and isinstance(turn.get("q"), str) and turn["q"].strip()
    ]


def handle(root, payload):
    if redact.ai_disabled():
        return 503, {"error": "AI 已关闭", "detail": redact.disabled_detail()}
    if not client.enabled():
        return 503, {"error": "AI 未配置",
                     "detail": "缺少 KB_AI_KEY 或 " + client.KEY_FILE}
    payload = payload if isinstance(payload, dict) else {}
    question = str(payload.get("q") or "").strip()
    observation = payload.get("observation", "")
    if not isinstance(observation, str) or len(observation) > MAX_OBSERVATION:
        return 400, {"error": "现场文本最多 %d 字" % MAX_OBSERVATION, "field": "observation"}
    history = _history(payload)
    if not question:
        return 400, {"error": "缺少查询词", "detail": "", "field": "q"}
    mode = _mode(payload)
    try:
        top_k = int((payload or {}).get("top_k") or DEFAULT_TOP_K)
    except (TypeError, ValueError):
        top_k = DEFAULT_TOP_K
    top_k = max(1, min(MAX_TOP_K, top_k))

    from search import search as do_search

    status, found = do_search(root, question, None, top_k)
    if status != 200:
        return status, found
    hits = found.get("results") or []
    seen = {hit["id"] for hit in hits}
    for previous in reversed(history):
        if len(hits) >= top_k:
            break
        old_status, found = do_search(root, previous["q"], None, top_k)
        if old_status != 200:
            continue
        for hit in found.get("results") or []:
            if hit["id"] not in seen:
                hits.append(hit)
                seen.add(hit["id"])
            if len(hits) >= top_k:
                break
    if not hits:
        return 200, {"answer": "", "cites": [], "refused": True,
                     "reason": "没有检索到相关条目", "passages": [], "mode": mode,
                     "sent_chars": 0, "redacted": 0}

    if client.budget_exceeded(root):
        client.record_usage(root, "ask", 0, counted=False, ok=False)
        return 429, {"error": "超出今日预算",
                     "detail": "上限 %d 次/天" % client.budget_limit()}

    mapping = {}
    stats = {"redacted": 0}
    query = "\n".join([question, *[turn["q"] for turn in reversed(history)]])
    evidence, passages = _evidence(root, hits, query)
    context = "问题: " + question
    if history:
        context += "\n前序对话（历史判断可修正，不作引用证据）:\n" + json.dumps(history, ensure_ascii=False)
    if observation:
        context += "\n本轮现场记录（用户提供）:\n" + observation
    system_prompt = _system_prompt(mode)
    if history or observation:
        system_prompt += ("\n历史回答未经验证；若当前问题或现场记录推翻前序判断，明确修正。"
                          "引文只能取自本轮提供的知识库证据。")
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": redact.redact_text(
            context + "\n证据:\n" + evidence, mapping, stats)},
    ]
    max_tokens = MODE_MAX_TOKENS.get(mode) or DEFAULT_MAX_TOKENS
    sent_chars = redact.message_chars(messages)  # 实际送出字数（脱敏后）
    try:
        reply = client.chat(messages, max_tokens=max_tokens)
    except client.ModelError as exc:
        client.record_usage(root, "ask", 0, ok=False)
        return 502, {"error": "模型调用失败", "detail": exc.detail or exc.message}
    client.record_usage(root, "ask", (reply.get("usage") or {}).get("total_tokens", 0))
    redact.save_mapping(root, mapping)

    try:
        parsed = client.parse_json_reply(reply["content"])
    except (ValueError, TypeError) as exc:
        if (reply or {}).get("finish") == "length":
            reason = ("模型输出被截断（max_tokens 上限 %d），请缩小问题或换模式重试"
                      % max_tokens)
        else:
            reason = "模型响应不可解析: %s" % exc
        return 200, {"answer": "", "cites": [], "refused": True,
                     "reason": reason,
                     "sent_chars": sent_chars, "redacted": stats["redacted"]}

    allowed = {passage["id"] for passage in passages}
    cites = _normalize_cites(parsed.get("cites"), allowed)
    answer = str(parsed.get("answer") or "").strip()
    if not cites or not answer:
        sources = [{"id": h["id"], "title": h.get("title") or ""} for h in hits]
        return 200, {"answer": "", "cites": [], "refused": True,
                     "reason": "答案没有引用证据，已拒答", "sources": sources,
                     "passages": passages, "mode": mode,
                     "sent_chars": sent_chars, "redacted": stats["redacted"]}
    sources = [{"id": h["id"], "title": h.get("title") or ""} for h in hits]
    return 200, {"answer": answer, "cites": cites, "refused": False, "sources": sources,
                 "passages": passages, "mode": mode,
                 "sent_chars": sent_chars, "redacted": stats["redacted"]}
