"""POST /api/ai/ask：检索增强问答（无引用即拒答）。

v19：长会话保留最近轮次、引用绑定源笔记版本、证据不足时索取缺失信息。
"""

import hashlib
import json
import os
import re
import time

from . import client, redact, session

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
        "改判约束：若本轮证据与本会话此前结论冲突，answer 第一行必须写「修正判断：<新结论>」，"
        "第二段必须写「依据：<本轮证据 id + 原话>」；没有新证据不许改判。"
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
VERSION_HEX = 16
MAX_HISTORY_TURNS = 3
HISTORY_ANSWER_CHARS = 600
MAX_HISTORY_CHARS = 2000
MAX_MISSING = 3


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
        path = store.find_path(root, hit["id"])
        if not path:
            continue
        try:
            with open(path, "rb") as handle:
                raw = handle.read()
                mtime = int(os.fstat(handle.fileno()).st_mtime)
            meta, body = store.parse_entry(raw.decode("utf-8"))
        except (OSError, UnicodeError, store.StoreError):
            continue
        text = _relevant_chunk(body, terms)
        if not text:
            continue
        title = meta.get("title") or hit.get("title") or ""
        version = hashlib.sha256(raw).hexdigest()[:VERSION_HEX]
        revision = store.entry_revision(meta, body)
        block = "- id: %s\n  标题: %s\n  正文摘录: %s" % (hit["id"], title, text)
        if total + len(block) > MAX_EVIDENCE:
            break
        blocks.append(block)
        total += len(block)
        # 前端要能把「答案」与「证据原文」并排看：这里把真正发给模型的摘录原样带回去
        passages.append({"id": hit["id"], "title": title, "text": text,
                         "version": version, "mtime": mtime, "revision": revision})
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


# ------------------------------------------------------- 版本绑定与有效性（v19 §3）

def _fingerprint(path):
    """源笔记磁盘原文的 sha256 前 16 位 + mtime；读不到就是（空, 0, False）。"""
    if not path:
        return "", 0, False
    digest = hashlib.sha256()
    try:
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(65536), b""):
                digest.update(chunk)
        mtime = int(os.path.getmtime(path))
    except OSError:
        return "", 0, False
    return digest.hexdigest()[:VERSION_HEX], mtime, True


def citation_versions(root, payload):
    """返回已保存引用对应的磁盘版本，无需调用模型。"""
    from server import store

    ids = payload.get("ids") if isinstance(payload, dict) else None
    if not isinstance(ids, list) or not 1 <= len(ids) <= 100 or any(
            not isinstance(entry_id, str) or not store.ID_RE.fullmatch(entry_id) for entry_id in ids):
        return 400, {"error": "ids 必须包含 1 至 100 个有效笔记编号"}
    wanted = set(ids)
    paths = {}
    for entry_id, path in store.iter_ids(root):
        if entry_id in wanted:
            paths.setdefault(entry_id, path)
            if len(paths) == len(wanted):
                break

    items = []
    for entry_id in dict.fromkeys(ids):
        path = paths.get(entry_id)
        state = "missing"
        version = ""
        if path:
            version, _mtime, alive = _fingerprint(path)
            state = "present" if alive else "unavailable"
        items.append({"id": entry_id, "state": state, "version": version})
    return 200, {"items": items}


def _binding(root, entry_id, title=""):
    """把条目绑定到「此刻的源笔记版本」：alive=False 表示已删除或不可读。"""
    from server import store

    path = store.find_path(root, entry_id)
    if not path:
        return {"id": entry_id, "title": title or "", "version": "", "mtime": 0,
                "alive": False}
    try:
        meta, _body = store.read_entry(path)
    except Exception:
        meta = {}
    version, mtime, alive = _fingerprint(path)
    return {"id": entry_id, "title": meta.get("title") or title or "",
            "version": version, "mtime": mtime, "alive": alive}


def _bind_cites(root, cites, passages):
    """只返回仍可验证、且与作答时原文相同的引用快照。"""
    kept, invalid = [], 0
    snapshots = {item["id"]: item for item in passages}
    for cite in cites:
        bound = _binding(root, cite["id"])
        snapshot = snapshots.get(cite["id"])
        if not bound["alive"] or not snapshot or bound["version"] != snapshot["version"]:
            invalid += 1
            continue
        stable = {key: snapshot[key] for key in ("id", "title", "version", "mtime", "revision")}
        stable["alive"] = True
        if "seq" in cite:
            stable["seq"] = cite["seq"]
        kept.append(stable)
    return kept, invalid


