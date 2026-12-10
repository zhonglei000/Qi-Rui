"""S29：AI 转录 -> incident 草稿（契约 §4.14，用本地假端点）。"""

import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ai import client, incident  # noqa: E402
from tests.test_ai import FakeModel  # noqa: E402

TRANSCRIPT = "\n".join([
    "root@jumpbox:~# df -h",
    "/dev/vda1        40G   40G     0 100% /var",
    "root@jumpbox:~# df -i",
    "/dev/vda1      2621440 2621440      0 100% /var",
    "root@jumpbox:~# du -sh /var/log/*",
    "1.2G    /var/log/app",
    "root@jumpbox:~# systemctl restart docker",
])

GOOD_MARKDOWN = "\n".join([
    "## 现象", "根分区 inode 与容量同时 100%。",
    "## 影响", "（转录中未体现）",
    "## 证据链", "- /dev/vda1 100%", "- df -i 2621440 满", "- /var/log/app 1.2G",
    "## 根因（推断）", "日志占满 /var。",
    "## 处置", "清理日志后重启 docker。",
    "## 待办", "（转录中未体现）",
])



def _incident_text(reply):
    """把 reply dict 渲染成新的分段文本协议（===EVIDENCE=== / ===MARKDOWN===）。"""
    evidence = reply.get("evidence") or []
    lines = ["===EVIDENCE==="]
    for item in evidence:
        lines.append("L%s | %s" % (item.get("line"), item.get("quote")))
    lines.append("===MARKDOWN===")
    lines.append(reply.get("markdown") or "")
    return chr(10).join(lines)

class IncidentCase(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="kbv-incident-")
        self.fake = FakeModel().start()
        self.fake.render = _incident_text
        self.env = mock.patch.dict(os.environ, {
            "KB_AI_KEY": "test-key",
            "KB_AI_BASE": "http://127.0.0.1:%d" % self.fake.port,
            "KB_AI_MODEL": "fake-model",
            "KB_AI_TIMEOUT": "3",
            "KB_AI_BUDGET": "200",
            "KB_AI_KEY_FILE": "/tmp/no-such-ai-token",
        })
        self.env.start()
        self._retry = mock.patch.object(client, "RETRY_BASE", 0.0)
        self._retry.start()
        self.fake.reply = {
            "title": "磁盘 inode 打满",
            "markdown": GOOD_MARKDOWN,
            "evidence": [
                {"line": 2, "quote": "/dev/vda1        40G   40G     0 100% /var"},
                {"line": 4, "quote": "2621440 2621440      0 100% /var"},
                {"line": 6, "quote": "1.2G    /var/log/app"},
            ],
        }

    def tearDown(self):
        self._retry.stop()
        self.env.stop()
        self.fake.stop()
        shutil.rmtree(self.root, ignore_errors=True)


class TestDraft(IncidentCase):
    def test_ok_six_sections_and_evidence(self):
        status, body = incident.handle(self.root, {"text": TRANSCRIPT})
        self.assertEqual(status, 200, body)
        self.assertTrue(body["ok"])
        self.assertEqual(body["sections"], list(incident.SECTION_TITLES))
        for title in incident.SECTION_TITLES:
            self.assertIn("## " + title, body["markdown"])
        self.assertGreaterEqual(len(body["evidence"]), 3)
        for item in body["evidence"]:
            self.assertIn(item["quote"], TRANSCRIPT)
            self.assertLessEqual(len(item["quote"]), 80)
            self.assertGreaterEqual(item["line"], 1)
        self.assertNotIn("vault", body)

    def test_missing_evidence_is_502(self):
        self.fake.reply = {"title": "x", "markdown": GOOD_MARKDOWN, "evidence": []}
        status, body = incident.handle(self.root, {"text": TRANSCRIPT})
        self.assertEqual(status, 502)
        self.assertEqual(body["error"], "草稿缺少证据引用")

    def test_fewer_than_three_is_502(self):
        self.fake.reply = {"title": "x", "markdown": GOOD_MARKDOWN,
                           "evidence": [{"line": 2, "quote": "100% /var"}]}
        status, body = incident.handle(self.root, {"text": TRANSCRIPT})
        self.assertEqual(status, 502)
        self.assertEqual(body["error"], "草稿缺少证据引用")

    def test_quotes_not_in_transcript_are_dropped(self):
        self.fake.reply = {"title": "x", "markdown": GOOD_MARKDOWN, "evidence": [
            {"line": 1, "quote": "这条根本不在转录里"},
            {"line": 99, "quote": "df -h"},
            {"line": 3, "quote": "df -i"},
            {"line": 7, "quote": "systemctl restart docker"},
        ]}
        status, body = incident.handle(self.root, {"text": TRANSCRIPT})
        self.assertEqual(status, 200, body)
        quotes = [item["quote"] for item in body["evidence"]]
        self.assertNotIn("这条根本不在转录里", quotes)
        self.assertIn("df -i", quotes)
        # line 以真实命中行为准：df -i 在第 3 行
        self.assertEqual([item["line"] for item in body["evidence"] if item["quote"] == "df -i"], [3])

    def test_missing_sections_are_filled(self):
        self.fake.reply = {"title": "x", "markdown": "## 现象\n只有现象\n", "evidence": [
            {"line": 1, "quote": "df -h"},
            {"line": 3, "quote": "df -i"},
            {"line": 5, "quote": "du -sh"},
        ]}
        status, body = incident.handle(self.root, {"text": TRANSCRIPT})
        self.assertEqual(status, 200, body)
        for title in incident.SECTION_TITLES:
            self.assertIn("## " + title, body["markdown"])
        self.assertIn("（转录中未体现）", body["markdown"])


class TestLimits(IncidentCase):
    def test_disabled_is_503(self):
        with mock.patch.dict(os.environ, {"KB_AI_KEY": "", "KB_AI_KEY_FILE": "/tmp/no-key"}):
            status, body = incident.handle(self.root, {"text": TRANSCRIPT})
        self.assertEqual(status, 503)
        self.assertEqual(body["error"], "AI 未配置")
        self.assertEqual(self.fake.requests, [])

    def test_empty_is_400(self):
        status, body = incident.handle(self.root, {"text": "   "})
        self.assertEqual(status, 400)
        self.assertEqual(body["field"], "text")

    def test_too_long_is_413(self):
        status, body = incident.handle(self.root, {"text": "x" * (incident.MAX_INPUT + 1)})
        self.assertEqual(status, 413)
        self.assertEqual(body["error"], "内容过大")

    def test_budget_exceeded_is_429(self):
        with mock.patch.dict(os.environ, {"KB_AI_BUDGET": "1"}):
            self.assertEqual(incident.handle(self.root, {"text": TRANSCRIPT})[0], 200)
            status, body = incident.handle(self.root, {"text": TRANSCRIPT})
        self.assertEqual(status, 429)

    def test_redaction_applied_before_send(self):
        text = "主机 10.0.3.21 password=abc123\n/dev/vda1 100% /var"
        self.fake.reply = {"title": "x", "markdown": GOOD_MARKDOWN, "evidence": [
            {"line": 2, "quote": "/dev/vda1 100% /var"}]}
        incident.handle(self.root, {"text": text})
        sent = json.dumps(self.fake.requests[-1], ensure_ascii=False)
        self.assertNotIn("10.0.3.21", sent)
        self.assertNotIn("abc123", sent)
        self.assertIn("<IP-1>", sent)


if __name__ == "__main__":
    unittest.main()
