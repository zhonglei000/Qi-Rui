"""所有 HTTP 方法共用 sitemap 鉴权：PUT/DELETE/PATCH 不得匿名通过。

缺陷（实测）：do_PUT/do_DELETE/do_PATCH/do_OPTIONS 直接把请求交给 _dispatch("PUT")，
只有 do_GET/do_HEAD/do_POST 各自检查 cookie —— 未登录 PUT 已存在条目返回 200 并落盘，
DELETE 亦然（生产同样暴露）。
修复后：_dispatch 先判 _kb_needs_auth + cookie，未登录一律 401/302，且文件字节不变。
"""

import hashlib
import http.client
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import api, main as server_main, security, store  # noqa: E402

PASSWORD = "s3cret-pass"
PATCHED = ("SECRET_DIR", "PASSWORD_FILE", "SESSION_SECRET_FILE", "TOTP_SECRET_FILE",
           "TOTP_PENDING_FILE", "TOTP_RECOVERY_FILE", "AI_DISABLED_FILE")


def md5(path):
    with open(path, "rb") as handle:
        return hashlib.md5(handle.read()).hexdigest()


class AuthMethodsCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="kb-authm-")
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
        status, payload = api.create_entry(self.vault, {
            "type": "runbook", "title": "重启 nginx", "body": "正文", "status": "verified"})
        self.assertEqual(status, 201, payload)
        self.entry_id = payload["id"]
        self.entry_path = store.find_path(self.vault, self.entry_id)
        self.assertTrue(self.entry_path)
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
    def request(self, method, path, body=None, cookie=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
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
            parsed = json.loads(raw.decode("utf-8")) if raw[:1] in (b"{", b"[") else None
            return {"status": response.status, "headers": dict(
                (k.lower(), v) for k, v in response.getheaders()), "raw": raw, "json": parsed}
        finally:
            conn.close()

    def login_cookie(self):
        response = self.request("POST", "/api/login", {"password": PASSWORD})
        self.assertEqual(response["status"], 200, response["raw"])
        return response["headers"]["set-cookie"].split(";")[0]


class TestAnonMutatingCallsRejected(AuthMethodsCase):
    def test_put_without_cookie_is_401_and_file_unchanged(self):
        before = md5(self.entry_path)
        status_before = store.read_entry(self.entry_path)[0].get("status")
        response = self.request("PUT", "/api/entry/" + self.entry_id,
                                {"meta": {"status": "deprecated"}})
        self.assertEqual(response["status"], 401, response["raw"])
        self.assertEqual(md5(self.entry_path), before)
        self.assertEqual(store.read_entry(self.entry_path)[0].get("status"), status_before)

    def test_delete_without_cookie_is_401_and_file_kept(self):
        before = md5(self.entry_path)
        response = self.request("DELETE", "/api/entry/" + self.entry_id)
        self.assertEqual(response["status"], 401, response["raw"])
        self.assertTrue(os.path.exists(self.entry_path))
        self.assertEqual(md5(self.entry_path), before)

    def test_patch_without_cookie_is_401(self):
        response = self.request("PATCH", "/api/entry/" + self.entry_id, {"meta": {"status": "draft"}})
        self.assertEqual(response["status"], 401, response["raw"])

    def test_get_and_head_still_401(self):
        self.assertEqual(self.request("GET", "/api/entries")["status"], 401)
        self.assertEqual(self.request("HEAD", "/api/entries")["status"], 401)


class TestPublicPathsStillOpen(AuthMethodsCase):
    def test_login_page_and_login_api_open(self):
        self.assertEqual(self.request("GET", "/login")["status"], 200)
        self.assertEqual(self.request("POST", "/api/login", {"password": PASSWORD})["status"], 200)
        self.assertEqual(self.request("GET", "/static/app.js")["status"], 200)

    def test_wechat_ingest_preflight_open(self):
        self.assertEqual(self.request("OPTIONS", "/api/wechat/ingest")["status"], 204)


class TestWithCookieStillWorks(AuthMethodsCase):
    def test_body_requires_revision_and_task_patch_requires_authentication(self):
        path = "/api/entry/" + self.entry_id
        before = md5(self.entry_path)
        self.assertEqual(self.request("PATCH", path + "/task", {})["status"], 401)
        cookie = self.login_cookie()
        self.assertEqual(self.request("PUT", path, {"body": "replacement"}, cookie=cookie)["status"], 428)
        self.assertEqual(md5(self.entry_path), before)

    def test_put_with_cookie_persists(self):
        cookie = self.login_cookie()
        response = self.request("PUT", "/api/entry/" + self.entry_id,
                                {"meta": {"status": "deprecated"}}, cookie=cookie)
        self.assertEqual(response["status"], 200, response["raw"])
        self.assertEqual(store.read_entry(self.entry_path)[0].get("status"), "deprecated")
        self.assertEqual(self.request("GET", "/api/entries", cookie=cookie)["status"], 200)


if __name__ == "__main__":
    unittest.main()