def _sources(root, hits):
    """候选来源也带版本戳，前端才说得出「依据哪个版本」。"""
    out = []
    for hit in hits:
        bound = _binding(root, hit["id"], hit.get("title") or "")
        out.append({"id": hit["id"], "title": bound["title"],
                    "version": bound["version"], "mtime": bound["mtime"]})
    return out


# --------------------------------------------------------- 会话上文（v19 §2）

def _session_id(payload):
    value = (payload or {}).get("session_id")
    if isinstance(value, str) and session.valid_id(value.strip()):
        return value.strip()
    return ""


def _history_texts(history):
    """最近 3 轮压成上文块：问题 + 上轮 answer 前 600 字 + 上轮条目 id。

    总字数上限 2000：从最新往回装，装不下的最旧轮次直接丢。
    """
    turns = list((history or {}).get("turns") or [])[-MAX_HISTORY_TURNS:]
    picked, used = [], 0
    for item in reversed(turns):
        ids = [str(i) for i in (item.get("ids") or []) if isinstance(i, str)]
        text = "上文问题：%s\n上文结论：%s\n上文条目：%s" % (
            str(item.get("q") or "")[:200],
            str(item.get("answer") or "")[:HISTORY_ANSWER_CHARS] or "（未作答）",
            ", ".join(ids) or "（无）")
        if used + len(text) > MAX_HISTORY_CHARS and picked:
            break
        picked.append(text)
        used += len(text)
    picked.reverse()
    return picked, len(picked)


def _record(root, sid, turn_no, history_turns, question, body):
    """把本轮写进会话文件并回填会话字段；状态目录不可写也不拖垮回答。"""
    turn = {
        "q": question,
        "answer": str(body.get("answer") or ""),
        "cites": [{"id": cite["id"], "title": cite.get("title") or "",
                   "version": cite.get("version") or "", "mtime": cite.get("mtime") or 0}
                  for cite in (body.get("cites") or []) if isinstance(cite, dict)],
        "ids": [cite["id"] for cite in (body.get("cites") or []) if isinstance(cite, dict)],
        "missing": list(body.get("missing") or []),
        "at": int(time.time()),
    }
    try:
        sid = session.append(root, sid, turn)
    except OSError:
        pass
    body["session_id"] = sid
    body["turn"] = turn_no
    body["history_turns"] = history_turns
    return 200, body


# ------------------------------------------------------- 缺失信息（v19 §4）

SLOT_PATTERNS = (
    ("component", re.compile(r"[A-Za-z][A-Za-z0-9_.\-]{2,}"),
     "缺少涉及的组件名或服务名（如 jenkins、nginx、mysql）"),
    ("error", re.compile(r"报错|错误|异常|失败|超时|error|Error|ERROR|exit\s*code|"
                         r"traceback|5\d\d|日志"),
     "缺少具体报错文本或错误码"),
    ("time", re.compile(r"\d{1,2}[:：]\d{2}|\d{4}-\d{1,2}-\d{1,2}|\d+\s*(分钟|小时|天)前|"
                        r"今天|昨天|前天|刚才|刚刚|上午|下午|晚上|凌晨|最近|上周|今早"),
     "缺少故障发生时间（大致时间点或时间范围）"),
    ("env", re.compile(r"生产|测试|预发|灰度|环境|主机|机器|容器|docker|k8s|kubernetes|"
                       r"集群|pod|节点|线上|内网|外网"),
     "缺少运行环境（主机/容器/集群）"),
)


