"""HTML -> Markdown（标准库 html.parser）。

覆盖契约 §4.2：h1-h3、p、br、strong/em、code、pre、ul/ol/li、blockquote、a、img、hr；
微信 <section> 堆叠按块级处理；剥离 style/class；实体解码；连续空行折叠。
"""

import re
import urllib.parse
from html.parser import HTMLParser

TICK = chr(96)
FENCE = TICK * 3

BLOCK_TAGS = {
    "p", "div", "section", "article", "main", "header", "footer", "figure",
    "figcaption", "table", "tbody", "thead", "tr", "td", "th", "dl", "dt", "dd",
    "center", "address", "aside", "nav", "body", "html",
}
HEADING_LEVEL = {"h1": 1, "h2": 2, "h3": 3, "h4": 4, "h5": 5, "h6": 6}
SKIP_TAGS = {
    "script", "style", "head", "title", "meta", "link", "iframe", "noscript",
    "template", "svg", "form", "button", "select", "textarea",
}
VOID_TAGS = {
    "br", "hr", "img", "input", "source", "track", "wbr", "col",
    "area", "base", "embed", "param", "link", "meta",
}
WS_RE = re.compile(r"[ \t\r\n\f\v\u00a0]+")
BR = "\x00"  # <br> 的行内换行哨兵，避免与 HTML 源码的排版换行混淆


def collapse_ws(text):
    return WS_RE.sub(" ", text or "")


def clean_inline(text):
    text = collapse_ws(text)
    text = text.replace(BR, "\n")
    text = re.sub(r" ?\n ?", "\n", text)
    return text.strip()


LIST_ITEM_RE = re.compile(r"^(\s*)([-*+]|\d+\.) ")


def list_kind(block):
    match = LIST_ITEM_RE.match(block or "")
    if not match:
        return None
    return "ol" if match.group(2)[0].isdigit() else "ul"


def _safe_alt(text):
    return re.sub(r"[\[\]]", "", collapse_ws(text)).strip()


ALIGN_MARK = {"left": ":---", "center": ":---:", "right": "---:"}


# 微信有时把语言标签单独渲染成代码的第一行（围栏语言为空），需要认出来并搬进围栏
LANG_ALIASES = {
    "bash": "bash", "sh": "bash", "shell": "bash", "zsh": "bash", "console": "bash",
    "shellscript": "bash", "dotenv": "bash", "env": "bash", "bat": "bat", "cmd": "bat",
    "ini": "ini", "conf": "ini", "cfg": "ini", "systemd": "ini", "properties": "properties",
    "toml": "toml", "yaml": "yaml", "yml": "yaml", "json": "json", "json5": "json",
    "java": "java", "kotlin": "kotlin", "scala": "scala", "go": "go", "golang": "go",
    "python": "python", "py": "python", "python3": "python", "ruby": "ruby", "rb": "ruby",
    "js": "javascript", "javascript": "javascript", "node": "javascript",
    "ts": "typescript", "typescript": "typescript", "php": "php", "rust": "rust",
    "sql": "sql", "mysql": "sql", "postgres": "sql", "postgresql": "sql",
    "promql": "promql", "prometheus": "promql", "nginx": "nginx", "cmake": "cmake",
    "dockerfile": "dockerfile", "docker": "dockerfile", "makefile": "makefile", "make": "makefile",
    "xml": "xml", "html": "html", "css": "css", "scss": "scss", "c++": "cpp", "cpp": "cpp",
    "cs": "cs", "csharp": "cs", "c": "c", "powershell": "powershell", "ps1": "powershell",
    "diff": "diff", "patch": "diff", "text": "text", "plaintext": "text", "log": "text",
}
LANG_LINE_WORDS = frozenset(LANG_ALIASES)
LANG_LINE_RE = re.compile(r"^[A-Za-z0-9+#.-]{1,20}$")


