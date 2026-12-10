"""导出（契约 §4.12）：Markdown → 独立可打印 HTML；整库 zip 归档。

不引第三方：Markdown 用行级渲染器（先整体转义再套标签，杜绝 XSS）。
"""

import html
import io
import os
import re
import time
import urllib.parse
import zipfile

from server import store

TICK = chr(96)
FENCE_RE = re.compile(r"^\s*(?:" + TICK * 3 + r"|~~~)")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
ULIST_RE = re.compile(r"^(\s*)[-*+]\s+(.*)$")
OLIST_RE = re.compile(r"^(\s*)(\d+)\.\s+(.*)$")
QUOTE_RE = re.compile(r"^>\s?(.*)$")
IMAGE_RE = re.compile(r"^!\[([^\]]*)\]\(([^)]+)\)$")
TABLE_RE = re.compile(r"^\|.*\|$")
HR_RE = re.compile(r"^\s*(?:---+|\*\*\*+)\s*$")
INLINE_CODE_RE = re.compile(TICK + "([^" + TICK + "]+)" + TICK)
SAFE_SCHEMES = ("http://", "https://", "mailto:", "/", "./", "../", "99-attachments/")

CSS = """
:root { color-scheme: light; }
* { box-sizing: border-box; }
body { margin: 0 auto; padding: 48px 24px 96px; max-width: 820px;
  font-family: -apple-system, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
  font-size: 16px; line-height: 1.85; color: #1f2328; background: #fff; }
h1, h2, h3, h4, h5, h6 { line-height: 1.35; margin: 1.6em 0 .6em; font-weight: 600; }
h1 { font-size: 1.9em; } h2 { font-size: 1.5em; padding-bottom: .3em; border-bottom: 1px solid #eaecef; }
h3 { font-size: 1.25em; } h4 { font-size: 1.1em; } h5, h6 { font-size: 1em; color: #57606a; }
p { margin: .8em 0; }
ul, ol { margin: .8em 0; padding-left: 1.9em; }
li { margin: .3em 0; }
li > ul, li > ol { margin: .3em 0; }
blockquote { margin: 1em 0; padding: .2em 1em; border-left: 4px solid #d0d7de; color: #57606a; background: #f6f8fa; }
pre { margin: 1em 0; padding: 14px 16px; overflow-x: auto; background: #f6f8fa; border-radius: 8px;
  font-size: 13.5px; line-height: 1.6; }
code { font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: .92em;
  background: #f2f4f7; padding: .15em .35em; border-radius: 4px; }
pre code { background: none; padding: 0; }
table { width: 100%; border-collapse: collapse; margin: 1.2em 0; font-size: .95em; }
th, td { border: 1px solid #d0d7de; padding: 8px 12px; text-align: left; vertical-align: top; }
th { background: #f6f8fa; font-weight: 600; }
img { max-width: 100%; height: auto; border-radius: 6px; }
hr { border: 0; border-top: 1px solid #d0d7de; margin: 2em 0; }
a { color: #0969da; text-decoration: none; }
a:hover { text-decoration: underline; }
.meta { color: #57606a; font-size: .92em; margin-bottom: 1.4em; }
.meta span { margin-right: 1em; }
@media print {
  body { max-width: none; padding: 0; font-size: 12pt; }
  h2, h3 { page-break-after: avoid; }
  pre, table, blockquote, img { page-break-inside: avoid; }
}
"""


def _safe_href(url):
    text = (url or "").strip()
    lowered = text.lower()
    for scheme in SAFE_SCHEMES:
        if lowered.startswith(scheme):
            return text
    return "#"  # javascript: 之类一律降级


