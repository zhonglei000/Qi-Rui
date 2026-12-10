"""AI 外发治理：脱敏扩面（云 AK / 私钥 / JWT / 头 / 键值 / 邮箱 / 证件 / 卡号 / hex / URL query）+ 外发总开关。

纯单元测试，不起 HTTP 服务。
"""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ai import redact  # noqa: E402

SAMPLE = (
    "从 AKIAIOSFODNN7EXAMPLE 和 LTAI5tAbCdEfGhIjKlMn 两台机器上查 "
    "Authorization: Bearer abcdef1234567890xyz "
    "Cookie: sid=0123456789abcdef; theme=dark "
    "拿到 eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0.abcdefghijk 这个 jwt，"
    "运维邮箱 ops-oncall@corp.example.com，身份证 110101199003071234，"
    "回款卡 6222021234567890123，摘要 0123456789abcdef0123456789abcdef，"
    "接口 https://api.example.com/v1/x?access_key=SECRETVALUE&page=2 返回 403，"
    "登录用 password=hunter2，跳板机 10.0.3.21，手机 13800138000，"
    "工单 ITSM-778899，主库 db-master.internal"
)

SECRETS = (
    "AKIAIOSFODNN7EXAMPLE", "LTAI5tAbCdEfGhIjKlMn", "abcdef1234567890xyz",
    "ops-oncall@corp.example.com", "110101199003071234", "6222021234567890123",
    "0123456789abcdef0123456789abcdef", "SECRETVALUE", "hunter2", "10.0.3.21",
    "13800138000", "ITSM-778899", "db-master.internal",
)

PRIVATE_KEY = ("-----BEGIN RSA PRIVATE KEY-----\n"
               "MIIEowIBAAKCAQEA0123456789abcdef0123456789abcdef\n"
               "-----END RSA PRIVATE KEY-----")


def run(text):
    mapping = {}
    stats = {"redacted": 0}
    out = redact.redact_text(text, mapping, stats)
    return out, mapping, stats


class TestRedactPatterns(unittest.TestCase):
    def test_real_leak_surface_disappears(self):
        out, mapping, stats = run(SAMPLE)
        for secret in SECRETS:
            self.assertNotIn(secret, out, secret)
        self.assertGreaterEqual(stats["redacted"], len(mapping))
        self.assertGreaterEqual(len(mapping), 13)
        placeholders = list(mapping)
        self.assertEqual(len(placeholders), len(set(placeholders)))
        self.assertEqual(len(set(mapping.values())), len(mapping))
        for placeholder in placeholders:
            self.assertRegex(placeholder, r"^<[A-Z]+-[0-9]+>$")
            self.assertIn(placeholder, out)

    def test_kinds_cover_the_surface(self):
        out, mapping, _stats = run(SAMPLE)
        kinds = {placeholder.strip("<>").rsplit("-", 1)[0] for placeholder in mapping}
        for kind in ("AK", "AUTH", "COOKIE", "JWT", "EMAIL", "IDCARD",
                     "BANKCARD", "HEX", "URL", "SECRET", "IP", "PHONE",
                     "TICKET", "DOMAIN"):
            self.assertIn(kind, kinds)
        self.assertIn("<AK-1>", out)
        self.assertIn("<JWT-1>", out)
        self.assertIn("<EMAIL-1>", out)

    def test_url_query_keeps_keys_only(self):
        out, mapping, _stats = run("https://api.example.com/v1/x?access_key=SECRETVALUE&page=2")
        self.assertNotIn("SECRETVALUE", out)
        self.assertIn("access_key=", out)
        self.assertIn("page=", out)
        self.assertEqual(len(mapping), 3)  # 域名 + 两个 query 值

    def test_private_key_block_whole(self):
        out, mapping, _stats = run(PRIVATE_KEY)
        self.assertNotIn("MIIEowIBAAKCAQEA", out)
        self.assertEqual(list(mapping), ["<PRIVATEKEY-1>"])
        self.assertEqual(mapping["<PRIVATEKEY-1>"], PRIVATE_KEY)

    def test_same_secret_reuses_placeholder(self):
        out, mapping, stats = run("10.0.3.21 与 10.0.3.21 都不许外发")
        self.assertEqual(out.count("<IP-1>"), 2)
        self.assertEqual(len(mapping), 1)
        self.assertEqual(stats["redacted"], 2)

    def test_second_pass_is_stable(self):
        mapping = {}
        once = redact.redact_text(SAMPLE, mapping)
        twice = redact.redact_text(once, mapping)
        self.assertEqual(once, twice)
        self.assertNotIn("<<", twice)

    def test_legacy_sample_still_five(self):
        mapping = {}
        out = redact.redact_text("10.1.2.3 token=xyz 13900139000 AUTH-1234 api.example.com", mapping)
        self.assertEqual(len(mapping), 5)
        self.assertIn("<IP-1>", out)
        self.assertEqual(mapping["<IP-1>"], "10.1.2.3")

    def test_empty_text(self):
        self.assertEqual(redact.redact_text("", {}), "")


class TestSwitchJudge(unittest.TestCase):
    def test_env_truthy(self):
        for value in ("1", "true", "YES", " on "):
            with mock.patch.dict(os.environ, {"KB_AI_DISABLED": value,
                                              "KB_AI_DISABLED_FILE": "/tmp/no-such-flag"}):
                self.assertTrue(redact.ai_disabled(), value)

    def test_default_open(self):
        with mock.patch.dict(os.environ, {"KB_AI_DISABLED": "",
                                          "KB_AI_DISABLED_FILE": "/tmp/no-such-flag"}):
            self.assertFalse(redact.ai_disabled())

    def test_flag_file(self):
        import tempfile

        handle, path = tempfile.mkstemp(prefix="kb-ai-disabled-")
        os.close(handle)
        try:
            with mock.patch.dict(os.environ, {"KB_AI_DISABLED": "",
                                              "KB_AI_DISABLED_FILE": path}):
                self.assertTrue(redact.ai_disabled())
                self.assertIn(path, redact.disabled_detail())
        finally:
            os.unlink(path)

    def test_default_flag_path(self):
        with mock.patch.dict(os.environ, {"KB_AI_DISABLED": "", "KB_AI_DISABLED_FILE": ""}):
            with mock.patch.object(redact, "DISABLED_FILE", "/tmp/no-such-flag"):
                self.assertFalse(redact.ai_disabled())


class TestMessageChars(unittest.TestCase):
    def test_counts_every_content(self):
        messages = [{"role": "system", "content": "abc"},
                    {"role": "user", "content": "de"}]
        self.assertEqual(redact.message_chars(messages), 5)

    def test_tolerates_missing_content(self):
        self.assertEqual(redact.message_chars([{"role": "system"}, None]), 0)


if __name__ == "__main__":
    unittest.main()
