"""一键入库（契约 §4.4）：token 鉴权 + 复用 preview/save 编排。

安全约束：token 只从 KB_INGEST_TOKEN 或 /etc/kb/ingest.token 读；比较用
hmac.compare_digest；任何响应/日志都不回显 token（连前缀也不）。
"""

import hmac
import json
import os

from . import preview, save

TOKEN_ENV = "KB_INGEST_TOKEN"
TOKEN_FILE_ENV = "KB_INGEST_TOKEN_FILE"
TOKEN_FILE = "/etc/kb/ingest.token"
MAX_BODY_BYTES = 2 * 1024 * 1024
ALLOWED_ORIGIN = "https://mp.weixin.qq.com"
ALLOWED_CONTENT_TYPES = ("application/json", "text/html")
DEFAULT_TITLE = "未命名公众号文章"


def header(headers, name):
    """兼容 email.message.Message（服务端）与普通 dict（单测）。"""
    if headers is None:
        return ""
    value = None
    try:
        value = headers.get(name)
    except Exception:
        value = None
    if value is None and isinstance(headers, dict):
        for key, item in headers.items():
            if str(key).lower() == name.lower():
                value = item
                break
    if isinstance(value, (list, tuple)):
        value = value[0] if value else ""
    return (value or "").strip()


def configured_token():
    """优先级：KB_INGEST_TOKEN -> KB_INGEST_TOKEN_FILE（默认 /etc/kb/ingest.token）。"""
    value = (os.environ.get(TOKEN_ENV) or "").strip()
    if value:
        return value
    path = (os.environ.get(TOKEN_FILE_ENV) or "").strip() or TOKEN_FILE
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return handle.read().strip()
    except OSError:
        return ""


def _same(provided, expected):
    try:
        return hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))
    except (AttributeError, UnicodeError):
        return False


def _size_error(limit):
    return 413, {"error": "请求体过大", "detail": "上限 2MB"}


def _decode(raw):
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("gb18030", "replace")


def _parse_payload(raw, content_type):
    ctype = (content_type or "").split(";")[0].strip().lower()
    if ctype == "text/html":
        return {"html": _decode(raw)}
    if ctype in ("application/json", "text/json", ""):
        try:
            payload = json.loads(_decode(raw) or "{}")
        except ValueError as exc:
            return 400, {"error": "请求体不是合法 JSON", "detail": str(exc)}
        if not isinstance(payload, dict):
            return 400, {"error": "请求体必须是 JSON 对象", "detail": ""}
        return payload
    return 415, {
        "error": "不支持的 Content-Type", "detail": ctype or "（空）",
        "hint": "只接受 application/json 或 text/html",
    }


def handle(root, raw, content_type, headers, raw_size=None):
    """POST /api/wechat/ingest 的纯函数实现，返回 (status, payload)。"""
    size = len(raw or b"") if raw_size is None else raw_size
    if size > MAX_BODY_BYTES:
        return _size_error(MAX_BODY_BYTES)

    expected = configured_token()
    if not expected:
        return 503, {
            "error": "未配置 ingest token",
            "detail": "KB_INGEST_TOKEN 为空且 %s 不存在" % TOKEN_FILE,
            "hint": "在 /etc/kb/ingest.token 写入 token（600），或设置 KB_INGEST_TOKEN",
        }
    provided = header(headers, "X-KB-Token")
    if not provided or not _same(provided, expected):
        return 401, {"error": "token 无效"}

    parsed = _parse_payload(raw or b"", content_type)
    if isinstance(parsed, tuple):
        return parsed
    if not (parsed.get("html") or parsed.get("url")):
        return 400, {"error": "缺少参数", "detail": "需要 html 或 url 之一"}

    status, body = preview(root, {
        "html": parsed.get("html"),
        "url": parsed.get("url"),
        "source": parsed.get("source"),
    })
    if status != 200:
        return status, body  # 422 的三类失败分类原样透传

    title = (body.get("title") or parsed.get("title") or "").strip() or DEFAULT_TITLE
    status, saved = save(root, {
        "title": title,
        "author": body.get("author") or "",
        "published_at": body.get("published_at") or "",
        "source": body.get("source") or "",
        "markdown": body.get("markdown") or "",
    })
    if status not in (200, 201):
        return status, saved
    return 201, {
        "ok": True,
        "id": saved.get("id"),
        "title": title,
        "images_localized": body.get("images_localized", 0),
    }


def base_url(headers):
    """从 X-Forwarded-Proto + Host 推导，缺省 https://<Host>。"""
    host = header(headers, "Host") or "127.0.0.1"
    proto = (header(headers, "X-Forwarded-Proto") or "https").split(",")[0].strip().lower()
    if proto not in ("http", "https"):
        proto = "https"
    return "%s://%s" % (proto, host)


def bookmarklet_info(headers):
    """GET /api/wechat/bookmarklet-info：本层只认「来自反代」或自带 token 的请求。

    契约 §4.4 说基本认证由 nginx 负责；这里再加一道闸，避免 nginx 未配好时
    把 token 直接吐给公网。带 X-KB-Token 且正确的请求也放行（自证身份）。
    """
    expected = configured_token()
    if not expected:
        # 未配置不是错误（前端每次加载都调一次）：200 + configured:false，让页面安静降级。
        return 200, {
            "configured": False,
            "reason": "未配置 ingest token",
            "hint": "在 /etc/kb/ingest.token 写入 token（600）或设置 KB_INGEST_TOKEN 后重启服务，"
                    "书签才能一键入库",
        }
    provided = header(headers, "X-KB-Token")
    from_proxy = bool(header(headers, "X-Forwarded-Proto")
                      or header(headers, "X-Real-IP")
                      or header(headers, "X-Forwarded-For"))
    if not (from_proxy or (provided and _same(provided, expected))):
        return 401, {
            "error": "需要认证",
            "detail": "该接口由 nginx basic auth 或 X-KB-Token 保护",
            "hint": "经反代访问（带 X-Forwarded-Proto），或带上正确的 X-KB-Token",
        }
    return 200, {"configured": True, "base_url": base_url(headers), "token": expected}
