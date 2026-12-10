"""本地文件导入：md / txt / html / pdf / docx → Markdown。

纯转换层，不碰 HTTP：server.api.import_file 负责状态码与落库。
解析失败抛 ConvertError，由上层映射成 422。
"""

import io
import os
import re
import shutil
import subprocess
import zipfile
import xml.etree.ElementTree as ET

KIND_BY_EXT = {
    ".md": "md",
    ".txt": "txt",
    ".html": "html",
    ".htm": "html",
    ".pdf": "pdf",
    ".docx": "docx",
}
SUPPORTED_EXTS = (".md", ".txt", ".html", ".htm", ".pdf", ".docx")

PDF_TIMEOUT = 300
PDF_MIN_CHARS_PER_PAGE = 20
PDF_WARNING = "PDF 抽文本为纯文本近似，分栏/表格可能错序"
SCANNED_PDF_MESSAGE = "这是扫描版 PDF，没有文字层，请先转成文字版再导入"

FRONT_MATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*(\n|$)", re.S)
TITLE_LINE_RE = re.compile(r"^\s*title\s*:\s*(.+?)\s*$")
H1_RE = re.compile(r"^#\s+(.+?)\s*$", re.M)
PAGE_NUMBER_RE = re.compile(r"^\s*\d{1,6}\s*$")
W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
HEADING_STYLE_RE = re.compile(r"^(?:heading|标题)\s*([1-6])$", re.I)


class ConvertError(Exception):
    """可读的转换失败；status 由 API 层统一映射成 422。"""

    def __init__(self, message, detail=""):
        super().__init__(message)
        self.message = message
        self.detail = detail


def kind_of(filename):
    return KIND_BY_EXT.get(os.path.splitext(_basename(filename))[1].lower(), "")


def convert(raw, filename):
    """按扩展名分派；返回 {title, markdown, chars, kind, warnings}。"""
    kind = kind_of(filename)
    if kind == "md":
        return convert_md(raw, filename)
    if kind == "txt":
        return convert_txt(raw, filename)
    if kind == "html":
        return convert_html(raw, filename)
    if kind == "pdf":
        return convert_pdf(raw, filename)
    if kind == "docx":
        return convert_docx(raw, filename)
    raise ConvertError("不支持的文件类型", "支持的扩展名：%s" % "、".join(SUPPORTED_EXTS))


# ------------------------------------------------------------------ 通用

def _basename(filename):
    return os.path.basename((filename or "").replace("\\", "/")).strip()


def _stem(filename):
    return os.path.splitext(_basename(filename))[0].strip() or "未命名文件"


