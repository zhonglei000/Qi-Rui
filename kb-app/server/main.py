#!/usr/bin/env python3
"""ops-kb 入口：ThreadingHTTPServer（最多 4 线程）+ 路由 + 静态文件。

用法：python3 server/main.py --port 8481 --host 127.0.0.1
vault 根只从环境变量 KB_VAULT 读（缺省 /srv/kb-vault）。
"""

import re
import argparse
import hashlib
import hmac
import json
import os
import signal
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from server import api  # noqa: E402
from server import security  # noqa: E402
from server import store  # noqa: E402
from server.version import current_version  # noqa: E402
RESUME_RE = re.compile(r"^/api/batch/([^/]+)/resume$")
BATCH_RE = re.compile(r"^/api/batch/([^/]+)$")

REFORMAT_RE = re.compile(r"^/api/reformat/([^/]+)$")

STATIC_DIR = os.path.join(BASE_DIR, "static")
MAX_BODY_BYTES = api.MAX_BODY_BYTES
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".webmanifest": "application/manifest+json; charset=utf-8",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".txt": "text/plain; charset=utf-8",
    ".map": "application/json; charset=utf-8",
}


def log(message):
    sys.stderr.write("%s\n" % message)
    sys.stderr.flush()


class BodyTooLarge(Exception):
    pass


KB_SESSION_COOKIE = "kb_session"
KB_SESSION_MAX_AGE = 30 * 86400
# 认证相关路径集中在 server/security.py（测试 monkeypatch 那里即可）；
# 这两个别名只为兼容旧引用保留，读写一律走 security。
KB_PASSWORD_FILE = security.PASSWORD_FILE
KB_SECRET_FILE = security.SESSION_SECRET_FILE


def _kb_secret():
    return security.session_secret()


def _kb_password():
    return security.read_password()


def _kb_sign(ts):
    return hmac.new(_kb_secret(), ts.encode(), hashlib.sha256).hexdigest()


def _kb_make_cookie():
    ts = str(int(time.time()))
    return "%s.%s" % (ts, _kb_sign(ts))


def _kb_cookie_ok(value):
    if not value or "." not in value:
        return False
    ts, sig = value.rsplit(".", 1)
    if not ts.isdigit():
        return False
    if not hmac.compare_digest(_kb_sign(ts).encode("utf-8"), sig.encode("utf-8")):
        return False
    return (time.time() - int(ts)) < KB_SESSION_MAX_AGE


def _kb_needs_auth(path):
    if path in ("/login", "/api/login"):
        return False
    if path.startswith("/static/"):
        return False
    if path == "/favicon.ico":
        return False
    # 书签跨域入库：没有会话 cookie，改用 X-KB-Token 在 wechat/ingest 内鉴权
    if path == "/api/wechat/ingest":
        return False
    return True


