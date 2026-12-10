"""粘贴内容 → Markdown（契约 §4.7）。

三条路径：
  1) 有 html -> 复用 wechat.h2md.html_to_markdown()（通用 HTML 转换）
  2) 无 html 但已是 Markdown -> 只做格式体检，不改写内容
  3) 纯文本 -> 只加结构标记（标题/有序/无序/嵌套/段落），一个字都不改
"""

import re

from wechat import h2md

MAX_BYTES = 8 * 1024 * 1024
SENTENCE_END = "。，；！？"
HEADING_MAX = 30
TICK3 = chr(96) * 3

ORDERED_RE = re.compile(r"^\s*(\d{1,3})\s*[.、)）]\s*(.+)$")
ORDERED_CN_RE = re.compile(r"^\s*([一二三四五六七八九十]{1,3})\s*、\s*(.+)$")
BULLET_RE = re.compile(r"^\s*[-*•·○◯●◦‣▪▫◆■□※]\s*(.+)$")
HEADING_RE = re.compile(r"^\s*#{1,6}\s+")
FENCE_RE = re.compile(r"^\s*(?:" + TICK3 + r"|~~~)")
LIST_LINE_RE = re.compile(r"^\s*(?:[-*+]|\d+\.)\s")
MD_BULLET_RE = re.compile(r"^\s*-\s+")


def _indent_of(line):
    expanded = line.replace("\t", "  ")
    return len(expanded) - len(expanded.lstrip(" "))


def _strip_fences(text):
    """剔除代码围栏内的内容：围栏里的 # 是 shell 注释，不是标题。"""
    out, inside = [], False
    for line in (text or "").split("\n"):
        if FENCE_RE.match(line):
            inside = not inside
            continue
        if not inside:
            out.append(line)
    return out


def looks_like_markdown(text):
    """判断是否已经是 Markdown（决定「原样放行 + 体检」还是「结构推断」）。

    计分规则（先剔除围栏内容，围栏里的 # 是 shell 注释）：
      - 围栏外出现 # 标题     -> +2（决定性：纯文本大纲不会以井号空格开头）
      - 存在代码围栏          -> +2（决定性：重排会把代码揉坏，不冒这个险）
      - 表格行 >= 2           -> +1
      - 短横线项目符号        -> +1
    总分 >= 2 视为 Markdown。
    """
    raw_lines = (text or "").split("\n")
    lines = _strip_fences(text)
    score = 0
    if any(HEADING_RE.match(line) for line in lines):
        score += 2
    if any(FENCE_RE.match(line) for line in raw_lines):
        score += 2
    if sum(1 for line in lines if line.count("|") >= 2) >= 2:
        score += 1
    if any(MD_BULLET_RE.match(line) for line in lines):
        score += 1
    return score >= 2


def check_markdown(text):
    """已是 Markdown 时只体检，不改写。"""
    warnings = []
    lines = (text or "").split("\n")
    fences = sum(1 for line in lines if FENCE_RE.match(line))
    if fences % 2:
        warnings.append("代码围栏出现 %d 次（奇数），可能有未闭合的代码块" % fences)
    missing = 0
    for index, line in enumerate(lines):
        if HEADING_RE.match(line) and index > 0:
            previous = lines[index - 1]
            if previous.strip() and not HEADING_RE.match(previous):
                missing += 1
    if missing:
        warnings.append("%d 处标题前缺少空行，部分渲染器会把它当段落" % missing)
    if not warnings:
        warnings.append("已是 Markdown，格式体检通过，未改写内容")
    return warnings


PART_RE = re.compile(r"^(第[一二三四五六七八九十百]+[部分章节篇]|附[录件])")


def _is_heading_candidate(line, next_line):
    text = line.strip()
    if not text or len(text) > HEADING_MAX:
        return False
    if PART_RE.match(text):
        return next_line is not None
    if text.endswith(("：", ":")) and len(text) <= 20:
        return next_line is not None
    if any(char in SENTENCE_END for char in text):
        return False
    return next_line is not None