def decode_text(raw):
    """UTF-8 → utf-8-sig → gbk，全失败按 utf-8 宽松解码。"""
    for encoding in ("utf-8", "utf-8-sig", "gbk"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return (raw or b"").decode("utf-8", "replace")


def count_chars(text):
    return len(re.sub(r"\s", "", text or ""))


def _result(title, markdown, kind, warnings):
    return {"title": title, "markdown": markdown, "chars": count_chars(markdown),
            "kind": kind, "warnings": list(warnings)}


def _front_matter_title(text):
    match = FRONT_MATTER_RE.match(text or "")
    if not match:
        return ""
    for line in match.group(1).split("\n"):
        title = TITLE_LINE_RE.match(line)
        if title:
            return title.group(1).strip().strip("\"'").strip()
    return ""


def first_h1(markdown):
    match = H1_RE.search(markdown or "")
    return match.group(1).strip() if match else ""


def _title_of(text, markdown, filename):
    return _front_matter_title(text) or first_h1(markdown) or _stem(filename)


# ------------------------------------------------------------------ md / txt

def convert_md(raw, filename):
    text = decode_text(raw)
    match = FRONT_MATTER_RE.match(text)
    if not match:
        return _result(_title_of(text, text, filename), text, "md", [])
    body = re.sub(r"\A(?:\s*\n)+", "", text[match.end():])
    return _result(_title_of(text, body, filename), body, "md",
                   ["已剥离原文件的 front-matter（仅保留 title）"])


def convert_txt(raw, filename):
    from ingest import text2md

    text = decode_text(raw)
    _detected, markdown, warnings = text2md.convert(text)
    return _result(_title_of(text, markdown, filename), markdown, "txt", list(warnings))


# ------------------------------------------------------------------ html

def convert_html(raw, filename):
    from ingest import webpage

    source = _basename(filename) or "本地网页"
    try:
        data = webpage.parse_html(decode_text(raw), source=source)
    except Exception as exc:  # noqa: BLE001
        raise ConvertError("解析失败", "%s: %s" % (type(exc).__name__, exc))
    warnings = []
    if data.get("images"):
        warnings.append("%d 张图片保留原地址（未下载）" % data["images"])
    return _result(data["title"], data["markdown"], "html", warnings)


# ------------------------------------------------------------------ docx

def convert_docx(raw, filename):
    try:
        archive = zipfile.ZipFile(io.BytesIO(raw))
    except (zipfile.BadZipFile, OSError) as exc:
        raise ConvertError("docx 解析失败", "不是合法的 docx（zip）文件：%s" % exc)
    try:
        with archive:
            try:
                xml = archive.read("word/document.xml")
            except KeyError:
                raise ConvertError("docx 解析失败", "缺少 word/document.xml")
    except ConvertError:
        raise
    except (zipfile.BadZipFile, OSError, RuntimeError) as exc:
        raise ConvertError("docx 解析失败", "%s: %s" % (type(exc).__name__, exc))
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as exc:
        raise ConvertError("docx 解析失败", "word/document.xml 不是合法 XML：%s" % exc)

    body = root.find(W_NS + "body")
    if body is None:
        raise ConvertError("docx 解析失败", "word/document.xml 缺少 w:body")

    blocks, title, in_list = [], "", False
    for child in body:
        if child.tag == W_NS + "p":
            text = _paragraph_text(child).strip()
            if not text:
                continue
            level = _heading_level(child)
            if level:
                blocks.append("#" * level + " " + text)
                in_list = False
                if level == 1 and not title:
                    title = text.split("\n")[0].strip()
            elif _is_numbered(child):
                if in_list and blocks:
                    blocks[-1] += "\n- " + text
                else:
                    blocks.append("- " + text)
                in_list = True
            else:
                blocks.append(text)
                in_list = False
        elif child.tag == W_NS + "tbl":
            table = _table_markdown(child)
            if table:
                blocks.append(table)
                in_list = False
    return _result(title or _stem(filename), "\n\n".join(blocks), "docx", [])


def _paragraph_text(node):
    parts = []
    for element in node.iter():
        if element.tag == W_NS + "t":
            parts.append(element.text or "")
        elif element.tag == W_NS + "br":
            parts.append("\n")
        elif element.tag == W_NS + "tab":
            parts.append("\t")
    return "".join(parts)


def _heading_level(node):
    props = node.find(W_NS + "pPr")
    if props is None:
        return 0
    style = props.find(W_NS + "pStyle")
    if style is None:
        return 0
    match = HEADING_STYLE_RE.match((style.get(W_NS + "val") or "").strip())
    return min(int(match.group(1)), 6) if match else 0


def _is_numbered(node):
    props = node.find(W_NS + "pPr")
    return props is not None and props.find(W_NS + "numPr") is not None


def _table_markdown(node):
    rows = []
    for row in node.findall(W_NS + "tr"):
        cells = []
        for cell in row.findall(W_NS + "tc"):
            text = " ".join(_paragraph_text(p).strip() for p in cell.findall(W_NS + "p"))
            cells.append(text.replace("|", "\\|").strip())
        if cells:
            rows.append(cells)
    if not rows:
        return ""
    width = max(len(row) for row in rows)
    rows = [row + [""] * (width - len(row)) for row in rows]
    lines = ["| " + " | ".join(rows[0]) + " |",
             "| " + " | ".join(["---"] * width) + " |"]
    lines.extend("| " + " | ".join(row) + " |" for row in rows[1:])
    return "\n".join(lines)


# ------------------------------------------------------------------ pdf

def convert_pdf(raw, filename):
    markdown, warnings, pages = _pdf_layout(raw)
    if markdown is None:
        text, pages = _pdf_text(raw)
        text = postprocess(text)
        warnings = [PDF_WARNING]
        title = _pdf_title(text, filename)
    else:
        text = _strip_duplicate_title(markdown, filename)
        title = first_h1(text) or _stem(filename)
    pages = max(1, pages)
    chars = count_chars(text)
    if chars / float(pages) < PDF_MIN_CHARS_PER_PAGE:
        raise ConvertError(SCANNED_PDF_MESSAGE,
                           "共 %d 页，只提取到 %d 个字符" % (pages, chars))
    return _result(title, text, "pdf", warnings)


def _pdf_layout(raw):
    """坐标感知重建；任何失败都返回 (None, [], 0)，交给 pdftotext 兜底。"""
    from ingest import pdflayout

    try:
        return pdflayout.extract(raw, PDF_TIMEOUT)
    except Exception:  # noqa: BLE001 —— 重建失败不得让导入失败
        return None, [], 0


def _strip_duplicate_title(markdown, filename):
    """首行 H1 与文件名推得的标题一致时，不再重复这一行。"""
    heading = first_h1(markdown)
    if heading and heading == _stem(filename):
        return re.sub(r"\A#\s+[^\n]*\n+", "", markdown, count=1).lstrip()
    return markdown


def postprocess(text):
    """分页符 → 空行；压掉 3+ 空行；删除孤立页码行。"""
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n").replace("\f", "\n\n")
    lines = [line.rstrip() for line in text.split("\n") if not PAGE_NUMBER_RE.match(line)]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _pdf_title(text, filename):
    for line in (text or "").split("\n"):
        candidate = line.strip()
        if 2 <= len(candidate) <= 80:
            return candidate
        if candidate:
            break
    return _stem(filename)


def _pdf_text(raw):
    binary = shutil.which("pdftotext")
    if binary:
        try:
            proc = subprocess.run(
                [binary, "-enc", "UTF-8", "-layout", "-", "-"],
                input=raw, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                timeout=PDF_TIMEOUT)
        except (subprocess.TimeoutExpired, OSError):
            proc = None
        if proc is not None:
            stderr = (proc.stderr or b"").decode("utf-8", "replace")
            if proc.returncode != 0 or "May not be a PDF" in stderr or "Syntax Error" in stderr:
                raise ConvertError("PDF 解析失败",
                                   stderr.strip()[:300] or "pdftotext 返回码 %d" % proc.returncode)
            text = (proc.stdout or b"").decode("utf-8", "replace")
            return text, max(1, text.count("\f"))
    from ingest import pdftext

    return pdftext.extract(raw), _pdf_page_count(raw)


def _pdf_page_count(raw):
    return max(1, len(re.findall(rb"/Type\s*/Page(?![a-zA-Z])", raw or b"")))