def _inline(text):
    """先整体转义，再套内联标签（顺序敏感：任何原文 HTML 只会变成文本）。"""
    raw = html.escape(text or "", quote=False)
    placeholders = []

    def stash(match):
        placeholders.append("<code>%s</code>" % match.group(1))
        return "\x00%d\x00" % (len(placeholders) - 1)

    raw = INLINE_CODE_RE.sub(stash, raw)
    raw = re.sub(r"!\[([^\]]*)\]\(([^)\s]+)\)",
                 lambda m: '<img src="%s" alt="%s">'
                           % (html.escape(_safe_href(m.group(2))), m.group(1)), raw)
    raw = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)",
                 lambda m: '<a href="%s">%s</a>'
                           % (html.escape(_safe_href(m.group(2))), m.group(1)), raw)
    raw = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", raw)
    raw = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", raw)
    for index, piece in enumerate(placeholders):
        raw = raw.replace("\x00%d\x00" % index, piece)
    return raw


def _list_tag(kind):
    return "ol" if kind == "ol" else "ul"


def _render_list(items):
    """items: [(level, kind, text)] -> 嵌套 ul/ol 片段。"""
    out = []
    open_levels = []
    for level, kind, text in items:
        while open_levels and open_levels[-1][0] > level:
            out.append("</li></%s>" % _list_tag(open_levels[-1][1]))
            open_levels.pop()
        if open_levels and open_levels[-1][0] == level:
            out.append("</li>")
            open_levels[-1] = (level, kind)
        while len(open_levels) <= level:
            out.append("<%s>" % _list_tag(kind))
            open_levels.append((len(open_levels), kind))
        out.append("<li>%s" % _inline(text))
    while open_levels:
        out.append("</li></%s>" % _list_tag(open_levels[-1][1]))
        open_levels.pop()
    return "".join(out)


def _render_table(lines):
    rows = []
    for line in lines:
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if cells and all(re.fullmatch(r":?-{2,}:?", cell) for cell in cells if cell):
            continue
        rows.append(cells)
    if not rows:
        return ""
    head, body = rows[0], rows[1:]
    out = ["<table><thead><tr>"]
    out.extend("<th>%s</th>" % _inline(cell) for cell in head)
    out.append("</tr></thead><tbody>")
    for row in body:
        out.append("<tr>")
        out.extend("<td>%s</td>" % _inline(cell) for cell in row)
        out.append("</tr>")
    out.append("</tbody></table>")
    return "".join(out)


