"""认证安全原语测试：RFC 6238 向量、±1 窗口、恢复码一次性、限速窗口。"""

import base64
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import security  # noqa: E402

RFC_SECRET = base64.b32encode(b"12345678901234567890").decode("ascii").rstrip("=")

PATCHED = ("SECRET_DIR", "PASSWORD_FILE", "SESSION_SECRET_FILE", "TOTP_SECRET_FILE",
           "TOTP_PENDING_FILE", "TOTP_RECOVERY_FILE", "AI_DISABLED_FILE")


class TmpPaths(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="kb-sec-")
        self._saved = {name: getattr(security, name) for name in PATCHED}
        security.SECRET_DIR = self.tmp
        security.PASSWORD_FILE = os.path.join(self.tmp, "app.password")
        security.SESSION_SECRET_FILE = os.path.join(self.tmp, "session.secret")
        security.TOTP_SECRET_FILE = os.path.join(self.tmp, "totp.secret")
        security.TOTP_PENDING_FILE = os.path.join(self.tmp, "totp.pending")
        security.TOTP_RECOVERY_FILE = os.path.join(self.tmp, "totp.recovery")
        security.AI_DISABLED_FILE = os.path.join(self.tmp, "ai.disabled")
        self._saved_now = security._now
        security.LIMITER.reset_all()

    def tearDown(self):
        for name, value in self._saved.items():
            setattr(security, name, value)
        security._now = self._saved_now
        security.LIMITER.reset_all()
        shutil.rmtree(self.tmp, ignore_errors=True)


class TestTotpVector(TmpPaths):
    def test_appendix_b_t59_is_287082(self):
        self.assertEqual(security.totp_at(RFC_SECRET, 59), "287082")

    def test_appendix_b_other_vectors(self):
        cases = ((1111111109, "081804"), (1111111111, "050471"),
                 (1234567890, "005924"), (2000000000, "279037"),
                 (20000000000, "353130"))
        for at_time, expected in cases:
            self.assertEqual(security.totp_at(RFC_SECRET, at_time), expected, at_time)

    def test_verify_window_is_plus_minus_one_period(self):
        code = security.totp_at(RFC_SECRET, 1000)
        self.assertTrue(security.verify_totp(RFC_SECRET, code, at_time=970))
        self.assertTrue(security.verify_totp(RFC_SECRET, code, at_time=1000))
        self.assertTrue(security.verify_totp(RFC_SECRET, code, at_time=1030))
        self.assertFalse(security.verify_totp(RFC_SECRET, code, at_time=1060))
        self.assertFalse(security.verify_totp(RFC_SECRET, "", at_time=1000))
        self.assertFalse(security.verify_totp("", code, at_time=1000))

    def test_hotp_matches_rfc4226_counters(self):
        # RFC 4226 附录 D 前 4 个计数器（截断到 6 位）
        expected = ["755224", "287082", "359152", "969429"]
        for counter, value in enumerate(expected):
            self.assertEqual(security.hotp(RFC_SECRET, counter), value, counter)


class TestSecretFiles(TmpPaths):
    def test_pending_secret_is_0600_and_promotes_to_secret(self):
        secret, codes = security.setup_totp()
        self.assertEqual(len(codes), 10)
        self.assertEqual(os.stat(security.TOTP_PENDING_FILE).st_mode & 0o777, 0o600)
        self.assertFalse(os.path.exists(security.TOTP_SECRET_FILE))
        self.assertEqual(security.totp_status(), {"configured": True, "enabled": False})
        self.assertTrue(security.promote_pending_secret())
        self.assertEqual(os.stat(security.TOTP_SECRET_FILE).st_mode & 0o777, 0o600)
        self.assertEqual(security.load_totp_secret(), secret)
        self.assertFalse(os.path.exists(security.TOTP_PENDING_FILE))
        self.assertEqual(security.totp_status(), {"configured": True, "enabled": True})

    def test_recovery_file_hashes_only(self):
        secret, codes = security.setup_totp()
        with open(security.TOTP_RECOVERY_FILE, "rb") as handle:
            raw = handle.read().decode("utf-8")
        for code in codes:
            self.assertNotIn(code, raw)
            self.assertIn(security.hash_recovery_code(code), raw)
        self.assertEqual(raw.count(":0"), 10)

    def test_disable_removes_all_totp_files(self):
        security.setup_totp()
        security.promote_pending_secret()
        security.disable_totp()
        self.assertEqual(security.totp_status(), {"configured": False, "enabled": False})
        for path in (security.TOTP_SECRET_FILE, security.TOTP_RECOVERY_FILE,
                     security.TOTP_PENDING_FILE):
            self.assertFalse(os.path.exists(path), path)