def infer_text(text):
    """纯文本结构推断：只加标记，不改文字。返回 (markdown, counts)。"""
    raw_lines = (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks = []
    current = []
    counts = {"ordered": 0, "unordered": 0, "nested": 0, "headings": 0, "paragraphs": 0}
    state = {"run": None, "num": 0}

    def flush():
        if current:
            blocks.append(list(current))
            del current[:]

    for index, raw in enumerate(raw_lines):
        line = raw.rstrip()
        if not line.strip():
            flush()
            state["run"] = None
            continue

        stripped = line.strip()
        indent = _indent_of(line)
        nested = indent >= 2 and state["run"] in ("ol", "ul")

        ordered = ORDERED_RE.match(line) or ORDERED_CN_RE.match(line)
        bullet = BULLET_RE.match(line)

        if ordered or bullet:
            if state["run"] is None:
                flush()
            if ordered:
                if state["run"] != "ol":
                    state["num"] = 0
                state["num"] += 1
                state["run"] = "ol"
                marker = "%d. " % state["num"]
                counts["ordered"] += 1
                body = ordered.group(2).strip()
            else:
                state["run"] = "ul"
                marker = "- "
                counts["unordered"] += 1
                body = bullet.group(1).strip()
            if nested:
                marker = "  " + ("- " if bullet else "1. ")
                counts["nested"] += 1
            current.append(marker + body)
            continue

        if nested and stripped:
            # 缩进且上一行是列表 -> 嵌套列表项（契约 §4.7 规则 3）
            current.append("  - " + stripped)
            counts["nested"] += 1
            continue

        next_line = None
        for follow in raw_lines[index + 1:]:
            if follow.strip():
                next_line = follow
                break
        if _is_heading_candidate(stripped, next_line):
            flush()
            blocks.append(["## " + stripped])
            counts["headings"] += 1
            state["run"] = None
            continue

        if state["run"] is not None:
            flush()
            state["run"] = None
        current.append(stripped)
        counts["paragraphs"] += 1

    flush()
    markdown = "\n\n".join("\n".join(block) for block in blocks).strip()
    return markdown, counts


def stats_of(markdown):
    lines = markdown.split("\n") if markdown else []
    return {
        "chars": sum(1 for char in markdown if not char.isspace()),
        "lines": len(lines),
        "headings": sum(1 for line in lines if HEADING_RE.match(line)),
        "lists": sum(1 for line in lines if LIST_LINE_RE.match(line)),
    }


def convert(text, html=""):
    """返回 (detected, markdown, warnings)。"""
    warnings = []
    html = html or ""
    text = text or ""
    if html.strip():
        markdown, images = h2md.html_to_markdown(html)
        for index, image in enumerate(images):
            markdown = markdown.replace("IMGREF%d" % index, image.get("src") or "")
        warnings.append("HTML 输入已转换为 Markdown（复用 wechat.h2md）")
        if images:
            warnings.append("%d 张图片保留原地址（粘贴转换不做图片本地化）" % len(images))
        detected = "mixed" if text.strip() else "html"
        return detected, markdown, warnings
    if looks_like_markdown(text):
        return "markdown", text.strip("\n"), check_markdown(text)
    markdown, counts = infer_text(text)
    if counts["headings"]:
        warnings.append("%d 行被提升为标题" % counts["headings"])
    if counts["ordered"]:
        warnings.append("%d 行被识别为有序列表" % counts["ordered"])
    if counts["unordered"]:
        warnings.append("%d 行被识别为无序列表" % counts["unordered"])
    if counts["nested"]:
        warnings.append("%d 行被识别为嵌套列表项" % counts["nested"])
    if counts["paragraphs"]:
        warnings.append("%d 行保留为段落" % counts["paragraphs"])
    if not warnings:
        warnings.append("没有需要推断的结构，内容原样返回")
    return "text", markdown, warnings


def handle(payload, raw_size=None):
    """POST /api/ingest/text 的纯函数实现，返回 (status, payload)。"""
    if not isinstance(payload, dict):
        return 400, {"error": "请求体必须是 JSON 对象", "detail": ""}
    text = payload.get("text")
    html = payload.get("html")
    text = text if isinstance(text, str) else ""
    html = html if isinstance(html, str) else ""
    size = raw_size if raw_size is not None else len((text + html).encode("utf-8"))
    if size > MAX_BYTES:
        return 413, {"error": "内容过大", "detail": "上限 8MB"}
    if not text.strip() and not html.strip():
        return 400, {"error": "缺少内容", "detail": "text 与 html 不能同时为空"}
    detected, markdown, warnings = convert(text, html)
    return 200, {"markdown": markdown, "detected": detected,
                 "stats": stats_of(markdown), "warnings": warnings}
