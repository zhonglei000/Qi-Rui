"""公众号 HTML -> 结构化字段；受限抓取（域名白名单，防 SSRF）。

契约 §4.2：主路径是粘贴 HTML；服务端抓取只做一次尝试并给可执行指引。
"""

import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

ALLOWED_HOSTS = ("mp.weixin.qq.com", "mmbiz.qpic.cn")
MAX_REDIRECTS = 3
DEFAULT_TIMEOUT = 20
# 2026-11-04 裁决：默认 3MB -> 8MB（真实长文常见 3.5MB，3MB 会把能抓的也挡掉）
MAX_HTML_BYTES = 8 * 1024 * 1024
MAX_HTML_BYTES_ENV = "KB_WECHAT_MAX_HTML_BYTES"
PROXY_ENV = "KB_WECHAT_PROXY"
PROXY_HINT = (
    "抓取走的是 KB_WECHAT_PROXY 指定的代理，但连不上：检查隧道进程/端口是否在跑，"
    "或临时清空该环境变量改回直连。"
)
REFERER = "https://mp.weixin.qq.com/"
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
CAPTCHA_MARKERS = ("环境异常", "完成验证后即可继续访问", "wappoc_appmsgcaptcha", "去验证")
HINT = (
    "微信正文有验证码拦截（服务端直连实测 302 → 验证码页），自动抓取基本不可用。"
    "请在浏览器打开文章 → 全选复制正文 → 粘贴到 html 字段再解析。"
)
TAG_RE = re.compile(r"<[^>]+>")
VOID_TAGS = {
    "br", "img", "hr", "input", "meta", "link", "source", "area",
    "base", "embed", "param", "track", "wbr", "col",
}


def max_html_bytes():
    """抓取 HTML 的上限：默认 8MB，可用 KB_WECHAT_MAX_HTML_BYTES 覆盖。"""
    try:
        value = int(os.environ.get(MAX_HTML_BYTES_ENV, "") or 0)
    except ValueError:
        return MAX_HTML_BYTES
    return value if value > 0 else MAX_HTML_BYTES


def proxy_url():
    """KB_WECHAT_PROXY（如 http://127.0.0.1:17999）非空时所有抓取都走它。"""
    return (os.environ.get(PROXY_ENV) or "").strip()


def display_proxy(url=None):
    """展示用：去掉 user:pass，避免把代理凭据写进响应/日志。"""
    raw = proxy_url() if url is None else url
    if not raw:
        return ""
    parts = urllib.parse.urlsplit(raw)
    host = parts.hostname or ""
    port = ":%d" % parts.port if parts.port else ""
    return "%s://%s%s" % (parts.scheme or "http", host, port)


def build_opener():
    handlers = [_WhitelistRedirect()]
    proxy = proxy_url()
    if proxy:
        handlers.append(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    return urllib.request.build_opener(*handlers)


class FetchError(Exception):
    """抓取失败；final_url/status/size 让调用方能按真实特征分类而不是猜。"""

    def __init__(self, message, detail="", hint="", final_url="", status=0, size=0):
        Exception.__init__(self, message)
        self.message = message
        self.detail = detail
        self.hint = hint
        self.final_url = final_url
        self.status = status
        self.size = size


class NoContent(Exception):
    def __init__(self, message, detail="", hint=""):
        Exception.__init__(self, message)
        self.message = message
        self.detail = detail
        self.hint = hint


# ------------------------------------------------------------------ 抓取

def check_url(url):
    """只允许 http(s) + 白名单域名 + 默认端口（防 SSRF）。"""
    if not isinstance(url, str) or not url.strip():
        raise FetchError("缺少 url", "", HINT)
    raw = url.strip()
    parsed = urllib.parse.urlsplit(raw)
    if parsed.scheme not in ("http", "https"):
        raise FetchError("只允许 http(s) 链接", raw, HINT)
    host = (parsed.hostname or "").lower()
    if host not in ALLOWED_HOSTS:
        raise FetchError(
            "域名不在白名单", raw,
            "只允许抓取 %s；其它地址一律拒绝（防 SSRF）。公众号正文请复制粘贴。"
            % " / ".join(ALLOWED_HOSTS),
        )
    try:
        port = parsed.port
    except ValueError:
        port = None
    if port not in (None, 80, 443):
        raise FetchError("端口不允许", raw, "只允许 80/443")
    return raw


class _WhitelistRedirect(urllib.request.HTTPRedirectHandler):
    max_redirections = MAX_REDIRECTS

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urllib.parse.urljoin(req.full_url, newurl)
        check_url(target)  # 每一跳都验白名单
        return urllib.request.HTTPRedirectHandler.redirect_request(
            self, req, fp, code, msg, headers, target
        )


def decode_bytes(data, content_type=""):
    charset = ""
    match = re.search(r"charset=([\w-]+)", content_type or "", re.I)
    if match:
        charset = match.group(1)
    if not charset:
        match = re.search(br"<meta[^>]+charset=[\"']?([\w-]+)", data[:4096], re.I)
        if match:
            charset = match.group(1).decode("ascii", "ignore")
    for encoding in (charset, "utf-8", "gb18030"):
        if not encoding:
            continue
        try:
            return data.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
    return data.decode("utf-8", "replace")


def fetch_bytes(url, max_bytes, referer=REFERER, timeout=DEFAULT_TIMEOUT):
    """返回 (data, final_url, content_type)；超限/被拦/非白名单抛 FetchError。

    只发一次请求定性：实测默认 UA / 桌面 Chrome UA / 微信移动 UA+Referer /
    先取 cookie 再抓，四种策略拿到的是同一份字节，多 UA 重试没有意义。
    """
    check_url(url)
    opener = build_opener()
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Referer": referer,
            "Accept": "*/*",
            "Accept-Language": "zh-CN,zh;q=0.9",
        },
    )
    try:
        response = opener.open(request, timeout=timeout)
    except urllib.error.HTTPError as exc:
        raise FetchError("抓取失败", "HTTP %s" % exc.code, HINT,
                         final_url=getattr(exc, "url", "") or url, status=exc.code)
    except urllib.error.URLError as exc:
        reason = str(getattr(exc, "reason", exc))
        if proxy_url():
            raise FetchError(
                "代理连接失败",
                "%s（代理 %s 不可用）" % (reason, display_proxy()),
                PROXY_HINT, final_url=url,
            )
        raise FetchError("抓取失败", reason, HINT, final_url=url)
    except (OSError, ValueError) as exc:
        raise FetchError("抓取失败", str(exc), HINT, final_url=url)
    with response:
        final_url = response.geturl()
        status = getattr(response, "status", 200) or 200
        check_url(final_url)
        content_type = response.headers.get("Content-Type", "") if response.headers else ""
        chunks = []
        size = 0
        while True:
            chunk = response.read(65536)
            if not chunk:
                break
            size += len(chunk)
            if size > max_bytes:
                raise FetchError(
                    "响应过大",
                    "%s 超过 %d 字节上限（已读 %d 字节，HTTP %s）"
                    % (final_url or url, max_bytes, size, status),
                    HINT, final_url=final_url, status=status, size=size,
                )
            chunks.append(chunk)
    return b"".join(chunks), final_url, content_type