def _missing(question):
    """按问题缺的槽位规则化给出 1–3 条缺失信息（不额外调模型）。"""
    text = str(question or "")
    missing = [hint for _name, pattern, hint in SLOT_PATTERNS if not pattern.search(text)]
    if not missing:
        missing.append("缺少能与检索结果对应的具体线索（条目 id 或原文片段）")
    return missing[:MAX_MISSING]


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
    payload_history = _history(payload)
    if not question:
        return 400, {"error": "缺少查询词", "detail": "", "field": "q"}
    mode = _mode(payload)
    try:
        top_k = int((payload or {}).get("top_k") or DEFAULT_TOP_K)
    except (TypeError, ValueError):
        top_k = DEFAULT_TOP_K
    top_k = max(1, min(MAX_TOP_K, top_k))

    sid_in = _session_id(payload)
    session_data = session.load(root, sid_in) if sid_in else None
    sid = sid_in if session_data else session.new_id()
    turn_no = int(session_data["turn"]) + 1 if session_data else 1
    session_turns = list((session_data or {}).get("turns") or [])[-MAX_HISTORY_TURNS:]
    # 显式 history（前端每轮带上最近 4 轮）优先；没有会话 id 的老客户端退回会话存档
    history = payload_history or [
        {"q": str(turn.get("q") or "")[:500],
         "answer": str(turn.get("answer") or "")[:750]}
        for turn in session_turns if str(turn.get("q") or "").strip()
    ]
    # 会话存档另有「上文问题/上文结论/上文条目」块：作为独立 system 消息送出，
    # 2000 字预算装不下的最旧轮次直接丢（history_turns 回填实际带上几轮）。
    history_texts, history_turns = _history_texts(session_data)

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
        return _record(root, sid, turn_no, history_turns, question, {
            "answer": "", "cites": [], "refused": True,
            "reason": "没有检索到相关条目", "passages": [], "mode": mode,
            "sent_chars": 0, "redacted": 0, "missing": _missing(question),
            "invalid_cites": 0})

    if client.budget_exceeded(root):
        client.record_usage(root, "ask", 0, counted=False, ok=False)
        return 429, {"error": "超出今日预算",
                     "detail": "上限 %d 次/天" % client.budget_limit()}

    mapping = {}
    stats = {"redacted": 0}
    query = "\n".join([question, *[turn["q"] for turn in reversed(history)]])
    evidence, passages = _evidence(root, hits, query)
    if not passages:
        return _record(root, sid, turn_no, history_turns, question, {
            "answer": "", "cites": [], "refused": True,
            "reason": ("引用的源笔记已删除" if all(not _binding(root, hit["id"])["alive"] for hit in hits)
                       else "未取得可引用的笔记正文"),
            "passages": [], "mode": mode, "sent_chars": 0, "redacted": 0,
            "invalid_cites": len(hits)})
    context = "问题: " + question
    if history:
        context += "\n前序对话（历史判断可修正，不作引用证据）:\n" + json.dumps(history, ensure_ascii=False)
    if observation:
        context += "\n本轮现场记录（用户提供）:\n" + observation
    system_prompt = _system_prompt(mode)
    if history or observation:
        system_prompt += ("\n历史回答未经验证；若当前问题或现场记录推翻前序判断，明确修正。"
                          "引文只能取自本轮提供的知识库证据。")
    messages = [{"role": "system", "content": system_prompt}]
    messages.extend({"role": "system", "content": redact.redact_text(text, mapping, stats)}
                    for text in history_texts)
    messages.append({"role": "user", "content": redact.redact_text(
        context + "\n证据:\n" + evidence, mapping, stats)})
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
        return _record(root, sid, turn_no, history_turns, question, {
            "answer": "", "cites": [], "refused": True, "reason": reason,
            "sent_chars": sent_chars, "redacted": stats["redacted"],
            "missing": _missing(question), "invalid_cites": 0})

    allowed = {passage["id"] for passage in passages}
    cites = _normalize_cites(parsed.get("cites"), allowed)
    answer = str(parsed.get("answer") or "").strip()
    if not cites or not answer:
        return _record(root, sid, turn_no, history_turns, question, {
            "answer": "", "cites": [], "refused": True,
            "reason": "答案没有引用证据，已拒答", "sources": _sources(root, hits),
            "passages": passages, "mode": mode,
            "sent_chars": sent_chars, "redacted": stats["redacted"],
            "missing": _missing(question), "invalid_cites": 0})

    # 引用必须指向「此刻仍在」的源笔记版本：已删除的条目不能继续当依据
    kept, invalid = _bind_cites(root, cites, passages)
    invalid += sum(cite["id"] not in allowed for cite in
                   _normalize_cites(parsed.get("cites"), {hit["id"] for hit in hits}))
    if not kept:
        return _record(root, sid, turn_no, history_turns, question, {
            "answer": "", "cites": [], "refused": True,
            "reason": ("引用的源笔记已删除" if all(not _binding(root, c["id"])["alive"] for c in cites)
                       else "引用的源笔记已更新，请重新提问"), "invalid_cites": invalid,
            "sources": _sources(root, hits), "passages": passages, "mode": mode,
            "sent_chars": sent_chars, "redacted": stats["redacted"],
            "missing": _missing(question)})

    return _record(root, sid, turn_no, history_turns, question, {
        "answer": answer, "cites": kept, "refused": False,
        "sources": _sources(root, hits), "passages": passages, "mode": mode,
        "sent_chars": sent_chars, "redacted": stats["redacted"],
        "missing": [], "invalid_cites": invalid})