class Handler(BaseHTTPRequestHandler):
    server_version = "ops-kb/0.1"
    protocol_version = "HTTP/1.1"
    # 契约 §4.22：半截请求（声明了 Content-Length 却不发 body）不得无限期占住 worker
    timeout = 30
    vault = None

    def parse_request(self):
        # 契约 §4.22：keep-alive 连接复用同一个 handler 实例，请求级状态必须按请求复位，
        # 否则上一个请求读过的 body 会让 _discard_body 误判「已读」而跳过 drain。
        self._body_consumed = False
        return BaseHTTPRequestHandler.parse_request(self)

    # ------------------------------------------------------------ 基础工具

    def log_message(self, fmt, *args):  # 契约：日志不刷屏
        return

    def _send(self, status, payload, ctype="application/json; charset=utf-8", extra_headers=None,
              cache="no-store"):
        if isinstance(payload, (dict, list)):
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        elif isinstance(payload, str):
            raw = payload.encode("utf-8")
        else:
            raw = payload
        try:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", cache)
            for name, value in (extra_headers or ()):
                self.send_header(name, value)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(raw)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, result):
        status, payload = result
        if status >= 500:
            detail = payload.get("detail") or payload.get("error") if isinstance(payload, dict) else payload
            log("ERROR %s %s -> %d %s" % (self.command, self.path, status, detail))
        self._send(status, payload)

    # 契约 §4.22：这些状态码是在「读完请求体之前」就拒绝的，发响应前必须先丢弃 body，
    # 否则残留 body 会污染同一 keep-alive 连接上的下一个请求（实测下一条请求行被
    # 解析成 '{json}POST' → HTTP 501 Unsupported method）。
    DRAIN_STATUSES = (401, 404, 405)

    def _fail(self, status, message, detail="", field=None):
        if status in self.DRAIN_STATUSES:
            self._discard_body()
        self._json(api.err(status, message, detail, field))

    def _read_body(self, limit=None):
        limit = limit or MAX_BODY_BYTES
        self._body_consumed = True
        raw_len = self.headers.get("Content-Length")
        if not raw_len:
            return b""
        try:
            length = int(raw_len)
        except ValueError:
            raise BodyTooLarge("Content-Length 非法")
        if length < 0:
            raise BodyTooLarge("Content-Length 非法")
        if length > limit:
            raise BodyTooLarge("请求体超过 %d 字节上限" % limit)
        return self.rfile.read(length)

    def _discard_body(self, limit=None):
        """读完并丢弃请求体（§4.22）：拒绝响应前调用，保证 keep-alive 连接未被残留 body 污染。"""
        if getattr(self, "_body_consumed", False):
            return
        self._body_consumed = True
        limit = limit or MAX_BODY_BYTES
        if "chunked" in (self.headers.get("Transfer-Encoding") or "").lower():
            return self._discard_chunked(limit)
        raw_len = self.headers.get("Content-Length")
        if not raw_len:
            return
        try:
            length = int(raw_len)
        except ValueError:
            self.close_connection = True
            return
        if length <= 0:
            return
        if length > limit:
            # 超过上限无法安全丢弃：直接断连（不读——不为一包永不发完的字节占住 worker 30s）
            self.close_connection = True
            return
        self.rfile.read(length)

    def _discard_chunked(self, limit):
        total = 0
        try:
            while True:
                line = self.rfile.readline(64)
                if not line:
                    return
                size = int(line.split(b";")[0].strip() or b"0", 16)
                if size <= 0:
                    while True:  # trailer：读到空行为止
                        if self.rfile.readline(1024) in (b"", b"\r\n", b"\n"):
                            return
                total += size
                if total > limit:
                    self.close_connection = True
                    return
                self.rfile.read(size)
                self.rfile.read(2)  # chunk 尾随 CRLF
        except (ValueError, OSError):
            self.close_connection = True

    def _json_body(self):
        raw = self._read_body()
        if not raw:
            return {}
        try:
            value = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise ValueError("请求体不是合法 JSON: %s" % exc)
        return value

    def _route(self):
        parts = urlsplit(self.path)
        path = unquote(parts.path or "/")
        if len(path) > 1 and path.endswith("/"):
            path = path.rstrip("/") or "/"
        params = {k: v[-1] for k, v in parse_qs(parts.query, keep_blank_values=True).items()}
        return path, params

    # -------------------------------------------------------------- 方法

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/login":
            return self._serve_static("/static/login.html")
        if _kb_needs_auth(path) and not _kb_cookie_ok(self._kb_cookie()):
            if path.startswith("/api/"):
                return self._fail(401, "未登录")
            self.send_response(302)
            self.send_header("Location", "/login")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        return self._kb_get()

    def _kb_cookie(self):
        raw = self.headers.get("Cookie") or ""
        for part in raw.split(";"):
            name, _, val = part.strip().partition("=")
            if name == KB_SESSION_COOKIE:
                return val
        return ""

    # ------------------------------------------------------------ 认证
    def _client_ip(self):
        peer = self.client_address[0] if self.client_address else ""
        return security.client_ip(peer, self.headers.get("X-Forwarded-For"))

    def _auth_log(self, result, ip):
        """契约：认证日志只记 IP + 结果，不记请求体、不记密码/验证码。"""
        log("AUTH %s ip=%s result=%s" % (self.command, ip, result))

    def _session_cookie(self, value=None, max_age=None):
        token = _kb_make_cookie() if value is None else value
        return "; ".join([
            "%s=%s" % (KB_SESSION_COOKIE, token),
            "Path=/",
            "HttpOnly",
            "Secure",
            "SameSite=Lax",
            "Max-Age=%d" % (KB_SESSION_MAX_AGE if max_age is None else max_age),
        ])

    def _too_many(self, retry):
        self._send(429, {"error": "尝试过于频繁", "retry_after": retry},
                   extra_headers=[("Retry-After", str(retry))])

    def _kb_login(self):
        ip = self._client_ip()
        allowed, retry = security.LIMITER.check(ip)
        if not allowed:
            self._auth_log("blocked retry=%ds" % retry, ip)
            return self._too_many(retry)
        try:
            payload = self._json_body()
        except BodyTooLarge as exc:
            return self._fail(413, "请求体过大", str(exc))
        except ValueError as exc:
            return self._fail(400, "请求体非法", str(exc))
        if not isinstance(payload, dict):
            return self._fail(400, "请求体非法", "需要 JSON 对象")
        given = str(payload.get("password") or "")
        code = str(payload.get("code") or "")
        if not security.check_password(given):
            security.LIMITER.record_failure(ip)
            self._auth_log("bad-password", ip)
            return self._fail(401, "密码不正确")
        if security.totp_enabled() and not security.verify_second_factor(code):
            security.LIMITER.record_failure(ip)
            self._auth_log("bad-code", ip)
            return self._fail(401, "验证码不正确")
        security.LIMITER.reset(ip)
        self._auth_log("ok", ip)
        return self._send(200, {"ok": True, "totp": security.totp_enabled()},
                          extra_headers=[("Set-Cookie", self._session_cookie())])

    def _kb_logout(self):
        ip = self._client_ip()
        self._auth_log("logout", ip)
        return self._send(200, {"ok": True},
                          extra_headers=[("Set-Cookie", self._session_cookie(value="", max_age=0))])

    def _api_totp_setup(self):
        secret, codes = security.setup_totp()
        self._auth_log("totp-setup", self._client_ip())
        return self._json((200, {
            "secret": secret,
            "otpauth": security.otpauth_url(secret),
            "recovery_codes": codes,
        }))

    def _api_totp_enable(self, payload):
        if not isinstance(payload, dict):
            return self._fail(400, "请求体非法", "需要 JSON 对象")
        code = str(payload.get("code") or "")
        secret = security.load_pending_secret()
        if not secret:
            if security.totp_enabled():
                return self._fail(409, "TOTP 已启用", "轮换密钥请重新调用 setup")
            return self._fail(400, "尚未初始化", "请先调用 /api/totp/setup")
        if not security.verify_totp(secret, code):
            self._auth_log("totp-enable-bad-code", self._client_ip())
            return self._fail(401, "验证码不正确")
        security.promote_pending_secret()
        self._auth_log("totp-enabled", self._client_ip())
        return self._json((200, {"ok": True, "enabled": True}))

    def _api_totp_disable(self, payload):
        if not isinstance(payload, dict):
            return self._fail(400, "请求体非法", "需要 JSON 对象")
        if not security.check_password(str(payload.get("password") or "")):
            self._auth_log("totp-disable-bad-password", self._client_ip())
            return self._fail(401, "密码不正确")
        security.disable_totp()
        self._auth_log("totp-disabled", self._client_ip())
        return self._json((200, {"ok": True, "enabled": False}))

    def _api_admin_ai_enabled(self, payload):
        enabled = payload.get("enabled") if isinstance(payload, dict) else None
        if not isinstance(enabled, bool):
            return self._fail(400, "参数非法", "enabled 必须是布尔值", "enabled")
        security.set_ai_enabled(enabled)
        self._auth_log("ai-enabled=%s" % ("true" if enabled else "false"), self._client_ip())
        return self._json((200, {"ok": True, "enabled": enabled}))

    def _kb_get(self):
        self._dispatch("GET")

    def do_HEAD(self):
        # HEAD 与 GET 同一套鉴权判定（未登录 401）；豁免路径行为随 do_GET 不变。
        return self.do_GET()

    def do_POST(self):
        path = urlsplit(self.path).path
        if path == "/api/login":
            return self._kb_login()
        if _kb_needs_auth(path) and not _kb_cookie_ok(self._kb_cookie()):
            return self._fail(401, "未登录")
        if path == "/api/logout":
            return self._kb_logout()
        return self._kb_post()

    def _kb_post(self):
        self._dispatch("POST")

    def do_PUT(self):
        self._dispatch("PUT")

    def do_DELETE(self):
        self._dispatch("DELETE")

    def do_PATCH(self):
        self._dispatch("PATCH")

    def do_OPTIONS(self):
        self._dispatch("OPTIONS")

    def _dispatch(self, method):
        # 契约 §2：所有方法共用同一套鉴权判定。此前只有 GET/HEAD/POST 各自检查 cookie，
        # PUT/DELETE/PATCH/OPTIONS 直接进 _handle，等于匿名可改可删。
        path = urlsplit(self.path).path
        if _kb_needs_auth(path) and not _kb_cookie_ok(self._kb_cookie()):
            if path.startswith("/api/"):
                return self._fail(401, "未登录")
            self.send_response(302)
            self.send_header("Location", "/login")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        try:
            self._handle(method)
        except BodyTooLarge as exc:
            # 契约 §4.22：超上限的 body 无法安全丢弃，宁可断连也不让残留字节污染下一个请求
            self.close_connection = True
            self._fail(413, "请求体过大", str(exc))
        except ValueError as exc:
            self._fail(400, "请求体非法", str(exc))
        except Exception as exc:  # 兜底：不得让进程崩
            log("ERROR %s %s -> %s: %s" % (method, self.path, type(exc).__name__, exc))
            log(traceback.format_exc(limit=3).rstrip())
            self._fail(500, "服务端内部错误", "%s: %s" % (type(exc).__name__, exc))

    def _handle(self, method):
        path, params = self._route()
        root = self.vault or store.vault_root()

        if path.startswith("/api/"):
            return self._handle_api(method, path, params, root)
        if path.startswith(api.ASSET_ROUTE):
            if method not in ("GET", "HEAD"):
                return self._fail(405, "方法不允许", path)
            return self._serve_asset(root, path)
        if method in ("GET", "HEAD"):
            return self._serve_static(path)
        return self._fail(405, "方法不允许", "%s %s" % (method, path))

    # ---------------------------------------------------------------- /api

    def _handle_api(self, method, path, params, root):
        if path == "/api/health":
            if method not in ("GET", "HEAD"):
                return self._fail(405, "方法不允许", path)
            return self._json(api.health(root))

        if path == "/api/totp/status":
            if method not in ("GET", "HEAD"):
                return self._fail(405, "方法不允许", path)
            return self._json((200, security.totp_status()))

        if path == "/api/totp/setup":
            if method != "POST":
                return self._fail(405, "方法不允许", path)
            return self._api_totp_setup()

        if path == "/api/totp/enable":
            if method != "POST":
                return self._fail(405, "方法不允许", path)
            return self._api_totp_enable(self._json_body())

        if path == "/api/totp/disable":
            if method != "POST":
                return self._fail(405, "方法不允许", path)
            return self._api_totp_disable(self._json_body())

        if path == "/api/admin/ai-enabled":
            if method != "POST":
                return self._fail(405, "方法不允许", path)
            return self._api_admin_ai_enabled(self._json_body())

        if path == "/api/folder":
            if method == "POST":
                return self._json(api.create_folder(root, self._json_body()))
            if method == "DELETE":
                return self._json(api.delete_folder(root, params))
            if method == "PUT":
                return self._json(api.rename_folder(root, self._json_body()))
            return self._fail(405, "方法不允许", path)

        if path == "/api/folders":
            if method not in ("GET", "HEAD"):
                return self._fail(405, "方法不允许", path)
            return self._json(api.folders(root, params))

        if path == "/api/entries":
            if method == "POST":
                # 契约 §4.22：POST /api/entries 是 POST /api/entry 的别名，同一 create_entry
                return self._json(api.create_entry(root, self._json_body()))
            if method not in ("GET", "HEAD"):
                return self._fail(405, "方法不允许", path)
            return self._json(api.entries(root, params))

        if path == "/api/tags":
            if method in ("GET", "HEAD"):
                return self._json(api.tags(root))
            if method == "PUT":
                return self._json(api.rename_tag(root, self._json_body()))
            if method == "PATCH":
                return self._json(api.set_tag_active(root, self._json_body()))
            return self._fail(405, "方法不允许", path)

        if path == "/api/components":
            if method not in ("GET", "HEAD"):
                return self._fail(405, "方法不允许", path)
            return self._json(api.components(root))

        if path == "/api/components/tag-candidates":
            if method not in ("GET", "HEAD"):
                return self._fail(405, "方法不允许", path)
            return self._json(api.tag_candidates(root))

        if path == "/api/components/from-tags":
            if method != "POST":
                return self._fail(405, "方法不允许", path)
            return self._json(api.from_tags(root, self._json_body()))

        if path == "/api/entry":
            if method != "POST":
                return self._fail(405, "方法不允许", path)
            return self._json(api.create_entry(root, self._json_body()))

        if path.startswith("/api/entry/") and "/" in path[len("/api/entry/"):]:
            rest = path[len("/api/entry/"):]
            if rest.endswith("/review"):
                if method != "POST":
                    return self._fail(405, "方法不允许", path)
                return self._json(api.review_runbook(root, rest[:-len("/review")], self._json_body()))
            if rest.endswith("/task"):
                if method != "PATCH":
                    return self._fail(405, "方法不允许", path)
                return self._json(api.set_task_done(root, rest[:-len("/task")], self._json_body()))
            if rest.endswith("/aggregate"):
                if method not in ("GET", "HEAD"):
                    return self._fail(405, "方法不允许", path)
                entry_id = rest[:-len("/aggregate")]
                if not entry_id or "/" in entry_id:
                    return self._fail(404, "条目不存在", path)
                return self._json(api.entry_aggregate(root, entry_id))
            if rest.endswith("/chain"):
                if method not in ("GET", "HEAD"):
                    return self._fail(405, "方法不允许", path)
                entry_id = rest[:-len("/chain")]
                if not entry_id or "/" in entry_id:
                    return self._fail(404, "条目不存在", path)
                return self._json(api.entry_chain(root, entry_id))
            if rest.endswith("/verify"):
                if method != "POST":
                    return self._fail(405, "方法不允许", path)
                entry_id = rest[:-len("/verify")]
                if not entry_id or "/" in entry_id:
                    return self._fail(404, "条目不存在", path)
                return self._json(api.verify_entry(root, entry_id, self._json_body()))
            if rest.endswith("/history"):
                if method not in ("GET", "HEAD"):
                    return self._fail(405, "方法不允许", path)
                return self._json(api.entry_history(root, rest[:-len("/history")]))
            if "/history/" in rest:
                if method not in ("GET", "HEAD"):
                    return self._fail(405, "方法不允许", path)
                entry_id, _, ts = rest.partition("/history/")
                return self._json(api.entry_history_version(root, entry_id, ts))
            if rest.endswith("/revert"):
                if method != "POST":
                    return self._fail(405, "方法不允许", path)
                return self._json(api.entry_revert(root, rest[:-len("/revert")],
                                                   self._json_body()))
            if rest.endswith("/export"):
                if method not in ("GET", "HEAD"):
                    return self._fail(405, "方法不允许", path)
                return self._send_download(*api.entry_export(
                    root, rest[:-len("/export")], params.get("format")))
            if rest.endswith("/diff"):
                if method not in ("GET", "HEAD"):
                    return self._fail(405, "方法不允许", path)
                return self._json(api.entry_diff(root, rest[:-len("/diff")], params))
            if rest.endswith("/links"):
                if method not in ("GET", "HEAD"):
                    return self._fail(405, "方法不允许", path)
                return self._json(api.entry_links(root, rest[:-len("/links")]))
            if rest.endswith("/graph"):
                if method not in ("GET", "HEAD"):
                    return self._fail(405, "方法不允许", path)
                return self._json(api.entry_graph(root, rest[:-len("/graph")]))
            return self._fail(404, "路径不存在", path)

        if path == "/api/todos":
            if method not in ("GET", "HEAD"):
                return self._fail(405, "方法不允许", path)
            return self._json(api.todos(root))

        if path == "/api/audit":
            if method not in ("GET", "HEAD"):
                return self._fail(405, "方法不允许", path)
            return self._json(api.audit_report(root, params))

        if path == "/api/activity":
            if method not in ("GET", "HEAD"):
                return self._fail(405, "方法不允许", path)
            return self._json(api.activity_report(root, params))

        if path == "/api/export/archive":
            if method not in ("GET", "HEAD"):
                return self._fail(405, "方法不允许", path)
            return self._send_download(*api.export_archive(root))

        if path == "/api/templates":
            if method not in ("GET", "HEAD"):
                return self._fail(405, "方法不允许", path)
            return self._json(api.templates(root))

        if path.startswith("/api/templates/") and path.endswith("/instantiate"):
            if method != "POST":
                return self._fail(405, "方法不允许", path)
            name = path[len("/api/templates/"):-len("/instantiate")]
            if not name or "/" in name:
                return self._fail(400, "模板名只允许 [a-z0-9-]+", name)
            return self._json(api.instantiate_template(root, name, self._json_body()))

        if path == "/api/trash":
            if method not in ("GET", "HEAD"):
                return self._fail(405, "方法不允许", path)
            return self._json(api.trash_list(root))

        if path == "/api/trash/restore":
            if method != "POST":
                return self._fail(405, "方法不允许", path)
            return self._json(api.trash_restore(root, self._json_body()))

        if path == "/api/trash/purge":
            if method != "POST":
                return self._fail(405, "方法不允许", path)
            return self._json(api.trash_purge(root, self._json_body()))

        if path.startswith("/api/entry/"):
            entry_id = path[len("/api/entry/"):]
            if not entry_id or "/" in entry_id:
                return self._fail(404, "条目不存在", path)
            if method in ("GET", "HEAD"):
                return self._json(api.get_entry(root, entry_id))
            if method == "PUT":
                payload = self._json_body()
                if isinstance(payload, dict) and payload.get("body") is not None and "revision" not in payload:
                    return self._fail(428, "保存正文需要笔记版本，请刷新或重新读取笔记", "", "revision")
                return self._json(api.update_entry(root, entry_id, payload))
            if method == "DELETE":
                return self._json(api.delete_entry(root, entry_id))
            return self._fail(405, "方法不允许", path)

        if path == "/api/parse":
            if method != "POST":
                return self._fail(405, "方法不允许", path)
            return self._json(api.parse_text(self._json_body()))

        if path == "/api/import":
            if method != "POST":
                return self._fail(405, "方法不允许", path)
            return self._json(api.import_incident(root, self._json_body()))

        if path == "/api/upload":
            if method != "POST":
                return self._fail(405, "方法不允许", path)
            raw = self._read_body()
            return self._json(api.upload(root, raw, self.headers.get("Content-Type")))

        reformat_match = REFORMAT_RE.match(path)
        if reformat_match:
            if method != "POST":
                return self._fail(405, "方法不允许", path)
            return self._json(api.reformat_entry(root, reformat_match.group(1), self._json_body()))

        if path == "/api/import/html":
            if method != "POST":
                return self._fail(405, "方法不允许", path)
            return self._json(api.import_html(root, self._json_body()))

        if path == "/api/import/file":
            if method != "POST":
                return self._fail(405, "方法不允许", path)
            try:
                raw = self._read_body(api.FILE_IMPORT_MAX_BYTES)
            except BodyTooLarge:
                self.close_connection = True
                return self._json((413, {"error": "文件过大", "detail": "上限 %s" % api.FILE_IMPORT_MAX_LABEL}))
            return self._json(api.import_file(root, raw, params.get("name", ""),
                                              save=params.get("dry") != "1"))

        if path == "/api/batch":
            if method != "POST":
                return self._fail(405, "方法不允许", path)
            return self._json(api.batch_import(root, self._json_body()))

        resume_match = RESUME_RE.match(path)
        if resume_match:
            if method != "POST":
                return self._fail(405, "方法不允许", path)
            return self._json(api.batch_resume(root, resume_match.group(1)))

        batch_match = BATCH_RE.match(path)
        if batch_match:
            if method not in ("GET", "HEAD"):
                return self._fail(405, "方法不允许", path)
            return self._json(api.batch_status(root, batch_match.group(1)))

        if path == "/api/ingest/text":
            if method != "POST":
                return self._fail(405, "方法不允许", path)
            try:
                raw = self._read_body(api.INGEST_TEXT_MAX_BYTES)
            except BodyTooLarge:
                self.close_connection = True
                return self._json((413, {"error": "内容过大", "detail": "上限 8MB"}))
            payload = json.loads(raw.decode("utf-8")) if raw else {}
            return self._json(api.ingest_text(root, payload, raw_size=len(raw)))

        if path == "/api/search":
            if method not in ("GET", "HEAD"):
                return self._fail(405, "方法不允许", path)
            return self._json(api.search_entries(root, params))

        if path == "/api/reindex":
            if method != "POST":
                return self._fail(405, "方法不允许", path)
            return self._json(api.reindex_entries(root))

        if path == "/api/ai/status":
            if method not in ("GET", "HEAD"):
                return self._fail(405, "方法不允许", path)
            return self._json(api.ai_status(root))

        if path == "/api/ai/summarize":
            if method != "POST":
                return self._fail(405, "方法不允许", path)
            return self._json(api.ai_summarize(root, self._json_body()))

        if path == "/api/ai/incident-draft":
            if method != "POST":
                return self._fail(405, "方法不允许", path)
            return self._json(api.ai_incident_draft(root, self._json_body()))

        if path == "/api/ai/citation-versions":
            if method != "POST":
                return self._fail(405, "方法不允许", path)
            return self._json(api.ai_citation_versions(root, self._json_body()))

        if path == "/api/ai/ask":
            if method != "POST":
                return self._fail(405, "方法不允许", path)
            return self._json(api.ai_ask(root, self._json_body()))

        if path == "/api/wechat/preview":
            if method != "POST":
                return self._fail(405, "方法不允许", path)
            return self._json(api.wechat_preview(root, self._json_body()))

        if path == "/api/wechat/save":
            if method != "POST":
                return self._fail(405, "方法不允许", path)
            return self._json(api.wechat_save(root, self._json_body()))

        if path == "/api/wechat/ingest":
            if method == "OPTIONS":
                return self._ingest_preflight()
            if method != "POST":
                return self._fail(405, "方法不允许", path)
            return self._handle_ingest(root)

        if path == "/api/wechat/bookmarklet-info":
            if method not in ("GET", "HEAD"):
                return self._fail(405, "方法不允许", path)
            return self._json(api.wechat_bookmarklet_info(root, self.headers))

        return self._fail(404, "接口不存在", path)

    # ------------------------------------------------------------- ingest

    def _send_download(self, status, payload):
        """文件下载：payload 含 data/content_type/headers 时直接发字节流。"""
        if status == 200 and isinstance(payload, dict) and "data" in payload:
            return self._send(status, payload["data"],
                              ctype=payload.get("content_type", "application/octet-stream"),
                              extra_headers=payload.get("headers"))
        return self._json((status, payload))

    def _send_ingest(self, status, payload):
        """契约 §4.4：ingest 响应也带 CORS（nginx 再加一层，双保险）。"""
        self._send(status, payload, extra_headers=api.INGEST_CORS_HEADERS)

    def _ingest_preflight(self):
        try:
            self.send_response(204)
            for name, value in api.INGEST_CORS_HEADERS:
                self.send_header(name, value)
            self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "X-KB-Token, Content-Type")
            self.send_header("Access-Control-Max-Age", "86400")
            self.send_header("Content-Length", "0")
            self.end_headers()
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _handle_ingest(self, root):
        limit = api.INGEST_MAX_BODY_BYTES
        raw_len = self.headers.get("Content-Length") or ""
        try:
            declared = int(raw_len) if raw_len else 0
        except ValueError:
            declared = 0
        if declared > limit:
            self.close_connection = True
            return self._send_ingest(413, {"error": "请求体过大", "detail": "上限 16MB"})
        try:
            raw = self._read_body(limit)
        except BodyTooLarge:
            self.close_connection = True
            return self._send_ingest(413, {"error": "请求体过大", "detail": "上限 16MB"})
        return self._send_ingest(*api.wechat_ingest(
            root, raw, self.headers.get("Content-Type"), self.headers))

    # --------------------------------------------------------------- 附件

    def _serve_asset(self, root, path):
        """契约 §4.3：只读附件，8KB 流式发送，不整读进内存。"""
        status, payload = api.resolve_asset(root, path)
        if status != 200:
            return self._json((status, payload))
        handle = None
        try:
            handle = open(payload["path"], "rb")
        except OSError as exc:
            return self._fail(404, "附件不存在", "%s: %s" % (type(exc).__name__, exc))
        try:
            self.send_response(200)
            self.send_header("Content-Type", payload["content_type"])
            self.send_header("Content-Length", str(payload["size"]))
            self.send_header("Cache-Control", "public, max-age=86400")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if self.command == "HEAD":
                return
            while True:
                chunk = handle.read(api.ASSET_CHUNK_BYTES)
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    break
        finally:
            handle.close()

    # ------------------------------------------------------------- 静态文件

    def _serve_static(self, path):
        if path == "/":
            rel = "index.html"
        elif path.startswith("/static/"):
            rel = path[len("/static/"):]
        else:
            return self._fail(404, "路径不存在", path)

        target = os.path.realpath(os.path.join(STATIC_DIR, rel))
        static_root = os.path.realpath(STATIC_DIR)
        if not (target == static_root or target.startswith(static_root + os.sep)):
            return self._fail(404, "路径不存在", path)
        if not os.path.isfile(target):
            return self._fail(404, "静态文件不存在", path)

        ext = os.path.splitext(target)[1].lower()
        ctype = CONTENT_TYPES.get(ext, "application/octet-stream")
        # /static/ 已由 nginx 直出，这里只剩 index.html / login.html 这类入口页：
        # 用 mtime+size 做 ETag，命中就 304；no-cache 保证浏览器每次回来验一次，改了立刻生效。
        try:
            stat = os.stat(target)
        except OSError as exc:
            return self._fail(500, "读取静态文件失败", str(exc))
        etag = '"%x-%x"' % (int(stat.st_mtime), stat.st_size)
        inm = self.headers.get("If-None-Match") or ""
        if etag in [part.strip() for part in inm.split(",")]:
            try:
                self.send_response(304)
                self.send_header("ETag", etag)
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
            except (BrokenPipeError, ConnectionResetError):
                pass
            return
        try:
            with open(target, "rb") as handle:
                raw = handle.read()
        except OSError as exc:
            return self._fail(500, "读取静态文件失败", str(exc))
        return self._send(200, raw, ctype, extra_headers=[("ETag", etag)], cache="no-cache")