def looks_blocked(html, final_url=""):
    if final_url and "wappoc_appmsgcaptcha" in final_url:
        return True
    return any(marker in (html or "") for marker in CAPTCHA_MARKERS)


# 抓取结果分类：文章不存在 / 验证码拦截 / 其它，用户下一步动作完全不同
PAGE_OK = "ok"
PAGE_NOT_FOUND = "not_found"
PAGE_CAPTCHA = "captcha"
PAGE_OTHER = "other"

NOT_FOUND_MARKERS = (
    "参数错误",
    "该内容已被发布者删除",
    "此内容因违规无法查看",
    "该内容已被删除",
    "链接已失效",
    "内容不存在",
)


def classify_page(html, final_url="", status=200, size=0):
    """把抓回来的页面分四类，返回 (kind, 可读特征)。"""
    text = html or ""
    if final_url and "wappoc_appmsgcaptcha" in final_url:
        return PAGE_CAPTCHA, "落地页是验证码页: %s" % final_url
    if slice_element(text, element_id="js_content") is not None:
        return PAGE_OK, ""
    for marker in CAPTCHA_MARKERS:
        if marker in text:
            return PAGE_CAPTCHA, "页面提示「%s」（HTTP %s, %d 字节, 无 #js_content）" % (
                marker, status, size)
    for marker in NOT_FOUND_MARKERS:
        if marker in text:
            return PAGE_NOT_FOUND, "页面提示「%s」（HTTP %s, %d 字节, 无 #js_content）" % (
                marker, status, size)
    return PAGE_OTHER, (
        "HTTP %s, %d 字节, 无 #js_content（activity-name=%d, var ct=%d）"
        % (status, size, int("activity-name" in text), int("var ct" in text))
    )


# --------------------------------------------------------------- 元素切片

class _Slicer(HTMLParser):
    def __init__(self, text, element_id=None, tag_name=None):
        HTMLParser.__init__(self, convert_charrefs=True)
        self.text = text
        self.element_id = element_id
        self.tag_name = tag_name
        self.root_tag = None
        self.start = None
        self.end = None
        self.depth = 0
        self.line_starts = [0]
        for index, char in enumerate(text):
            if char == "\n":
                self.line_starts.append(index + 1)

    def _offset(self):
        line, column = self.getpos()
        if 1 <= line <= len(self.line_starts):
            return self.line_starts[line - 1] + column
        return len(self.text)

    def handle_starttag(self, tag, attrs):
        if self.start is not None:
            if tag not in VOID_TAGS:
                self.depth += 1
            return
        matched = False
        if self.element_id:
            matched = (dict(attrs).get("id") or "") == self.element_id
        elif self.tag_name:
            matched = tag == self.tag_name
        if matched:
            self.root_tag = tag
            self.start = self._offset() + len(self.get_starttag_text() or "")
            self.depth = 0

    def handle_endtag(self, tag):
        if self.start is None or self.end is not None:
            return
        if self.depth == 0:
            if tag == self.root_tag:
                self.end = self._offset()
        else:
            self.depth -= 1