def render_markdown(markdown):
    """行级 Markdown → HTML；输出全部由本函数生成，正文一律先转义。"""
    lines = (markdown or "").replace("\r\n", "\n").split("\n")
    out = []
    index = 0
    while index < len(lines):
        line = lines[index]
        if not line.strip():
            index += 1
            continue

        if FENCE_RE.match(line):
            index += 1
            code = []
            while index < len(lines) and not FENCE_RE.match(lines[index]):
                code.append(lines[index])
                index += 1
            index += 1
            lang = line.strip().strip(TICK).strip()
            attr = ' class="language-%s"' % html.escape(lang) if lang else ""
            out.append("<pre><code%s>%s</code></pre>"
                       % (attr, html.escape("\n".join(code), quote=False)))
            continue

        heading = HEADING_RE.match(line)
        if heading:
            level = len(heading.group(1))
            out.append("<h%d>%s</h%d>" % (level, _inline(heading.group(2)), level))
            index += 1
            continue

        if TABLE_RE.match(line.strip()):
            block = []
            while index < len(lines) and TABLE_RE.match(lines[index].strip()):
                block.append(lines[index])
                index += 1
            out.append(_render_table(block))
            continue

        if HR_RE.match(line):
            out.append("<hr>")
            index += 1
            continue

        if QUOTE_RE.match(line):
            block = []
            while index < len(lines) and QUOTE_RE.match(lines[index]):
                block.append(QUOTE_RE.match(lines[index]).group(1))
                index += 1
            out.append("<blockquote>%s</blockquote>" % render_markdown("\n".join(block)))
            continue

        if ULIST_RE.match(line) or OLIST_RE.match(line):
            items = []
            while index < len(lines) and (ULIST_RE.match(lines[index])
                                          or OLIST_RE.match(lines[index])):
                ul = ULIST_RE.match(lines[index])
                ol = OLIST_RE.match(lines[index])
                if ul:
                    items.append((len(ul.group(1).replace("\t", "  ")) // 2, "ul", ul.group(2)))
                else:
                    items.append((len(ol.group(1).replace("\t", "  ")) // 2, "ol", ol.group(3)))
                index += 1
            out.append(_render_list(items))
            continue

        image = IMAGE_RE.match(line.strip())
        if image:
            out.append('<p><img src="%s" alt="%s"></p>'
                       % (html.escape(_safe_href(image.group(2))), image.group(1)))
            index += 1
            continue

        paragraph = []
        while index < len(lines) and lines[index].strip() and not (
                HEADING_RE.match(lines[index]) or FENCE_RE.match(lines[index])
                or TABLE_RE.match(lines[index].strip()) or QUOTE_RE.match(lines[index])
                or ULIST_RE.match(lines[index]) or OLIST_RE.match(lines[index])
                or HR_RE.match(lines[index])):
            paragraph.append(lines[index].strip())
            index += 1
        out.append("<p>%s</p>" % _inline(" ".join(paragraph)))
    return "\n".join(out)


def content_disposition(filename, fallback):
    """RFC 5987：ASCII 兜底 + filename* 支持中文与空格。"""
    quoted = urllib.parse.quote(filename, safe="")
    safe_fallback = fallback.encode("ascii", "ignore").decode("ascii") or "download"
    return 'attachment; filename="%s"; filename*=UTF-8\'\'%s' % (safe_fallback, quoted)


def export_name(entry_id, title, ext):
    """标题含非 ASCII 就用标题做文件名，否则用 id；ASCII 兜底永远是 id。"""
    title = (title or "").strip()
    if title and any(ord(char) > 127 for char in title):
        return "%s.%s" % (title, ext), "%s.%s" % (entry_id, ext)
    return "%s.%s" % (entry_id, ext), "%s.%s" % (entry_id, ext)


def page(title, meta_html, body_html):
    return ("<!doctype html>\n<html lang=\"zh-CN\">\n<head>\n<meta charset=\"utf-8\">\n"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
            "<title>%s</title>\n<style>%s</style>\n</head>\n<body>\n"
            "<h1>%s</h1>\n<div class=\"meta\">%s</div>\n%s\n</body>\n</html>\n"
            % (html.escape(title or "", quote=False), CSS,
               html.escape(title or "", quote=False), meta_html, body_html))


def render_entry_page(meta, body):
    tags = store.as_list(meta.get("tags"))
    systems = store.as_list(meta.get("systems"))
    parts = ["<span>%s</span>" % html.escape(str(meta.get("type") or ""))]
    if meta.get("date"):
        parts.append("<span>%s</span>" % html.escape(str(meta.get("date"))))
    if meta.get("status"):
        parts.append("<span>状态：%s</span>" % html.escape(str(meta.get("status"))))
    if systems:
        parts.append("<span>系统：%s</span>" % html.escape("、".join(systems)))
    if tags:
        parts.append("<span>标签：%s</span>" % html.escape("、".join(tags)))
    return page(str(meta.get("title") or ""), "".join(parts), render_markdown(body))


def archive_bytes(root):
    """vault 下全部 .md + 99-attachments/**；排除 _derived / _trash / 隐藏目录。"""
    buffer = io.BytesIO()
    count = 0
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as bundle:
        for path in store.iter_md_files(root):
            bundle.write(path, os.path.relpath(path, root).replace(os.sep, "/"))
            count += 1
        attachments = os.path.join(root, store.ATTACH_DIR)
        for dirpath, dirnames, filenames in os.walk(attachments):
            dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
            for name in sorted(filenames):
                if name.startswith("."):
                    continue
                path = os.path.join(dirpath, name)
                bundle.write(path, os.path.relpath(path, root).replace(os.sep, "/"))
                count += 1
    return buffer.getvalue(), count


def archive_name(when=None):
    return "kb-%s.zip" % time.strftime("%Y%m%d-%H%M", time.localtime(when))