class BoundedServer(ThreadingHTTPServer):
    """最多 max_workers 个并发请求线程（契约 §8）。"""

    # Let graceful shutdown wait for active requests before the vault is snapshotted.
    daemon_threads = False
    allow_reuse_address = True

    def __init__(self, address, handler, max_workers=4):
        self.max_workers = max_workers
        self._slots = threading.BoundedSemaphore(max_workers)
        ThreadingHTTPServer.__init__(self, address, handler)

    def process_request(self, request, client_address):
        self._slots.acquire()
        try:
            ThreadingHTTPServer.process_request(self, request, client_address)
        except BaseException:
            self._slots.release()
            raise

    def shutdown_request(self, request):
        try:
            ThreadingHTTPServer.shutdown_request(self, request)
        finally:
            self._slots.release()


def build_server(host, port, vault, max_workers=4):
    Handler.vault = vault
    Handler.server_version = "Qi-Rui/" + current_version()
    return BoundedServer((host, port), Handler, max_workers=max_workers)


def main(argv=None):
    parser = argparse.ArgumentParser(description="ops-kb 个人运维知识库服务")
    parser.add_argument("--host", default=os.environ.get("KB_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("KB_PORT", "8481")))
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--check-config", action="store_true", help="只检查启动配置，不启动 HTTP 服务")
    args = parser.parse_args(argv)

    # Load the version shipped beside this source tree unless explicitly overridden.
    os.environ.setdefault("KB_VERSION", current_version())

    problems = security.validate_startup_configuration()
    if problems:
        for problem in problems:
            log("FATAL startup preflight: %s" % problem)
        return 1
    if args.check_config:
        log("startup preflight: ok")
        return 0

    vault = store.vault_root()
    try:
        store.ensure_vault(vault)
    except OSError as exc:
        log("WARN vault 不可写，转为只读模式: %s" % exc)

    server = build_server(args.host, args.port, vault, max(1, min(4, args.workers)))
    version = current_version()
    log("ops-kb %s listening on http://%s:%d vault=%s workers=%d"
        % (version, args.host, args.port, vault, server.max_workers))

    def shutdown_handler(signum, _frame):
        log("shutdown signal %s; draining active requests" % signum)
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, shutdown_handler)
    signal.signal(signal.SIGINT, shutdown_handler)
    try:
        server.serve_forever(poll_interval=0.2)
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