class TestRecoveryCodes(TmpPaths):
    def test_format(self):
        codes = security.generate_recovery_codes()
        self.assertEqual(len(codes), 10)
        self.assertEqual(len(set(codes)), 10)
        for code in codes:
            self.assertRegex(code, r"^[A-Z2-7]{4}-[A-Z2-7]{4}$")

    def test_single_use(self):
        secret, codes = security.setup_totp()
        security.promote_pending_secret()
        self.assertTrue(security.consume_recovery_code(codes[0]))
        self.assertFalse(security.consume_recovery_code(codes[0]))
        self.assertTrue(security.consume_recovery_code(codes[1].lower().replace("-", "")))
        self.assertEqual(security.recovery_remaining(), 8)
        self.assertFalse(security.consume_recovery_code("AAAA-AAAA"))

    def test_verify_second_factor_accepts_totp_and_recovery(self):
        secret, codes = security.setup_totp()
        security.promote_pending_secret()
        self.assertTrue(security.verify_second_factor(security.totp_at(secret, security._now())))
        self.assertTrue(security.verify_second_factor(codes[0]))
        self.assertFalse(security.verify_second_factor("000000"))


class TestPassword(TmpPaths):
    def test_compare_digest_is_used(self):
        with open(security.PASSWORD_FILE, "w", encoding="utf-8") as handle:
            handle.write("hunter2\n")
        os.chmod(security.PASSWORD_FILE, 0o600)
        calls = []
        original = security.hmac.compare_digest

        def spy(left, right):
            calls.append((left, right))
            return original(left, right)

        security.hmac.compare_digest = spy
        try:
            self.assertTrue(security.check_password("hunter2"))
            self.assertFalse(security.check_password("hunter3"))
            self.assertFalse(security.check_password(""))
        finally:
            security.hmac.compare_digest = original
        self.assertEqual(len(calls), 3)
        for left, right in calls:
            self.assertIsInstance(left, bytes)
            self.assertIsInstance(right, bytes)

    def test_missing_password_file_rejects_everything(self):
        self.assertFalse(security.check_password(""))
        self.assertFalse(security.check_password("anything"))


class TestRateLimiter(TmpPaths):
    def test_five_failures_ban_fifteen_minutes(self):
        clock = [1000000.0]
        security._now = lambda: clock[0]
        limiter = security.RateLimiter()
        for _ in range(5):
            self.assertEqual(limiter.check("10.0.0.1"), (True, 0))
            limiter.record_failure("10.0.0.1")
        allowed, retry = limiter.check("10.0.0.1")
        self.assertFalse(allowed)
        self.assertEqual(retry, 900)
        clock[0] += 899
        allowed, retry = limiter.check("10.0.0.1")
        self.assertFalse(allowed)
        self.assertEqual(retry, 1)
        clock[0] += 2
        self.assertEqual(limiter.check("10.0.0.1"), (True, 0))
        self.assertEqual(limiter.per_ip_blocks, 2)

    def test_window_slides_so_five_slow_failures_do_not_ban(self):
        clock = [1000000.0]
        security._now = lambda: clock[0]
        limiter = security.RateLimiter()
        for _ in range(5):
            limiter.record_failure("10.0.0.2")
            clock[0] += 601
        self.assertEqual(limiter.check("10.0.0.2"), (True, 0))

    def test_global_limit_blocks_other_ips(self):
        clock = [1000000.0]
        security._now = lambda: clock[0]
        limiter = security.RateLimiter()
        for index in range(20):
            limiter.record_failure("10.0.%d.%d" % (index // 250, index % 250))
        allowed, retry = limiter.check("10.9.9.9")
        self.assertFalse(allowed)
        self.assertEqual(retry, 600)
        clock[0] += 601
        self.assertEqual(limiter.check("10.9.9.9"), (True, 0))


class TestClientIp(TmpPaths):
    def test_forwarded_header_only_trusted_from_loopback(self):
        self.assertEqual(security.client_ip("127.0.0.1", "1.1.1.1, 203.0.113.7"),
                         "203.0.113.7")
        self.assertEqual(security.client_ip("198.51.100.5", "203.0.113.7"), "198.51.100.5")
        self.assertEqual(security.client_ip("127.0.0.1", None), "127.0.0.1")


class TestAiSwitch(TmpPaths):
    def test_toggle_writes_and_removes_flag(self):
        self.assertTrue(security.ai_enabled())
        security.set_ai_enabled(False)
        self.assertTrue(os.path.exists(security.AI_DISABLED_FILE))
        self.assertEqual(os.stat(security.AI_DISABLED_FILE).st_mode & 0o777, 0o600)
        self.assertFalse(security.ai_enabled())
        security.set_ai_enabled(True)
        self.assertFalse(os.path.exists(security.AI_DISABLED_FILE))
        self.assertTrue(security.ai_enabled())


if __name__ == "__main__":
    unittest.main()
