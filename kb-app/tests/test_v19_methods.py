"""v19 BE-4：POST /api/entries 别名 + 拒绝响应先读掉请求体（keep-alive 不污染）。

缺陷（实测）：POST /api/entries 返回 405 且没有读取请求体，残留 JSON 留在 keep-alive
连接里，下一条请求被解析成 '{json}POST' → HTTP 501 Unsupported method ('{json}POST')。
修复后：① POST /api/entries 与 POST /api/entry 同一 create_entry，201；② 405/404/401
这类「没读 body 就拒绝」的响应发出前先把 body 读完丢弃。

注意：handler 实例是**连接级**的（keep-alive 上复用同一个 Handler），因此 _body_consumed
必须按请求复位（Handler.parse_request）。下面每条 keep-alive 用例都先在同一条连接上
POST /api/login（会读 body），一旦复位缺失，405/404 前的 drain 就被误判「已读」而跳过。
"""

import http.client
import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import api, main as server_main, security, store  # noqa: E402

PASSWORD = "s3cret-pass"
PATCHED = ("SECRET_DIR", "PASSWORD_FILE", "SESSION_SECRET_FILE", "TOTP_SECRET_FILE",
           "TOTP_PENDING_FILE", "TOTP_RECOVERY_FILE", "AI_DISABLED_FILE")


class MethodsCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="kb-v19m-")
        self._saved = {name: getattr(security, name) for name in PATCHED}
        security.SECRET_DIR = self.tmp
        security.PASSWORD_FILE = os.path.join(self.tmp, "app.password")
        security.SESSION_SECRET_FILE = os.path.join(self.tmp, "session.secret")
        security.TOTP_SECRET_FILE = os.path.join(self.tmp, "totp.secret")
        security.TOTP_PENDING_FILE = os.path.join(self.tmp, "totp.pending")
        security.TOTP_RECOVERY_FILE = os.path.join(self.tmp, "totp.recovery")
        security.AI_DISABLED_FILE = os.path.join(self.tmp, "ai.disabled")
        security.LIMITER.reset_all()
        with open(security.SESSION_SECRET_FILE, "wb") as handle:
            handle.write(b"test-session-secret-0123456789abcdef")
        with open(security.PASSWORD_FILE, "w", encoding="utf-8") as handle:
            handle.write(PASSWORD + "\n")
        self._env = dict(os.environ)
        self.vault = os.path.join(self.tmp, "vault")
        os.makedirs(self.vault, exist_ok=True)
        store.ensure_vault(self.vault)
        os.environ["KB_INDEX_PATH"] = os.path.join(self.tmp, "index.db")
        self.server = server_main.build_server("127.0.0.1", 0, self.vault)
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       kwargs={"poll_interval": 0.02})
        self.thread.daemon = True
        self.thread.start()
        self.port = self.server.server_address[1]

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(5)
        for name, value in self._saved.items():
            setattr(security, name, value)
        security.LIMITER.reset_all()
        os.environ.clear()
        os.environ.update(self._env)
        shutil.rmtree(self.tmp, ignore_errors=True)

    # --------------------------------------------------------------- helpers
    def send(self, conn, method, path, body=None, cookie=None):
        headers = {}
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if cookie:
            headers["Cookie"] = cookie
        conn.request(method, path, body=data, headers=headers)
        response = conn.getresponse()
        raw = response.read()
        return response.status, raw, dict((k.lower(), v) for k, v in response.getheaders())

    def request(self, method, path, body=None, cookie=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            status, raw, _headers = self.send(conn, method, path, body, cookie)
            return status, raw
        finally:
            conn.close()

    def login_on(self, conn):
        """在给定连接上登录并返回 cookie 原值（会话必须落在被测连接上）。"""
        status, raw, headers = self.send(conn, "POST", "/api/login", {"password": PASSWORD})
        self.assertEqual(status, 200, raw)
        return headers["set-cookie"].split(";")[0]

    def login_cookie(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            return self.login_on(conn)
        finally:
            conn.close()

    def same_connection(self, steps):
        """同一条 keep-alive 连接：先登录（读 body），再按 steps 顺序请求。

        返回 (状态码列表[含登录, …], 响应体列表[含登录, …])。
        """
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        statuses = []
        raws = []
        try:
            cookie = self.login_on(conn)
            statuses.append(200)
            for method, path, body in steps:
                status, raw, _headers = self.send(conn, method, path, body, cookie)
                statuses.append(status)
                raws.append(raw)
        finally:
            conn.close()
        return statuses, raws


class TestPostEntriesAlias(MethodsCase):
    def test_post_entries_creates_entry_with_id_and_folder(self):
        cookie = self.login_cookie()
        status, raw = self.request("POST", "/api/entries", {
            "type": "runbook", "title": "别名创建", "body": "正文", "folder": "ops"}, cookie)
        self.assertEqual(status, 201, raw)
        payload = json.loads(raw.decode("utf-8"))
        # main 的创建响应额外带 revision（保存冲突检测用），id / folder 契约不变
        self.assertLessEqual({"id", "folder"}, set(payload))
        self.assertTrue(payload["id"])
        self.assertEqual(payload["folder"], "ops")
        path = store.find_path(self.vault, payload["id"])
        self.assertTrue(path and os.path.exists(path))
        meta, entry_body = store.read_entry(path)
        self.assertEqual(meta["title"], "别名创建")
        self.assertEqual(entry_body.strip(), "正文")

    def test_anonymous_post_entries_is_401(self):
        status, raw = self.request("POST", "/api/entries", {"type": "runbook", "title": "匿名"})
        self.assertEqual(status, 401, raw)
        self.assertEqual(json.loads(raw.decode("utf-8"))["error"], "未登录")

    def test_get_entries_without_page_has_only_entries_key(self):
        cookie = self.login_cookie()
        self.assertEqual(self.request("POST", "/api/entries", {
            "type": "runbook", "title": "列表", "body": "x"}, cookie)[0], 201)
        status, raw = self.request("GET", "/api/entries", cookie=cookie)
        self.assertEqual(status, 200, raw)
        payload = json.loads(raw.decode("utf-8"))
        self.assertIn("entries", payload)
        # main 的 offset 分页在同一条响应里附 total / next_offset
        self.assertLessEqual(set(payload), {"entries", "total", "next_offset"})


class TestKeepAliveNotPoisoned(MethodsCase):
    def test_login_then_405_then_health_200_on_same_connection(self):
        """真回归：登录（读了 body）→ POST /api/search（带 body，405）→ GET /api/health。

        复位缺失时 _body_consumed 仍是登录留下的 True，drain 被跳过，第三次请求被解析成
        '{"q": "x"}GET /api/health HTTP/1.1'，状态码变成 400/501，本断言失败。
        """
        statuses, raws = self.same_connection([
            ("POST", "/api/search", {"q": "x"}),
            ("GET", "/api/health", None),
        ])
        self.assertEqual(statuses, [200, 405, 200], [raw[:200] for raw in raws])
        self.assertNotIn(501, statuses)
        joined = b"".join(raws)
        self.assertNotIn(b"Unsupported method", joined)
        self.assertNotIn(b"Bad request syntax", joined)
        self.assertEqual(json.loads(raws[0].decode("utf-8"))["error"], "方法不允许")

    def test_login_then_alias_201_then_health_200_on_same_connection(self):
        statuses, raws = self.same_connection([
            ("POST", "/api/entries", {"type": "runbook", "title": "同连接", "body": "正文"}),
            ("GET", "/api/health", None),
        ])
        self.assertEqual(statuses, [200, 201, 200], [raw[:200] for raw in raws])
        payload = json.loads(raws[0].decode("utf-8"))
        # main 的创建响应额外带 revision（保存冲突检测用），id / folder 契约不变
        self.assertLessEqual({"id", "folder"}, set(payload))

    def test_login_then_404_then_health_200_on_same_connection(self):
        statuses, raws = self.same_connection([
            ("POST", "/api/nope", {"q": "任意", "pad": "x" * 64}),
            ("GET", "/api/health", None),
        ])
        self.assertEqual(statuses, [200, 404, 200], [raw[:200] for raw in raws])
        self.assertNotIn(501, statuses)

    def test_declared_oversized_body_413_closes_connection(self):
        """超上限的 body 无法丢弃：413 后必须断连，残留字节不能进入下一个请求。"""
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            cookie = self.login_on(conn)
        finally:
            conn.close()
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=10)
        try:
            head = ("POST /api/entries HTTP/1.1\r\nHost: 127.0.0.1\r\nCookie: %s\r\n"
                    "Content-Type: application/json\r\nContent-Length: 20000000\r\n\r\n" % cookie)
            sock.sendall(head.encode("ascii"))
            data = b""
            closed = False
            while True:
                try:
                    chunk = sock.recv(65536)
                except socket.timeout:
                    break
                except ConnectionResetError:
                    closed = True
                    break
                if not chunk:
                    closed = True
                    break
                data += chunk
        finally:
            sock.close()
        self.assertIn(b" 413 ", data.split(b"\r\n")[0] or b"?", data[:200])
        self.assertTrue(closed, "413 之后连接必须关闭，实测仍在等待更多请求")


if __name__ == "__main__":
    unittest.main()
