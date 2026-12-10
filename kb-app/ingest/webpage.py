"""普通网页导入：抓取 URL → 提取正文 → 转 Markdown（CONTRACT §4.9）。

公众号走 wechat 包；这里处理其它站点。正文提取用启发式：
优先 <article>/<main>，否则取「文本最多的容器」，再剔除 nav/footer/aside/script/style。
"""
import re
import urllib.error
import urllib.request
from html.parser import HTMLParser

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
MAX_BYTES = 5 * 1024 * 1024
DROP_TAGS = {"script", "style", "nav", "footer", "aside", "form", "noscript", "svg", "iframe"}
BLOCK_TAGS = {"div", "article", "main", "section", "td", "li", "p", "h1", "h2", "h3", "h4", "h5", "h6", "pre"}


class FetchError(Exception):
    def __init__(self, message, detail=""):
        super().__init__(message)
        self.message = message
        self.detail = detail


class _Node:
    __slots__ = ("tag", "text", "children", "attrs")

    def __init__(self, tag, attrs=None):
        self.tag = tag
        self.text = []
        self.children = []
        self.attrs = attrs or {}

    def size(self):
        return sum(len(t) for t in self.text) + sum(c.size() for c in self.children)


class _DomBuilder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = _Node("root")
        self.stack = [self.root]
        self.skip = 0
        self.title = ""
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        a = dict(attrs)
        if tag == "title":
            self._in_title = True
            return
        if tag in DROP_TAGS:
            self.skip += 1
            return
        if self.skip:
            return
        node = _Node(tag, a)
        self.stack[-1].children.append(node)
        self.stack.append(node)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag == "title":
            self._in_title = False
            return
        if tag in DROP_TAGS:
            self.skip = max(0, self.skip - 1)
            return
        if self.skip:
            return
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return

    def handle_data(self, data):
        if self._in_title:
            self.title += data
            return
        if self.skip:
            return
        self.stack[-1].text.append(data)


def _best_container(node):
    """返回正文容器：优先 article/main，否则文本量最大的块。"""
    if node.tag in ("article", "main"):
        return node
    best = None
    best_size = 0
    for child in node.children:
        if child.tag in DROP_TAGS:
            continue
        cand = _best_container(child) if child.tag in BLOCK_TAGS else child
        size = cand.size()
        if size > best_size:
            best, best_size = cand, size
    return best or node


def _render(node):
    """把容器节点还原成 HTML（保留标题/列表/表格/代码）。"""
    out = []
    for chunk in node.text:
        out.append(_escape(chunk))
    for child in node.children:
        tag = child.tag
        inner = _render(child)
        if not inner.strip():
            continue
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            out.append("<%s>%s</%s>" % (tag, inner, tag))
        elif tag == "p":
            out.append("<p>%s</p>" % inner)
        elif tag in ("ul", "ol", "li", "table", "thead", "tbody", "tr", "td", "th", "pre", "code", "blockquote", "strong", "em", "b", "i", "a", "img", "br", "hr"):
            attr = ""
            if tag == "a" and child.attrs.get("href"):
                attr = ' href="%s"' % _attr(child.attrs["href"])
            elif tag == "img" and (child.attrs.get("src") or child.attrs.get("data-src")):
                attr = ' src="%s"' % _attr(child.attrs.get("src") or child.attrs.get("data-src"))
            out.append("<%s%s>%s</%s>" % (tag, attr, inner, tag))
        else:
            out.append("<p>%s</p>" % inner if child.tag in BLOCK_TAGS else inner)
    return "".join(out)


def _escape(text):
    return (text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _attr(value):
    return (value or "").replace('"', "&quot;")


def fetch(url, timeout=20, max_bytes=MAX_BYTES):
    if not re.match(r"^https?://", url or ""):
        raise FetchError("链接必须以 http:// 或 https:// 开头", url)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(max_bytes + 1)
            final_url = resp.geturl()
            content_type = resp.headers.get("Content-Type", "")
    except urllib.error.HTTPError as exc:
        raise FetchError("抓取失败 HTTP %s" % exc.code, url)
    except Exception as exc:  # noqa: BLE001
        raise FetchError("抓取失败", "%s: %s" % (type(exc).__name__, exc))
    if len(raw) > max_bytes:
        raise FetchError("页面过大（超过 %d KB）" % (max_bytes // 1024), url)
    charset = "utf-8"
    match = re.search(r"charset=([\w-]+)", content_type or "", re.I)
    if match:
        charset = match.group(1)
    else:
        head = raw[:2048].decode("ascii", "ignore")
        match = re.search(r"charset=[\"']?([\w-]+)", head, re.I)
        if match:
            charset = match.group(1)
    try:
        text = raw.decode(charset, "replace")
    except LookupError:
        text = raw.decode("utf-8", "replace")
    return text, final_url, content_type


def _title_from_markdown(markdown):
    """没有 <title> 时，用正文里第一个像标题的行。"""
    for line in (markdown or "").split("\n"):
        text = line.strip().lstrip("#").strip()
        if 2 <= len(text) <= 60 and not text.startswith(("|", "-", ">", "![")):
            return text
    return ""


def parse_html(html, source="", hint_title=""):
    """把一段 HTML 提取成 Markdown（本地文件与在线页面共用）。"""
    builder = _DomBuilder()
    builder.feed(html or "")
    builder.close()
    title = (hint_title or "").strip() or (builder.title or "").strip() or source or "未命名网页"
    container = _best_container(builder.root)
    fragment = _render(container)
    from wechat import h2md

    markdown, images = h2md.html_to_markdown(fragment)
    markdown = re.sub(r"\n{3,}", "\n\n", markdown or "").strip()
    if not markdown:
        raise FetchError("没有提取到正文（可能是纯 JS 渲染的页面）", source)
    if not title or title.lower().endswith((".html", ".htm")) or title == source:
        title = _title_from_markdown(markdown) or title or "未命名网页"
    return {
        "title": title[:120],
        "markdown": markdown,
        "source": source,
        "chars": len(re.sub(r"\s", "", markdown)),
        "images": len(images or []),
    }


def to_markdown(url, timeout=20):
    """抓取并转换成 Markdown，返回 {title, markdown, source, chars}。"""
    html, final_url, _ctype = fetch(url, timeout=timeout)
    return parse_html(html, final_url or url)


def _legacy_to_markdown(url, timeout=20):
    html, final_url, _ctype = fetch(url, timeout=timeout)
    builder = _DomBuilder()
    builder.feed(html)
    builder.close()
    title = (builder.title or "").strip() or final_url
    container = _best_container(builder.root)
    fragment = _render(container)
    from wechat import h2md

    markdown, images = h2md.html_to_markdown(fragment)
    image_count = len(images or [])
    markdown = re.sub(r"\n{3,}", "\n\n", markdown or "").strip()
    if not markdown:
        raise FetchError("没有提取到正文（可能是纯 JS 渲染页面）", url)
    return {
        "title": title[:120],
        "markdown": markdown,
        "source": final_url or url,
        "chars": len(re.sub(r"\s", "", markdown)),
        "images": image_count,
    }
