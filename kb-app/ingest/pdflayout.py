"""坐标感知的 PDF 版面重建：pdftohtml XML → Markdown。

只做 XML → Markdown 的纯函数转换（parse_pdf2xml 可单测），
跑 pdftohtml 的 extract 负责进程调用与兜底信号。
"""

import os
import re
import shutil
import subprocess
import unicodedata
import xml.etree.ElementTree as ET

PDF_LAYOUT_WARNING = "PDF 版面按坐标重建，复杂分栏与图注可能仍不准确"

RUNNING_ZONE = 0.10
PARA_GAP_RATIO = 1.45
COLUMN_GAP_RATIO = 0.6
SPAN_JOIN_RATIO = 0.35
MONO_TOKENS = ("mono", "console", "courier", "code", "menlo", "monaco",
               "consolas", "lucidaconsole", "sourcecodepro", "firacode",
               "jetbrains", "cascadia")
CODE_LEFT_TOLERANCE = 2.0
CODE_MIN_LINES = 3
CODE_BLOCK_TOLERANCE = 2
FENCE_MIN_LEN = 3
CODE_WRAP_RATIO = 0.8
CODE_RUN_GAP_RATIO = 2.2
TABLE_LEFT_TOLERANCE = 12.0
TABLE_MAX_CELL = 40
TABLE_ROW_GAP_RATIO = 3.2
DUP_OVERLAP_RATIO = 0.6

TIMESTAMP_RE = re.compile(
    r"^(?:\d{1,2}:\d{2}(?::\d{2})?(?:[.,]\d+)?"
    r"|\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}"
    r"|\[\d{4}-\d{2}-\d{2})")
PROMPT_RE = re.compile(r"^(?:[$#>] |>>> |> )")
LIST_RE = re.compile(r"^(?:\d{1,2}[.)、]\s*|[-*•]\s+|[（(]\d{1,2}[)）])")
PAGE_NUMBER_RE = re.compile(r"^\d{1,4}$")
# 标题自带编号（1 / 1.2 / 2.2.1）：编号深度就是层级。
HEADING_NUM_RE = re.compile(r"^\s*(\d{1,2}(?:\.\d{1,2}){0,3})(?:\.?\s|$)")
# 行首提示符说明这是新的一条命令，不是上一条的折行续行。
PROMPT_RE = re.compile(r"^(?:\[[^\]]{0,80}\]|\S+@\S+:[^\s]*)[#$]|^mysql>")


class PdfLayoutError(Exception):
    """pdftohtml 不可用或 XML 无法重建；上层回退 pdftotext。"""


class _Frag:
    __slots__ = ("top", "left", "width", "height", "size", "text", "mono")

    def __init__(self, top, left, width, height, size, text, mono=False):
        self.top = top
        self.left = left
        self.width = width
        self.height = height
        self.size = size
        self.text = text
        self.mono = mono


class _Seg:
    __slots__ = ("left", "width", "text", "size", "mono", "gap")

    def __init__(self, left, width, text, size, mono=False, gap=0.0):
        self.left = left
        self.width = width
        self.text = text
        self.size = size
        self.mono = mono
        self.gap = gap


class _Line:
    __slots__ = ("top", "left", "right", "height", "size", "segs", "text", "mono")

    def __init__(self, top, left, height, size, segs):
        self.top = top
        self.left = left
        self.right = segs[-1].left + segs[-1].width if segs else left
        self.height = height
        self.size = size
        self.segs = segs
        self.text = _join_segments(segs)
        filled = [seg for seg in segs if seg.text.strip()]
        # 混排行的中文注释走宋体回退族名，所以按等宽字符的宽度占比判定，而不是要求整行等宽。
        mass = sum(seg.width for seg in filled)
        mono = sum(seg.width for seg in filled if seg.mono)
        self.mono = bool(filled) and mono >= 0.6 * mass


def _is_mono_family(family):
    """等宽族名是代码块的首选判据，字号只在族名缺失时兜底。"""
    name = re.sub(r"[^a-z0-9]", "", (family or "").lower())
    return any(token in name for token in MONO_TOKENS)