def cell_align(attrs):
    """读 th/td 的 text-align（或 legacy align 属性）-> left/center/right/空。"""
    pairs = {(key or "").lower(): (value or "") for key, value in attrs}
    match = re.search(r"text-align\s*:\s*(left|center|right)", pairs.get("style", ""), re.I)
    if match:
        return match.group(1).lower()
    legacy = (pairs.get("align") or "").strip().lower()
    return legacy if legacy in ("left", "center", "right") else ""


def cell_text(raw):
    """单元格拍平成纯文本：折叠空白、nbsp 归一、转义管道符，<br> 保留换行。"""
    text = (raw or "").replace("\u00a0", " ").replace("\r", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\s*<br>\s*", "<br>", text)
    text = re.sub(r"\s+", " ", text)
    text = text.replace("|", "\\|")
    return text.strip()


def pre_language(attrs):
    """代码块语言：pre 的 data-lang 优先，其次 class 里的 language-*。"""
    pairs = {(key or "").lower(): (value or "") for key, value in attrs}
    lang = (pairs.get("data-lang") or "").strip()
    if not lang:
        match = re.search(r"language-([\w+#.-]+)", pairs.get("class", ""))
        if match:
            lang = match.group(1)
    return re.sub(r"[^\w+#.-]", "", lang)[:20]


class MarkdownParser(HTMLParser):
    def __init__(self, pre_breaks=True, tables=True, lang_line=True):
        HTMLParser.__init__(self, convert_charrefs=True)
        self.blocks = []
        self.buf = []
        self.images = []
        self.prefix = ""
        self.quote_depth = 0
        self.lists = []
        self.links = []
        self.skip_depth = 0
        self.pre_depth = 0
        self.pre_buf = []
        self.pre_lang = ""
        self.pre_breaks = pre_breaks
        self.tables = tables
        self.lang_line = lang_line
        self.table = None

    # ------------------------------------------------------------- 输出

    def flush(self):
        """把当前行内缓冲收成一个块。"""
        text = clean_inline("".join(self.buf))
        self.buf = []
        if not text:
            return
        prefix, self.prefix = self.prefix, ""
        lines = [line.rstrip() for line in text.split("\n")]
        while lines and not lines[0].strip():
            lines.pop(0)
        while lines and not lines[-1].strip():
            lines.pop()
        if not lines:
            return
        if self.quote_depth:
            marker = "> " * self.quote_depth
            lines = [(marker + line) if line.strip() else ">" for line in lines]
        body = "\n".join(lines)
        if prefix:
            body = prefix + body
        self.blocks.append(body)

    def _pre_newline(self):
        """代码容器内产生一次换行（不重复、不丢字符、不插空格）。"""
        if not self.pre_breaks:
            return
        if self.pre_buf and not self.pre_buf[-1].endswith("\n"):
            self.pre_buf.append("\n")

    def _end_pre(self):
        raw = "".join(self.pre_buf).replace("\r\n", "\n").replace("\r", "\n")
        raw = raw.replace("\u00a0", " ")
        self.pre_buf = []
        lines = [line.rstrip() for line in raw.split("\n")]
        while lines and not lines[0].strip():
            lines.pop(0)
        while lines and not lines[-1].strip():
            lines.pop()
        if not lines:
            self.pre_lang = ""
            return
        lang = (self.pre_lang or "").strip()
        if self.lang_line and len(lines) > 1 and LANG_LINE_RE.match(lines[0].strip()):
            word = lines[0].strip().lower()
            if word in LANG_LINE_WORDS:
                if not lang:
                    lang = word              # 围栏没语言：首行就是语言标签，搬进围栏
                    lines.pop(0)
                elif (lang.lower() == word
                      or LANG_ALIASES.get(lang.lower()) == LANG_ALIASES.get(word)):
                    lines.pop(0)             # 围栏已有语言，首行只是重复的同义词
        self.pre_lang = ""
        fence = FENCE + lang
        self.blocks.append(fence + "\n" + "\n".join(lines) + "\n" + FENCE)

    # ------------------------------------------------------------- 表格

    def _table_start(self, tag, attrs):
        table = self.table
        if tag == "table":
            table["depth"] += 1
            return
        if table["depth"] > 1:
            return
        if tag == "thead":
            table["in_head"] = True
        elif tag == "tbody":
            table["in_head"] = False
        elif tag == "tr":
            table["row"] = {"cells": [], "aligns": [], "head": table["in_head"]}
        elif tag in ("td", "th"):
            if table["row"] is None:
                table["row"] = {"cells": [], "aligns": [], "head": table["in_head"]}
            table["cell"] = []
            table["span"] = 1
            for key, value in attrs:
                if (key or "").lower() == "colspan":
                    try:
                        table["span"] = max(1, int((value or "1").strip()))
                    except ValueError:
                        table["span"] = 1
            table["align"] = cell_align(attrs)
            if tag == "th":
                table["row"]["head"] = True
        elif tag == "br" and table["cell"] is not None:
            table["cell"].append("<br>")
        elif tag == "img" and table["cell"] is not None:
            for key, value in attrs:
                if (key or "").lower() == "alt" and value:
                    table["cell"].append(value)

    def _table_end(self, tag):
        table = self.table
        if tag == "table":
            table["depth"] -= 1
            if table["depth"] <= 0:
                self.table = None
                self._emit_table(table)
            return
        if table["depth"] > 1:
            return
        if tag == "thead":
            table["in_head"] = False
        elif tag in ("td", "th"):
            if table["row"] is not None and table["cell"] is not None:
                table["row"]["cells"].append(cell_text("".join(table["cell"])))
                table["row"]["aligns"].append(table.get("align") or "")
                for _ in range(table.get("span", 1) - 1):
                    table["row"]["cells"].append("")  # colspan 补齐空列，避免错位
                    table["row"]["aligns"].append("")
            table["cell"] = None
            table["span"] = 1
            table["align"] = ""
        elif tag == "tr":
            if table["row"] is not None and table["row"]["cells"]:
                table["rows"].append(table["row"])
            table["row"] = None

    def _emit_table(self, table):
        rows = [row for row in table["rows"] if row["cells"]]
        if not rows:
            return
        header = None
        data = []
        for row in rows:
            if header is None and row["head"]:
                header = row
            else:
                data.append(row)
        if header is None:
            header, data = data[0], data[1:]
        width = max([len(header["cells"])] + [len(row["cells"]) for row in data])

        def render(row):
            cells = row["cells"] + [""] * (width - len(row["cells"]))
            return "| " + " | ".join(cells) + " |"

        aligns = (header["aligns"] + [""] * width)[:width]
        separator = "| " + " | ".join(ALIGN_MARK.get(a, "---") for a in aligns) + " |"
        lines = [render(header), separator]
        lines.extend(render(row) for row in data)
        self.blocks.append("\n".join(lines))

    def _handle_img(self, attrs):
        pairs = {}
        for key, value in attrs:
            pairs[(key or "").lower()] = value or ""
        src = pairs.get("data-src") or pairs.get("src") or ""
        alt = pairs.get("alt") or ""
        index = len(self.images)
        self.images.append({"src": src.strip(), "alt": alt.strip()})
        self.buf.append("![%s](IMGREF%d)" % (_safe_alt(alt), index))

    # ------------------------------------------------------------- 事件

    def handle_starttag(self, tag, attrs):
        tag = (tag or "").lower()
        if self.skip_depth:
            if tag in SKIP_TAGS and tag not in VOID_TAGS:
                self.skip_depth += 1
            return
        if self.pre_depth:
            # 微信把每行代码渲染成一个 <li>，必须在容器内把行边界还原出来
            if tag == "pre":
                self.pre_depth += 1
            elif tag == "br":
                self.pre_buf.append("\n")
            elif tag == "li":
                self._pre_newline()
            elif tag == "code":
                # 语言也可能标在内层 code 上：<pre><code class="language-ruby">
                if not self.pre_lang:
                    self.pre_lang = pre_language(attrs)
                # 微信把每行代码渲染成一个 <code>，新 code 元素就是新的一行
                self._pre_newline()
            return
        if self.table is not None:
            self._table_start(tag, attrs)
            return
        if tag in SKIP_TAGS:
            if tag not in VOID_TAGS:
                self.skip_depth = 1
            return
        if tag == "table":
            if not self.tables:
                self.flush()  # 关掉表格时退回旧行为（单元格各成段落）
                return
            self.flush()
            self.table = {"rows": [], "row": None, "cell": None, "span": 1,
                          "align": "", "in_head": False, "depth": 1}
            return
        if tag in HEADING_LEVEL:
            self.flush()
            self.prefix = "#" * HEADING_LEVEL[tag] + " "
            return
        if tag in BLOCK_TAGS:
            self.flush()
            return
        if tag == "br":
            self.buf.append(BR)
            return
        if tag == "hr":
            self.flush()
            self.blocks.append("---")
            return
        if tag in ("ul", "ol"):
            self.flush()
            self.lists.append([tag, 0])
            return
        if tag == "li":
            self.flush()
            depth = max(0, len(self.lists) - 1)
            marker = "- "
            if self.lists and self.lists[-1][0] == "ol":
                self.lists[-1][1] += 1
                marker = "%d. " % self.lists[-1][1]
            self.prefix = "  " * depth + marker
            return
        if tag == "blockquote":
            self.flush()
            self.quote_depth += 1
            return
        if tag == "pre":
            self.flush()
            self.pre_depth = 1
            self.pre_buf = []
            self.pre_lang = pre_language(attrs)
            return
        if tag == "code":
            self.buf.append(TICK)
            return
        if tag in ("strong", "b"):
            self.buf.append("**")
            return
        if tag in ("em", "i"):
            self.buf.append("*")
            return
        if tag == "a":
            href = ""
            for key, value in attrs:
                if (key or "").lower() == "href":
                    href = (value or "").strip()
            self.buf.append("[")
            self.links.append((len(self.buf) - 1, href))
            return
        if tag == "img":
            self._handle_img(attrs)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        tag = (tag or "").lower()
        if self.skip_depth:
            if tag in SKIP_TAGS and tag not in VOID_TAGS:
                self.skip_depth -= 1
            return
        if self.pre_depth:
            if tag == "pre":
                self.pre_depth -= 1
                if self.pre_depth == 0:
                    self._end_pre()
            elif tag in ("li", "p", "div"):
                self._pre_newline()
            return
        if self.table is not None:
            self._table_end(tag)
            return
        if tag in HEADING_LEVEL or tag in BLOCK_TAGS:
            self.flush()
            return
        if tag in ("ul", "ol"):
            self.flush()
            if self.lists:
                self.lists.pop()
            return
        if tag == "li":
            self.flush()
            return
        if tag == "blockquote":
            self.flush()
            self.quote_depth = max(0, self.quote_depth - 1)
            return
        if tag == "code":
            self.buf.append(TICK)
            return
        if tag in ("strong", "b"):
            self.buf.append("**")
            return
        if tag in ("em", "i"):
            self.buf.append("*")
            return
        if tag == "a":
            if not self.links:
                return
            index, href = self.links.pop()
            bad = (not href) or href.lower().startswith(("javascript:", "#", "void("))
            if bad:
                if 0 <= index < len(self.buf):
                    self.buf[index] = ""
            else:
                self.buf.append("](%s)" % href)

    def handle_data(self, data):
        if self.skip_depth or not data:
            return
        if self.pre_depth:
            self.pre_buf.append(data)
            return
        if self.table is not None:
            table = self.table
            if table["cell"] is not None and table["depth"] == 1:
                table["cell"].append(data)
            return
        self.buf.append(collapse_ws(data))

    def handle_comment(self, data):
        return

    def handle_decl(self, decl):
        return

    def handle_pi(self, data):
        return


# ---------------------------------------------------------------- 排版规则
# 契约/任务书 S7：内容结构改对（伪标题提升、裸 URL 列表化、列表不被打断、清理）

ZW_RE = re.compile(r"[\u200b\u200c\u200d\ufeff]")
QUOTE_LINE_RE = re.compile(r"^>")
LIST_QUOTE_RE = re.compile(r"^\s*(?:[-*+]|\d+\.)\s+>\s?(.*)$")
_BACKTICK = chr(96)
TITLE_PUNCT_RE = re.compile(
    r"[\s\u3000\u00a0!-/:-@\[-" + _BACKTICK + r"{-~，。、；：？！“”‘’（）【】《》〈〉—–…·]+")
BARE_URL_RE = re.compile(r"^https?://\S+$")
IMAGE_LINE_RE = re.compile(r"^!\[[^\]]*\]\([^)]*\)$")
HEADING_LINE_RE = re.compile(r"^#{1,6}\s+")
BOLD_ONLY_RE = re.compile(r"^\*\*(.+)\*\*$")
PSEUDO_MAX_LEN = 20
PSEUDO_BAD_CHARS = "。，；！？：,;!?:"


def pseudo_heading_text(line):
    """独占一行的 **短文本**（<=20 字、无句末标点）-> 标题文本；否则 None。"""
    line = (line or "").strip()
    if HEADING_LINE_RE.match(line):
        return None
    match = BOLD_ONLY_RE.match(line)
    if not match:
        return None
    text = match.group(1).strip()
    if not text or "**" in text or len(text) > PSEUDO_MAX_LEN:
        return None
    if any(char in PSEUDO_BAD_CHARS for char in text):
        return None
    return text


def url_label(url):
    """裸 URL 的链接文字：路径尾段优先，纯数字/空则退回域名。"""
    parts = urllib.parse.urlsplit((url or "").strip())
    host = parts.hostname or ""
    tail = (parts.path or "").rstrip("/").rsplit("/", 1)[-1]
    if tail and not tail.isdigit() and len(tail) <= 40:
        return tail
    return host or url


def _last_line(block):
    return block.split("\n")[-1]


def _split_blocks(text):
    """按块切分（代码围栏内部不切、图片/裸 URL/引用行各自成块）。"""
    blocks = []
    current = []
    in_fence = False
    for raw_line in text.split("\n"):
        line = raw_line.rstrip()
        if line.strip().startswith(FENCE):
            in_fence = not in_fence
            current.append(line)
            continue
        if in_fence:
            current.append(line)
            continue
        if not line.strip():
            if current:
                blocks.append(current)
                current = []
            continue
        stripped = line.strip()
        if (IMAGE_LINE_RE.match(stripped) or BARE_URL_RE.match(stripped)
                or QUOTE_LINE_RE.match(stripped)):
            if current:
                blocks.append(current)
                current = []
            blocks.append([line])
            continue
        current.append(line)
    if current:
        blocks.append(current)
    return blocks


def normalize_title(text):
    """比较标题用：去掉空白与标点，忽略大小写。"""
    return TITLE_PUNCT_RE.sub("", text or "").lower()


def strip_duplicate_title(markdown, title):
    """首行是 H1 且与文章 title 相同/是 title 的子串时删掉（避免标题显示两遍）。"""
    markdown = markdown or ""
    title_norm = normalize_title(title)
    if not title_norm or not markdown:
        return markdown
    lines = markdown.split("\n")
    first = next((index for index, line in enumerate(lines) if line.strip()), None)
    if first is None:
        return markdown
    match = re.match(r"^#\s+(.*)$", lines[first].strip())
    if not match:
        return markdown
    line_norm = normalize_title(match.group(1))
    if not line_norm or not (line_norm == title_norm or line_norm in title_norm):
        return markdown
    rest = lines[first + 1:]
    while rest and not rest[0].strip():
        rest.pop(0)
    return "\n".join(lines[:first] + rest).strip()


def _quote_line(raw_line):
    """把「列表项里的引用」（- > x / 1. > x）还原成引用块。"""
    match = LIST_QUOTE_RE.match(raw_line)
    if not match:
        return None
    text = match.group(1).strip()
    return ("> " + text) if text else ">"


def _preprocess(markdown):
    """去零宽 / nbsp 归一 + 恢复列表里的引用块（跳过代码围栏内部）。"""
    text = ZW_RE.sub("", markdown or "").replace("\u00a0", " ")
    out = []
    in_fence = False
    for raw_line in text.split("\n"):
        if raw_line.strip().startswith(FENCE):
            in_fence = not in_fence
            out.append(raw_line.rstrip())
            continue
        if in_fence:
            out.append(raw_line.rstrip())
            continue
        quote = _quote_line(raw_line)
        out.append(quote if quote is not None else raw_line.rstrip())
    return "\n".join(out)


def _squeeze_spaces(markdown):
    """把行内连续空格压成 1 个（缩进与代码块内不动）。"""
    out = []
    in_fence = False
    for line in markdown.split("\n"):
        if line.strip().startswith(FENCE):
            in_fence = not in_fence
            out.append(line)
            continue
        if in_fence or line.strip().startswith("|"):
            out.append(line)  # 代码块与表格行原样保留
        else:
            out.append(re.sub(r"(?<=\S) {2,}(?=\S)", " ", line))
    return "\n".join(out)


def typeset(markdown):
    """在 Markdown 上做结构化排版（规则 1-6），纯文本后处理。"""
    blocks = _split_blocks(_preprocess(markdown))

    out = []
    in_list = False
    url_indent = ""
    for lines in blocks:
        if all(line.strip().startswith("|") for line in lines):
            out.append("\n".join(lines))  # 表格原样保留，不做任何排版改写
            in_list = False
            continue

        if all(LIST_ITEM_RE.match(line) for line in lines):
            kind = list_kind(lines[0])
            if in_list and kind == list_kind(_last_line(out[-1])):
                out[-1] = out[-1] + "\n" + "\n".join(lines)
            else:
                out.append("\n".join(lines))
            in_list = True
            url_indent = "  "
            continue

        if all(BARE_URL_RE.match(line.strip()) for line in lines):
            # 紧跟在列表项后面 -> 作为该列表的子项（缩进 2 空格），否则自成列表
            indent = url_indent if in_list else ""
            items = [
                "%s- [%s](%s)" % (indent, url_label(line.strip()), line.strip())
                for line in lines
            ]
            if in_list:
                out[-1] = out[-1] + "\n" + "\n".join(items)
            else:
                out.append("\n".join(items))
            url_indent = indent
            in_list = True
            continue

        if all(QUOTE_LINE_RE.match(line.strip()) for line in lines):
            if out and QUOTE_LINE_RE.match(_last_line(out[-1]).strip()):
                out[-1] = out[-1] + "\n" + "\n".join(lines)
            else:
                out.append("\n".join(lines))
            in_list = False
            continue

        if len(lines) == 1:
            line = lines[0].strip()
            heading = pseudo_heading_text(line)
            if heading and not IMAGE_LINE_RE.match(line):
                out.append("## " + heading)
            else:
                out.append(line)  # 标题 / 图片 / 普通段落原样保留（图片块天然独占）
            in_list = False
            continue

        out.append("\n".join(lines))  # 多行段落（br 折行）不合并、不改写
        in_list = False

    return _squeeze_spaces("\n\n".join(block for block in out if block.strip()).strip())


def html_to_markdown(html, apply_typeset=True, pre_breaks=True, tables=True, lang_line=True):
    """返回 (markdown, images)；images 里的 src 在 markdown 中写成 IMGREF<n> 占位。

    pre_breaks / tables 置 False 只用于复现旧行为做 before/after 对比（线上恒为 True）。
    """
    parser = MarkdownParser(pre_breaks=pre_breaks, tables=tables, lang_line=lang_line)
    try:
        parser.feed(html or "")
        parser.close()
    except Exception:
        pass
    parser.flush()
    merged = []
    for block in parser.blocks:
        if not block or not block.strip():
            continue
        kind = list_kind(block)
        # 同类列表项之间只留单换行，否则会被拆成多个列表
        if merged and kind and kind == list_kind(merged[-1].split("\n")[-1]):
            merged[-1] = merged[-1] + "\n" + block
        else:
            merged.append(block)
    markdown = "\n\n".join(merged)
    markdown = re.sub(r"\n{3,}", "\n\n", markdown)
    markdown = markdown.strip()
    if apply_typeset:
        markdown = typeset(markdown)
    return markdown, parser.images
