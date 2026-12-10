"""AI 外发治理：sent_chars 真实度量 + 总开关 503 门禁（复用 test_ai 的本地假端点）。"""

import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ai import ask, redact, summarize  # noqa: E402
from server import api  # noqa: E402

from tests.test_ai import AiCase  # noqa: E402

SECRET_BODY = "主机 10.0.3.21 密码 password=abc123 手机 13800138000 磁盘 inode 打满"


def message_chars(request):
    return sum(len(item.get("content") or "") for item in request["messages"])


class TestEgressChars(AiCase):
    def test_summarize_sent_chars_matches_request(self):
        entry_id = self.add("2026-11-04-egress", "外发度量", SECRET_BODY)
        self.fake.reply = {"tldr": ["磁盘 inode 打满"], "keywords": ["磁盘"],
                           "cause": "磁盘 inode", "cites": [entry_id]}
        status, body = summarize.handle(self.root, {"id": entry_id})
        self.assertEqual(status, 200, body)
        request = self.fake.requests[-1]
        self.assertEqual(body["sent_chars"], message_chars(request))
        self.assertGreaterEqual(body["redacted"], 3)
        self.assertIn("<IP-1>", request["messages"][1]["content"])
        raw_user = "条目 id: " + entry_id + "\n标题: 外发度量\n正文:\n" + SECRET_BODY
        self.assertLess(len(request["messages"][1]["content"]), len(raw_user))

    def test_ask_sent_chars_matches_request(self):
        self.add("2026-11-04-disk", "磁盘 inode 打满",
                 "根分区 inode 耗尽 磁盘 10.0.3.21 password=abc123")
        self.fake.reply = {"answer": "inode 耗尽导致写入失败",
                           "cites": [{"id": "2026-11-04-disk", "seq": 1}]}
        status, body = ask.handle(self.root, {"q": "磁盘 10.0.3.21 password=abc123"})
        self.assertEqual(status, 200, body)
        self.assertFalse(body["refused"], body)
        self.assertEqual(body["sent_chars"], message_chars(self.fake.requests[-1]))
        self.assertGreaterEqual(body["redacted"], 1)

    def test_cached_summary_sends_nothing(self):
        entry_id = self.add()
        self.fake.reply = {"tldr": ["磁盘 inode 耗尽"], "keywords": ["磁盘"],
                           "cause": "inode 耗尽", "cites": [entry_id]}
        status, first = summarize.handle(self.root, {"id": entry_id})
        self.assertEqual(status, 200, first)
        status, second = summarize.handle(self.root, {"id": entry_id})
        self.assertEqual(status, 200, second)
        self.assertTrue(second["cached"])
        self.assertEqual(second["sent_chars"], 0)
        self.assertEqual(len(self.fake.requests), 1)


class TestSwitchGate(AiCase):
    def test_all_ai_endpoints_503_when_disabled(self):
        self.add()
        with mock.patch.dict(os.environ, {"KB_AI_DISABLED": "1"}):
            status, body = summarize.handle(self.root, {"id": "2026-11-04-disk"})
            self.assertEqual(status, 503)
            self.assertEqual(body["error"], "AI 已关闭")
            status, body = ask.handle(self.root, {"q": "磁盘"})
            self.assertEqual(status, 503)
            self.assertEqual(body["error"], "AI 已关闭")
            code, payload = api.ai_status(self.root)
            self.assertEqual(code, 200)
            self.assertFalse(payload["enabled"])
            self.assertTrue(payload["ai_disabled"])
        self.assertEqual(self.fake.requests, [])

    def test_flag_file_also_blocks(self):
        import tempfile

        handle, path = tempfile.mkstemp(prefix="kb-ai-disabled-")
        os.close(handle)
        try:
            with mock.patch.dict(os.environ, {"KB_AI_DISABLED": "",
                                              "KB_AI_DISABLED_FILE": path}):
                status, body = ask.handle(self.root, {"q": "磁盘"})
                self.assertEqual(status, 503)
                self.assertEqual(body["error"], "AI 已关闭")
        finally:
            os.unlink(path)

    def test_status_adds_ai_disabled_only(self):
        with mock.patch.dict(os.environ, {"KB_AI_DISABLED": "",
                                          "KB_AI_DISABLED_FILE": "/tmp/no-such-flag"}):
            code, payload = api.ai_status(self.root)
        self.assertEqual(code, 200)
        self.assertFalse(payload["ai_disabled"])
        self.assertTrue(payload["enabled"])
        for key in ("enabled", "model", "base", "key_present",
                    "budget_used_today", "budget_limit"):
            self.assertIn(key, payload)


if __name__ == "__main__":
    unittest.main()