def slice_element(html, element_id=None, tag_name=None):
    """返回元素内部 HTML；找不到返回 None。"""
    slicer = _Slicer(html, element_id=element_id, tag_name=tag_name)
    try:
        slicer.feed(html or "")
    except Exception:
        return None
    if slicer.start is None:
        return None
    end = slicer.end if slicer.end is not None else len(slicer.text)
    return slicer.text[slicer.start:end]


# --------------------------------------------------------------- 字段提取

def strip_tags(text):
    import html as html_module

    return html_module.unescape(TAG_RE.sub("", text or ""))


def _meta_content(html, key):
    patterns = (
        r"<meta[^>]+(?:property|name)\s*=\s*[\"']%s[\"'][^>]*content\s*=\s*[\"']([^\"']*)[\"']",
        r"<meta[^>]+content\s*=\s*[\"']([^\"']*)[\"'][^>]*(?:property|name)\s*=\s*[\"']%s[\"']",
    )
    for pattern in patterns:
        match = re.search(pattern % re.escape(key), html or "", re.I | re.S)
        if match:
            return strip_tags(match.group(1)).strip()
    return ""


def _element_text(html, element_id):
    inner = slice_element(html, element_id=element_id)
    if inner is None:
        return ""
    return strip_tags(inner).strip()


def _first_heading(html):
    match = re.search(r"<h1[^>]*>(.*?)</h1>", html or "", re.I | re.S)
    return strip_tags(match.group(1)).strip() if match else ""


def var_value(html, name):
    patterns = (
        r"(?:var|let)\s+%s\s*=\s*[\"']([^\"']*)[\"']",
        r"window\.%s\s*=\s*[\"']([^\"']*)[\"']",
        r"[\"']?%s[\"']?\s*:\s*[\"']([^\"']*)[\"']",
    )
    for pattern in patterns:
        match = re.search(pattern % re.escape(name), html or "", re.I)
        if match and match.group(1).strip():
            return strip_tags(match.group(1)).strip()
    return ""


def _fmt_timestamp(seconds):
    # 公众号发布时间按中国标准时间（UTC+8）取日期，避免跨时区差一天
    return time.strftime("%Y-%m-%d", time.gmtime(int(seconds) + 8 * 3600))


def _published_at(html):
    for name in ("ct", "create_time", "publish_time"):
        raw = var_value(html, name)
        if raw.isdigit():
            return _fmt_timestamp(int(raw))
    match = re.search(r"\"(?:publish_time|createTime|create_time)\"\s*:\s*\"?(\d{10})", html or "")
    if match:
        return _fmt_timestamp(int(match.group(1)))
    return ""


def _valid_source(text):
    """只接受 http(s) 链接，其它（javascript: 等）当空串，防注入。"""
    value = strip_tags(text or "").strip()
    if not value:
        return ""
    lowered = value.lower()
    if not (lowered.startswith("http://") or lowered.startswith("https://")):
        return ""
    return value


def source_url(html):
    """契约 §4.2 source 优先级：#kb_source 文本 -> canonical href -> og:url。"""
    value = _valid_source(_element_text(html, "kb_source"))
    if value:
        return value
    match = re.search(
        r"<link[^>]+rel=[\"']canonical[\"'][^>]*href=[\"']([^\"']+)[\"']", html or "", re.I
    )
    if match:
        value = _valid_source(match.group(1))
        if value:
            return value
    return _valid_source(_meta_content(html, "og:url"))


def _has_text(html):
    return bool(strip_tags(html).strip())


def extract(html, source="", warnings=None):
    """返回 {title, author, published_at, source, content_html, warnings}。"""
    warnings = warnings if warnings is not None else []
    content = slice_element(html, element_id="js_content")
    if content is None:
        body = slice_element(html, tag_name="body")
        if body is not None:
            # 有 <body> 但正文为空 -> 视为没有正文（不把整页当正文）
            content = body if _has_text(body) else ""
        else:
            # 用户只复制了正文片段：整个输入当正文
            content = html or ""
    if not _has_text(content):
        raise NoContent("找不到正文", "输入里没有可用的正文块", HINT)

    title = (
        _element_text(html, "activity-name")
        or _meta_content(html, "og:title")
        or _first_heading(html)
    ).strip()
    author = (_element_text(html, "js_name") or var_value(html, "nickname")
              or var_value(html, "nick_name")).strip()
    published = _published_at(html)
    if not title:
        warnings.append("未提取到标题（#activity-name / og:title / h1 都没有）")
    if not author:
        warnings.append("未提取到公众号名（#js_name / var nickname 都没有）")
    if not published:
        warnings.append("未提取到发布时间（页面里没有 var ct）")
    if not source:
        source = source_url(html)
    return {
        "title": title,
        "author": author,
        "published_at": published,
        "source": source,
        "content_html": content,
        "warnings": warnings,
    }
