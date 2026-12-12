"""登录链路端到端测试：限速/封禁、TOTP 二次验证、恢复码、登出、AI 总开关。

全部在 127.0.0.1 的临时端口 + 临时 vault + 临时 /etc/kb 替身上跑，不碰生产。
"""

import http.client
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import main as server_main  # noqa: E402
from server import security, store  # noqa: E402

PASSWORD = "s3cret-pass"
PATCHED = ("SECRET_DIR", "PASSWORD_FILE", "SESSION_SECRET_FILE", "TOTP_SECRET_FILE",
           "TOTP_PENDING_FILE", "TOTP_RECOVERY_FILE", "AI_DISABLED_FILE")


class LoginCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="kb-login-")
        self._saved = {name: getattr(security, name) for name in PATCHED}
        self._saved_now = security._now
        security.SECRET_DIR = self.tmp
        security.PASSWORD_FILE = os.path.join(self.tmp, "app.password")
        security.SESSION_SECRET_FILE = os.path.join(self.tmp, "session.secret")
        security.TOTP_SECRET_FILE = os.path.join(self.tmp, "totp.secret")
        security.TOTP_PENDING_FILE = os.path.join(self.tmp, "totp.pending")
        security.TOTP_RECOVERY_FILE = os.path.join(self.tmp, "totp.recovery")
        security.AI_DISABLED_FILE = os.path.join(self.tmp, "ai.disabled")
        self.clock = [1700000000.0]
        security._now = lambda: self.clock[0]
        security.LIMITER.reset_all()
        with open(security.SESSION_SECRET_FILE, "wb") as handle:
            handle.write(b"test-session-secret-0123456789abcdef")
        with open(security.PASSWORD_FILE, "w", encoding="utf-8") as handle:
            handle.write(PASSWORD + "\n")

        self.vault = os.path.join(self.tmp, "vault")
        os.makedirs(self.vault, exist_ok=True)
        store.ensure_vault(self.vault)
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
        security._now = self._saved_now
        security.LIMITER.reset_all()
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ------------------------------------------------------------- helpers
    def request(self, method, path, body=None, cookie=None, ip=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            headers = {}
            data = None
            if body is not None:
                data = json.dumps(body).encode("utf-8")
                headers["Content-Type"] = "application/json"
            if cookie:
                headers["Cookie"] = cookie
            if ip:
                headers["X-Forwarded-For"] = ip
            conn.request(method, path, body=data, headers=headers)
            response = conn.getresponse()
            raw = response.read()
            out = {}
            for name, value in response.getheaders():
                out[name.lower()] = value
            try:
                parsed = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                parsed = None
            return {"status": response.status, "headers": out, "raw": raw, "json": parsed}
        finally:
            conn.close()

    def login(self, password=PASSWORD, code=None, ip=None):
        body = {"password": password}
        if code is not None:
            body["code"] = code
        return self.request("POST", "/api/login", body, ip=ip)

    def cookie_of(self, response):
        return response["headers"]["set-cookie"].split(";")[0]

    def enable_totp(self):
        first = self.login()
        self.assertEqual(first["status"], 200)
        cookie = self.cookie_of(first)
        setup = self.request("POST", "/api/totp/setup", {}, cookie=cookie)
        self.assertEqual(setup["status"], 200)
        secret = setup["json"]["secret"]
        code = security.totp_at(secret, self.clock[0])
        enabled = self.request("POST", "/api/totp/enable", {"code": code}, cookie=cookie)
        self.assertEqual(enabled["status"], 200, enabled["raw"])
        return cookie, secret, setup["json"]["recovery_codes"]


class TestLoginBasics(LoginCase):
    def test_password_only_login_and_cookie_flags(self):
        response = self.login()
        self.assertEqual(response["status"], 200)
        cookie = response["headers"]["set-cookie"]
        for flag in ("Secure", "HttpOnly", "SameSite=Lax", "Max-Age=2592000"):
            self.assertIn(flag, cookie)
        self.assertTrue(cookie.startswith("kb_session="))

    def test_status_unconfigured_and_requires_auth(self):
        self.assertEqual(self.request("GET", "/api/totp/status")["status"], 401)
        self.assertEqual(self.request("POST", "/api/logout")["status"], 401)
        cookie = self.cookie_of(self.login())
        status = self.request("GET", "/api/totp/status", cookie=cookie)
        self.assertEqual(status["status"], 200)
        self.assertEqual(status["json"], {"configured": False, "enabled": False})

    def test_tampered_cookie_rejected(self):
        cookie = self.cookie_of(self.login())
        tampered = cookie[:-4] + "beef"
        self.assertEqual(self.request("GET", "/api/totp/status", cookie=tampered)["status"], 401)

    def test_logout_clears_cookie(self):
        cookie = self.cookie_of(self.login())
        out = self.request("POST", "/api/logout", {}, cookie=cookie)
        self.assertEqual(out["status"], 200)
        header = out["headers"]["set-cookie"]
        self.assertIn("Max-Age=0", header)
        self.assertTrue(header.startswith("kb_session=;"))
        self.assertIn("Secure", header)


class TestLockout(LoginCase):
    def test_sixth_attempt_is_429_with_retry_after(self):
        for index in range(5):
            response = self.login(password="wrong")
            self.assertEqual(response["status"], 401, index)
        sixth = self.login(password="wrong")
        self.assertEqual(sixth["status"], 429)
        self.assertEqual(sixth["headers"]["retry-after"], "900")
        self.assertEqual(sixth["json"]["retry_after"], 900)

    def test_ban_rejects_correct_password_then_expires(self):
        for _ in range(5):
            self.login(password="wrong")
        blocked = self.login()
        self.assertEqual(blocked["status"], 429)
        self.assertEqual(blocked["headers"]["retry-after"], "900")

        self.clock[0] += 899
        still = self.login()
        self.assertEqual(still["status"], 429)
        self.assertEqual(still["headers"]["retry-after"], "1")

        self.clock[0] += 2
        recovered = self.login()
        self.assertEqual(recovered["status"], 200)
        self.assertIn("Secure", recovered["headers"]["set-cookie"])

    def test_global_limit_blocks_fresh_ip(self):
        for index in range(20):
            ip = "10.0.%d.%d" % (index // 5, index % 5)
            self.assertEqual(self.login(password="wrong", ip=ip)["status"], 401, index)
        blocked = self.login(ip="203.0.113.9")
        self.assertEqual(blocked["status"], 429)
        self.assertEqual(blocked["headers"]["retry-after"], "600")
        self.clock[0] += 601
        self.assertEqual(self.login(ip="203.0.113.9")["status"], 200)


class TestTotpLogin(LoginCase):
    def test_setup_alone_does_not_lock_out(self):
        cookie = self.cookie_of(self.login())
        setup = self.request("POST", "/api/totp/setup", {}, cookie=cookie)
        self.assertEqual(setup["status"], 200)
        self.assertEqual(len(setup["json"]["recovery_codes"]), 10)
        status = self.request("GET", "/api/totp/status", cookie=cookie)["json"]
        self.assertEqual(status, {"configured": True, "enabled": False})
        self.assertEqual(self.login()["status"], 200)

    def test_enable_with_wrong_code_keeps_password_only(self):
        cookie = self.cookie_of(self.login())
        self.request("POST", "/api/totp/setup", {}, cookie=cookie)
        bad = self.request("POST", "/api/totp/enable", {"code": "000000"}, cookie=cookie)
        self.assertEqual(bad["status"], 401)
        self.assertEqual(self.login()["status"], 200)

    def test_enabled_login_requires_code(self):
        cookie, secret, codes = self.enable_totp()
        status = self.request("GET", "/api/totp/status", cookie=cookie)["json"]
        self.assertEqual(status, {"configured": True, "enabled": True})

        missing = self.login()
        self.assertEqual(missing["status"], 401)
        self.assertEqual(missing["json"]["error"], "验证码不正确")

        wrong = self.login(code="000000")
        self.assertEqual(wrong["status"], 401)

        good = self.login(code=security.totp_at(secret, self.clock[0]))
        self.assertEqual(good["status"], 200)

    def test_missing_code_counts_toward_lockout(self):
        self.enable_totp()
        for index in range(5):
            self.assertEqual(self.login()["status"], 401, index)
        self.assertEqual(self.login()["status"], 429)

    def test_recovery_code_single_use(self):
        cookie, secret, codes = self.enable_totp()
        first = self.login(code=codes[0])
        self.assertEqual(first["status"], 200)
        reused = self.login(code=codes[0])
        self.assertEqual(reused["status"], 401)
        second = self.login(code=codes[1])
        self.assertEqual(second["status"], 200)

    def test_disable_restores_password_only(self):
        cookie, secret, codes = self.enable_totp()
        bad = self.request("POST", "/api/totp/disable", {"password": "nope"}, cookie=cookie)
        self.assertEqual(bad["status"], 401)
        good = self.request("POST", "/api/totp/disable", {"password": PASSWORD}, cookie=cookie)
        self.assertEqual(good["status"], 200)
        self.assertEqual(self.request("GET", "/api/totp/status", cookie=cookie)["json"],
                         {"configured": False, "enabled": False})
        self.assertEqual(self.login()["status"], 200)


class TestAdminAndSecrecy(LoginCase):
    def test_admin_ai_enabled_toggles_flag(self):
        cookie = self.cookie_of(self.login())
        self.assertEqual(self.request("POST", "/api/admin/ai-enabled", {"enabled": False})["status"], 401)
        off = self.request("POST", "/api/admin/ai-enabled", {"enabled": False}, cookie=cookie)
        self.assertEqual(off["status"], 200)
        self.assertTrue(os.path.exists(security.AI_DISABLED_FILE))
        on = self.request("POST", "/api/admin/ai-enabled", {"enabled": True}, cookie=cookie)
        self.assertEqual(on["status"], 200)
        self.assertFalse(os.path.exists(security.AI_DISABLED_FILE))
        bad = self.request("POST", "/api/admin/ai-enabled", {"enabled": "yes"}, cookie=cookie)
        self.assertEqual(bad["status"], 400)

    def test_no_password_or_secret_echoed(self):
        secret_password = "Sup3rBogus-Pass"
        bad = self.login(password=secret_password)
        self.assertNotIn(secret_password.encode(), bad["raw"])

        cookie = self.cookie_of(self.login())
        setup = self.request("POST", "/api/totp/setup", {}, cookie=cookie)
        secret = setup["json"]["secret"]
        self.assertEqual(len(secret), 32)
        self.assertIn("otpauth://totp/", setup["json"]["otpauth"])
        status = self.request("GET", "/api/totp/status", cookie=cookie)
        self.assertNotIn(secret.encode(), status["raw"])
        self.assertEqual(set(status["json"]), {"configured", "enabled"})


if __name__ == "__main__":
    unittest.main()