def _num(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


# 康熙部首（2F00-2FD5）由 NFKC 还原；补充区部首没有兼容分解，逐个列出见过的。
RADICAL_FIXES = {"\u2ed3": "\u957f"}


def _fix_radicals(text):
    """字体缺失 ToUnicode 时汉字会落成部首，还原回统一表意文字。"""
    if not any(0x2E80 <= ord(char) <= 0x2FDF for char in text):
        return text
    return "".join(RADICAL_FIXES.get(char)
                   or (unicodedata.normalize("NFKC", char)
                       if 0x2F00 <= ord(char) <= 0x2FDF else char)
                   for char in text)


def _element_text(node):
    """保留片段首尾空白：片段边界上的空格是排版证据（词间空格只在 XML 里出现一次）。"""
    raw = "".join(node.itertext())
    raw = raw.replace("\u00a0", " ").replace("\u200b", "").replace("\t", "    ")
    return _fix_radicals(raw)


def _is_ascii(char):
    return ord(char) < 128


def _join2(left, right):
    left = left.rstrip()
    right = right.lstrip()
    if not left:
        return right
    if not right:
        return left
    if _is_ascii(left[-1]) and _is_ascii(right[0]):
        return left + " " + right
    return left + right


def _join_segments(segs):
    text = segs[0].text.lstrip() if segs else ""
    for seg in segs[1:]:
        text = _join2(text, seg.text)
    return text


def _normalize(text):
    return re.sub(r"[ \t]+", " ", text).strip()


def _overlap_ratio(left, right):
    span = min(left.left + left.width, right.left + right.width) - max(left.left, right.left)
    if span <= 0:
        return 0.0
    return span / min(left.width, right.width) if min(left.width, right.width) else 0.0


def _parse_pages(root):
    """fontspec 是文档级 id 表：pdftohtml 只在首次出现的那页声明，后续页直接引用。"""
    nodes = root.findall("page")
    registry = {}
    for node in nodes:
        for spec in node.findall("fontspec"):
            registry[spec.get("id")] = (_num(spec.get("size"), 12.0),
                                        spec.get("family") or "")
    pages = []
    for number, node in enumerate(nodes, 1):
        frags = []
        for element in node.findall("text"):
            text = _element_text(element)
            if not text.strip():
                continue
            size, family = registry.get(element.get("font"), (12.0, ""))
            frags.append(_Frag(
                _num(element.get("top")), _num(element.get("left")),
                _num(element.get("width")), _num(element.get("height")),
                size, text, _is_mono_family(family)))
        pages.append({"number": number,
                      "height": _num(node.get("height"), 0.0),
                      "frags": frags})
    return pages


def _in_running_zone(frag, height):
    if height <= 0:
        return False
    return (frag.top < height * RUNNING_ZONE or
            frag.top > height * (1.0 - RUNNING_ZONE))


def _occupies_row(page, frag):
    """该 frag 是否独占它所在的视觉行（与 _build_lines 相同的 top 容差）。"""
    return not any(other is not frag and abs(other.top - frag.top) <= 2
                   for other in page["frags"])


def _drop_running_heads(pages):
    """同一文本在 >=3 页的上/下 10% 区出现、且正文区从未出现 → 页眉页脚。

    只在页眉页脚区里丢：同一段短文本（如 "22"、"#"）在正文里也有时，它不是页眉。
    """
    zones = {}
    body = set()
    for page in pages:
        height = page["height"]
        for frag in page["frags"]:
            text = _normalize(frag.text)
            if _in_running_zone(frag, height):
                zones.setdefault(text, set()).add(page["number"])
            else:
                body.add(text)
    drop = {text for text, numbers in zones.items()
            if len(numbers) >= 3 and text not in body}
    for page in pages:
        height = page["height"]
        kept = []
        for frag in page["frags"]:
            text = _normalize(frag.text)
            if not _in_running_zone(frag, height):
                kept.append(frag)
                continue
            footer = frag.top > height * (1.0 - RUNNING_ZONE)
            # 页码在页边自成一行；同一行还有别的 frag，说明这个数字是正文行的一部分
            # （如 ls 的列宽、版本号、时间戳开头的 "16"），整行要原样保留。
            if _occupies_row(page, frag) and \
                    (text in drop or (footer and PAGE_NUMBER_RE.match(text))):
                continue
            kept.append(frag)
        page["frags"] = kept


def _dedup_row(row):
    """同一行里文本相同、x 区间重叠的片段是同一段文字的重绘（描边/阴影层）。"""
    kept = []
    for frag in row:
        text = _normalize(frag.text)
        if any(text == _normalize(other.text)
               and _overlap_ratio(frag, other) >= DUP_OVERLAP_RATIO for other in kept):
            continue
        kept.append(frag)
    return kept


def _build_lines(frags):
    rows = []
    for frag in sorted(frags, key=lambda item: (item.top, item.left)):
        if rows and abs(frag.top - rows[-1][0].top) <= 2:
            rows[-1].append(frag)
        else:
            rows.append([frag])
    lines = []
    for row in rows:
        row.sort(key=lambda item: item.left)
        segs = []
        for frag in _dedup_row(row):
            if segs:
                prev = segs[-1]
                gap = frag.left - (prev.left + prev.width)
                unit = max(frag.size, prev.size)
                if gap <= COLUMN_GAP_RATIO * unit:
                    if gap <= SPAN_JOIN_RATIO * unit:
                        prev.text += frag.text
                    else:
                        prev.text = _join2(prev.text, frag.text)
                    prev.width = max(prev.left + prev.width,
                                     frag.left + frag.width) - prev.left
                    prev.size = max(prev.size, frag.size)
                    continue
            segs.append(_Seg(frag.left, frag.width, frag.text, frag.size, frag.mono,
                             frag.left - (segs[-1].left + segs[-1].width) if segs else 0.0))
        size = max(seg.size for seg in segs)
        lines.append(_Line(row[0].top, segs[0].left,
                           max(frag.height for frag in row), size, segs))
    return lines


def _body_size(pages):
    """正文基准字号：主栏（出现最多的左边界）里按字符数取众数，再同字号加权。"""
    frags = [frag for page in pages for frag in page["frags"]]
    margins = {}
    for frag in frags:
        key = round(frag.left * 2) / 2.0
        margins[key] = margins.get(key, 0) + 1
    if not margins:
        return 12.0
    margin = max(margins, key=margins.get)
    column = [frag for frag in frags if abs(frag.left - margin) <= 2.5] or frags
    mass = {}
    for frag in column:
        key = round(frag.size * 2) / 2.0
        mass[key] = mass.get(key, 0.0) + len(_normalize(frag.text))
    mode = max(mass, key=mass.get)
    weighted = count = 0.0
    for frag in column:
        if 0.85 * mode <= frag.size <= 1.15 * mode:
            length = len(_normalize(frag.text))
            weighted += frag.size * length
            count += length
    return weighted / count if count else mode


def _number_level(text):
    match = HEADING_NUM_RE.match(text or "")
    if not match:
        return 0
    return min(len(match.group(1).split(".")), 4)


def _size_ranks(pages, body_size):
    """把本文档出现过的标题字号从大到小排成 1..4 级。"""
    sizes = set()
    for page in pages:
        for line in _build_lines(page["frags"]):
            if _is_heading(line, body_size):
                sizes.add(round(line.size, 1))
    return {size: rank for rank, size in enumerate(sorted(sizes, reverse=True)[:4], 1)}


def _heading_level(size, body_size, text="", ranks=None):
    numbered = _number_level(text)
    if numbered:
        return numbered
    if ranks:
        rank = ranks.get(round(size, 1))
        if rank:
            return rank
    ratio = size / body_size if body_size else 1.0
    if ratio >= 1.6:
        return 1
    if ratio >= 1.2:
        return 2
    return 3



def _is_heading(line, body_size):
    return (not line.mono and len(line.segs) == 1
            and line.size > body_size * 1.15 and len(line.text) <= 120)


def _is_code_line(line, body_size):
    if len(line.text) > 200:
        return False
    if line.mono:
        return bool(line.text.strip())
    return len(line.segs) == 1 and line.size < body_size * 0.85


def _line_spacing(lines):
    gaps = []
    for prev, cur in zip(lines, lines[1:]):
        if (len(prev.segs) == 1 and len(cur.segs) == 1
                and abs(prev.size - cur.size) <= 1):
            gap = cur.top - prev.top
            if gap > 0:
                gaps.append(gap)
    if not gaps:
        return 0.0
    gaps.sort()
    return gaps[len(gaps) // 2]


def _column_line(line):
    """列级间隙（>= 0.6 字号）而不是同一句里的普通词距，才算多列。"""
    return any(seg.gap >= COLUMN_GAP_RATIO * seg.size for seg in line.segs[1:])


def _column_text(line):
    text = ""
    for pos, seg in enumerate(line.segs):
        if pos and seg.gap >= COLUMN_GAP_RATIO * seg.size:
            text = text.rstrip() + "  " + _normalize(seg.text)
        else:
            text = _join2(text, seg.text)
    return text.strip()


def _cells_for(line, columns, tolerance):
    """把一行的片段贴到表头列上；缺列留空，贴不上（新列）就放弃这张表。"""
    cells = [""] * len(columns)
    used = set()
    for seg in line.segs:
        best = None
        for pos, left in enumerate(columns):
            if pos in used:
                continue
            distance = abs(seg.left - left)
            if best is None or distance < best[1]:
                best = (pos, distance)
        if best is None or best[1] > tolerance:
            return None
        used.add(best[0])
        cells[best[0]] = _normalize(seg.text)
    return cells


def _table_rows(lines, index, body_size):
    line = lines[index]
    if line.mono or len(line.segs) < 2:
        return None
    if any(len(_normalize(seg.text)) > TABLE_MAX_CELL for seg in line.segs):
        return None
    lefts = [seg.left for seg in line.segs]
    gaps = [lefts[pos + 1] - lefts[pos] for pos in range(len(lefts) - 1)]
    if not gaps or min(gaps) < COLUMN_GAP_RATIO * line.size:
        return None
    tolerance = max(TABLE_LEFT_TOLERANCE, 0.5 * max(gaps))
    rows = [_cells_for(line, lefts, tolerance)]
    cursor = index + 1
    while cursor < len(lines):
        cur = lines[cursor]
        if cur.mono or len(cur.segs) < 2:
            break
        if cur.top - lines[cursor - 1].top > TABLE_ROW_GAP_RATIO * body_size:
            break
        if any(len(_normalize(seg.text)) > TABLE_MAX_CELL for seg in cur.segs):
            break
        cells = _cells_for(cur, lefts, tolerance)
        if cells is None or sum(1 for cell in cells if cell) < 2:
            break
        rows.append(cells)
        cursor += 1
    if len(rows) < 2:
        return None
    return rows, cursor


def _table_markdown(rows):
    width = max(len(row) for row in rows)
    rows = [row + [""] * (width - len(row)) for row in rows]
    cells = [[cell.replace("|", "\\|") for cell in row] for row in rows]
    lines = ["| " + " | ".join(cells[0]) + " |",
             "| " + " | ".join(["---"] * width) + " |"]
    lines.extend("| " + " | ".join(row) + " |" for row in cells[1:])
    return "\n".join(lines)


def _code_run_end(lines, index, body_size, spacing):
    """同一页内连续的等宽行聚成一块；容忍 <=2 个非等宽行（代码里的中文注释）。"""
    limit = max(spacing * CODE_RUN_GAP_RATIO, body_size * 1.8)
    left = lines[index].left
    last = index
    missed = 0
    cursor = index + 1
    while cursor < len(lines):
        cur = lines[cursor]
        gap = cur.top - lines[cursor - 1].top
        if gap <= 0 or gap > limit:
            break
        if _is_code_line(cur, body_size):
            if cur.left < left - CODE_LEFT_TOLERANCE:
                break
            last = cursor
            missed = 0
        elif _is_heading(cur, body_size):
            break
        else:
            missed += 1
            if missed > CODE_BLOCK_TOLERANCE:
                break
        cursor += 1
    return last + 1


def _hash_space(text):
    """围栏里 "#中文注释" 补一个空格：# 紧贴汉字时不是 shell 注释而是漏掉的词距。"""
    if len(text) > 1 and text[0] == "#" and ord(text[1]) > 0x2E80:
        return "# " + text[1:]
    return text


def _code_block(lines):
    """同一段代码里 PDF 换行造成的折行要接回一行。

    折行证据：上一行顶到本块的右边界（片段尾因此留下空白），下一行回到左边界。
    """
    left = lines[0].left
    edge = max(line.right for line in lines)
    texts = []
    prev = None
    for line in lines:
        if (prev is not None and line.left <= left + CODE_LEFT_TOLERANCE
                and prev.right >= edge * CODE_WRAP_RATIO and texts[-1].endswith(" ")
                and not PROMPT_RE.match(line.text.strip())):
            texts[-1] = _join2(texts[-1], line.text)
        else:
            texts.append(line.text)
        prev = line
    body = "\n".join(_hash_space(text.rstrip()) for text in texts)
    fence = chr(96) * FENCE_MIN_LEN
    while fence in body:
        fence += chr(96)
    return fence + "text\n" + body + "\n" + fence


FENCE_BLOCK_RE = re.compile(r"^(`{3,})text\n(.*)\n\1$", re.S)


def _fence_body(block):
    """围栏块 → (围栏, 正文)；不是 _code_block 产出的块返回 None。"""
    match = FENCE_BLOCK_RE.match(block)
    if match is None:
        return None
    return match.group(1), match.group(2)


def _merge_fence_blocks(left, right):
    """跨页相邻的两个代码块：去掉中间那一对围栏，正文直接相接。

    围栏长度按合并后的正文重取，规则与 _code_block 一致。
    """
    body = _fence_body(left)[1] + "\n" + _fence_body(right)[1]
    fence = chr(96) * FENCE_MIN_LEN
    while fence in body:
        fence += chr(96)
    return fence + "text\n" + body + "\n" + fence


def _escape_leading_hash(text):
    """行首的 # 若来自正文而不是标题，markdown 会当成标题；转义保住字面字符。"""
    return "\\" + text if text.startswith("#") else text


def _page_blocks(lines, body_size, spacing, ranks=None):
    blocks = []
    limit = max(spacing * PARA_GAP_RATIO, body_size * 1.2)
    edge = max(line.right for line in lines) if lines else 0
    index = 0
    total = len(lines)
    while index < total:
        line = lines[index]
        table = _table_rows(lines, index, body_size)
        if table:
            rows, cursor = table
            blocks.append(_table_markdown(rows))
            index = cursor
            continue
        if _is_heading(line, body_size):
            level = _heading_level(line.size, body_size, line.text, ranks)
            text = _normalize(line.text)
            cursor = index + 1
            while cursor < total:
                prev, cur = lines[cursor - 1], lines[cursor]
                if (len(cur.segs) != 1 or abs(cur.size - prev.size) > 1
                        or cur.left > line.left + CODE_LEFT_TOLERANCE
                        or prev.right < edge * CODE_WRAP_RATIO
                        or not _is_heading(cur, body_size)):
                    break
                text = _join2(text, _normalize(cur.text))
                cursor += 1
            blocks.append("#" * level + " " + text)
            index = cursor
            continue
        if _is_code_line(line, body_size):
            cursor = _code_run_end(lines, index, body_size, spacing)
            if cursor - index >= (1 if line.mono else CODE_MIN_LINES):
                blocks.append(_code_block(lines[index:cursor]))
                index = cursor
                continue
        if _column_line(line):
            blocks.append(_escape_leading_hash(_column_text(line)))
            index += 1
            continue
        parts = [_normalize(line.text)]
        cursor = index + 1
        while cursor < total:
            prev, cur = lines[cursor - 1], lines[cursor]
            if len(cur.segs) != 1 or _is_heading(cur, body_size) or _is_code_line(cur, body_size):
                break
            if _table_rows(lines, cursor, body_size):
                break
            if _column_line(cur):
                break
            if abs(cur.size - prev.size) > 1:
                break
            if cur.top - prev.top > limit:
                break
            if LIST_RE.match(cur.text):
                break
            parts.append(_normalize(cur.text))
            cursor += 1
        text = ""
        for part in parts:
            text = _join2(text, part)
        blocks.append(_escape_leading_hash(text.lstrip()))
        index = cursor
    return blocks


def _finalize(blocks):
    text = "\n\n".join(block.strip("\n") for block in blocks if block.strip())
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def parse_pdf2xml(xml_text):
    """pdftohtml -xml 输出 → (markdown, warnings)；无法重建时抛 PdfLayoutError。"""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise PdfLayoutError("pdftohtml XML 解析失败：%s" % exc)
    if root.find("page") is None:
        raise PdfLayoutError("pdftohtml 输出没有 page 节点")
    pages = _parse_pages(root)
    _drop_running_heads(pages)
    if not any(page["frags"] for page in pages):
        raise PdfLayoutError("PDF 没有可重建的文字层")
    body_size = _body_size(pages)
    ranks = _size_ranks(pages, body_size)
    blocks = []
    for page in pages:
        frags = page["frags"]
        if not frags:
            continue
        lines = _build_lines(frags)
        page_blocks = _page_blocks(lines, body_size, _line_spacing(lines), ranks)
        # 分页处被拆开的代码块：上一页末块与当前页首块都是围栏时并成一个。
        if blocks and page_blocks and \
                _fence_body(blocks[-1]) and _fence_body(page_blocks[0]):
            blocks[-1] = _merge_fence_blocks(blocks[-1], page_blocks[0])
            page_blocks = page_blocks[1:]
        blocks.extend(page_blocks)
    markdown = _finalize(blocks)
    if not markdown:
        raise PdfLayoutError("PDF 版面重建为空")
    return markdown, [PDF_LAYOUT_WARNING]


def _run_pdftohtml(raw, timeout):
    binary = shutil.which("pdftohtml")
    if not binary:
        raise PdfLayoutError("未找到 pdftohtml")
    if not hasattr(os, "memfd_create"):
        raise PdfLayoutError("当前平台不支持内存文件输入")
    # poppler 要求输入可 seek，管道 stdin 会失败；memfd 不落盘。
    fd = os.memfd_create("kb-pdf")
    try:
        view = memoryview(raw)
        while view:
            view = view[os.write(fd, view):]
        os.lseek(fd, 0, os.SEEK_SET)
        proc = subprocess.run(
            [binary, "-xml", "-stdout", "-i", "-q", "/proc/self/fd/%d" % fd],
            pass_fds=(fd,), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            timeout=timeout)
    except (subprocess.TimeoutExpired, OSError) as exc:
        raise PdfLayoutError("pdftohtml 调用失败：%s" % exc)
    finally:
        os.close(fd)
    if proc.returncode != 0:
        detail = (proc.stderr or b"").decode("utf-8", "replace").strip()
        raise PdfLayoutError(detail[:200] or "pdftohtml 返回码 %d" % proc.returncode)
    return (proc.stdout or b"").decode("utf-8", "replace")


def extract(raw, timeout=120):
    """跑 pdftohtml 并解析，返回 (markdown, warnings, pages)。"""
    xml_text = _run_pdftohtml(raw, timeout)
    markdown, warnings = parse_pdf2xml(xml_text)
    pages = max(1, xml_text.count("<page "))
    return markdown, warnings, pages
