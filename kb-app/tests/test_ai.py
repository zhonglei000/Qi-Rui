"""S13：AI 层单测（client / redact / summarize / ask / status），全部打本地假端点。"""

import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ai import ask, client, redact, summarize  # noqa: E402
from server import api, store  # noqa: E402


class FakeModel(object):
    """本地假端点：POST /chat/completions。记录每个请求体，可配置延迟/状态码/回复。"""

    def __init__(self):
        self.requests = []
        self.reply = {"answer": "", "cites": []}
        self.finish = "stop"
        self.status = 200
        self.delay = 0.0
        self.content_type = "application/json"
        self.server = None
        self.thread = None
        self.port = 0

    def start(self):
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, fmt, *args):
                return

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                try:
                    outer.requests.append(json.loads(raw.decode("utf-8")))
                except ValueError:
                    outer.requests.append({"raw": raw.decode("utf-8", "replace")})
                if outer.delay:
                    time.sleep(outer.delay)
                render = getattr(outer, "render", None)
                content = render(outer.reply) if callable(render) else json.dumps(outer.reply, ensure_ascii=False)
                body = json.dumps({
                    "choices": [{"message": {"role": "assistant", "content": content},
                                 "finish_reason": outer.finish}],
                    "usage": {"total_tokens": 42},
                }, ensure_ascii=False).encode("utf-8")
                try:
                    self.send_response(outer.status)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    if outer.status < 400:
                        self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError):
                    pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        return self

    def stop(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()


class AiCase(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="kbv-ai-")
        store.ensure_vault(self.root)
        self.fake = FakeModel().start()
        self.env = mock.patch.dict(os.environ, {
            "KB_AI_KEY": "test-key",
            "KB_AI_BASE": "http://127.0.0.1:%d" % self.fake.port,
            "KB_AI_MODEL": "fake-model",
            "KB_AI_TIMEOUT": "3",
            "KB_AI_BUDGET": "200",
            "KB_AI_KEY_FILE": "/tmp/definitely-no-such-ai-token",
            "KB_INDEX_PATH": os.path.join(self.root, "_index", "index.db"),
        })
        self.env.start()
        self._retry = mock.patch.object(client, "RETRY_BASE", 0.0)
        self._retry.start()

    def tearDown(self):
        self._retry.stop()
        self.env.stop()
        self.fake.stop()
        shutil.rmtree(self.root, ignore_errors=True)

    def add(self, entry_id="2026-11-04-disk", title="磁盘 inode 打满",
            body="根分区 inode 耗尽，df -i 100%，写入失败 磁盘 inode"):
        store.write_entry(self.root, entry_id, {
            "id": entry_id, "type": "incident", "title": title,
            "date": "2026-11-04", "updated": "2026-11-04",
            "tags": ["磁盘"], "systems": ["jumpbox"], "related": [],
        }, body)
        return entry_id


class TestDisabled(AiCase):
    def test_endpoints_503_without_key(self):
        with mock.patch.dict(os.environ, {"KB_AI_KEY": "",
                                          "KB_AI_KEY_FILE": "/tmp/no-such-key-file"}):
            status, body = summarize.handle(self.root, {"id": "x"})
            self.assertEqual(status, 503)
            self.assertEqual(body["error"], "AI 未配置")
            status, body = ask.handle(self.root, {"q": "磁盘"})
            self.assertEqual(status, 503)
            from ai import status as ai_status
            code, payload = ai_status(self.root)
            self.assertEqual(code, 200)
            self.assertFalse(payload["enabled"])
            self.assertFalse(payload["key_present"])
        self.assertEqual(self.fake.requests, [])


class TestSummarize(AiCase):
    def test_summarize_ok_then_cached(self):
        entry_id = self.add()
        self.fake.reply = {
            "tldr": ["磁盘 inode 耗尽导致写入失败", "第二句与原文无关的臆造内容"],
            "keywords": ["inode", "磁盘"],
            "cause": "inode 耗尽",
            "cites": [entry_id],
        }
        status, body = summarize.handle(self.root, {"id": entry_id})
        self.assertEqual(status, 200, body)
        self.assertTrue(body["ok"])
        self.assertLessEqual(len(body["tldr"]), 3)
        self.assertEqual(body["cites"], [entry_id])
        self.assertFalse(body["cached"])
        for sentence in body["tldr"]:
            self.assertTrue(any(word in body["keywords"] and word in sentence
                                for word in body["keywords"]), sentence)
        digest = os.path.join(client.derived_dir(self.root, "digest"), entry_id + ".md")
        self.assertTrue(os.path.isfile(digest))
        with open(digest, encoding="utf-8") as handle:
            self.assertIn("source_hash:", handle.read())

        calls = len(self.fake.requests)
        status, cached = summarize.handle(self.root, {"id": entry_id})
        self.assertEqual(status, 200)
        self.assertTrue(cached["cached"])
        self.assertEqual(len(self.fake.requests), calls)  # 缓存命中不再调用模型

    def test_summarize_rejects_missing_cites(self):
        entry_id = self.add()
        self.fake.reply = {"tldr": ["磁盘 inode 耗尽"], "keywords": ["磁盘"],
                           "cause": "inode", "cites": []}
        status, body = summarize.handle(self.root, {"id": entry_id})
        self.assertEqual(status, 502)
        self.assertEqual(body["error"], "模型未给出有效引用")

    def test_summarize_bad_id(self):
        status, body = summarize.handle(self.root, {"id": "nope"})
        self.assertEqual(status, 404)
        status, body = summarize.handle(self.root, {})
        self.assertEqual(status, 400)
        self.assertEqual(body["field"], "id")

    def test_truncated_flag(self):
        long_body = "磁盘 inode " * 1200
        self.add("2026-11-04-long", "长文", long_body)
        self.fake.reply = {"tldr": ["磁盘 inode 问题"], "keywords": ["磁盘"],
                           "cause": "磁盘", "cites": ["2026-11-04-long"]}
        status, body = summarize.handle(self.root, {"id": "2026-11-04-long"})
        self.assertEqual(status, 200)
        self.assertTrue(body["truncated"])
        sent = json.dumps(self.fake.requests[-1], ensure_ascii=False)
        self.assertLessEqual(len(sent), 12000)


class TestRedaction(AiCase):
    def test_secrets_not_sent(self):
        body = ("主机 10.0.3.21 密码 password=abc123 手机 13800138000 "
                "工单 ITSM-778899 域名 db-master.internal 报 磁盘 打满")
        entry_id = self.add("2026-11-04-secret", "脱敏测试", body)
        self.fake.reply = {"tldr": ["磁盘 打满"], "keywords": ["磁盘"],
                           "cause": "磁盘", "cites": [entry_id]}
        status, payload = summarize.handle(self.root, {"id": entry_id})
        self.assertEqual(status, 200, payload)
        sent = json.dumps(self.fake.requests[-1], ensure_ascii=False)
        for secret in ("10.0.3.21", "abc123", "13800138000", "ITSM-778899", "db-master.internal"):
            self.assertNotIn(secret, sent, secret)
        self.assertIn("<IP-1>", sent)
        self.assertIn("<PHONE-1>", sent)
        self.assertIn("<SECRET-1>", sent)
        mapping_path = os.path.join(client.derived_dir(self.root), "redact.map.json")
        self.assertTrue(os.path.isfile(mapping_path))
        self.assertEqual(oct(os.stat(mapping_path).st_mode & 0o777), "0o600")
        with open(mapping_path, encoding="utf-8") as handle:
            mapping = json.load(handle)
        self.assertEqual(mapping["<IP-1>"], "10.0.3.21")

    def test_redact_text_patterns(self):
        mapping = {}
        out = redact.redact_text("10.1.2.3 token=xyz 13900139000 AUTH-1234 api.example.com", mapping)
        self.assertNotIn("10.1.2.3", out)
        self.assertNotIn("xyz", out)
        self.assertNotIn("13900139000", out)
        self.assertNotIn("AUTH-1234", out)
        self.assertNotIn("api.example.com", out)
        self.assertEqual(len(mapping), 5)


class TestAsk(AiCase):
    def setUp(self):
        AiCase.setUp(self)
        self.add("2026-11-04-disk", "磁盘 inode 打满", "根分区 inode 耗尽 磁盘")

    def test_refuses_without_cites(self):
        self.fake.reply = {"answer": "磁盘满了", "cites": []}
        status, body = ask.handle(self.root, {"q": "磁盘"})
        self.assertEqual(status, 200)
        self.assertTrue(body["refused"])
        self.assertEqual(body["answer"], "")
        self.assertIn("引用", body["reason"])

    def test_accepts_with_cites(self):
        self.fake.reply = {"answer": "inode 耗尽导致写入失败",
                           "cites": [{"id": "2026-11-04-disk", "seq": 2}]}
        status, body = ask.handle(self.root, {"q": "磁盘"})
        self.assertEqual(status, 200)
        self.assertFalse(body["refused"])
        self.assertEqual(body["cites"][0]["id"], "2026-11-04-disk")
        self.assertEqual(body["cites"][0]["seq"], 2)

    def test_passages_carry_evidence_text(self):
        self.fake.reply = {"answer": "inode 耗尽导致写入失败",
                           "cites": [{"id": "2026-11-04-disk", "seq": 1}]}
        status, body = ask.handle(self.root, {"q": "磁盘"})
        self.assertEqual(status, 200)
        self.assertTrue(body["passages"], "前端要展示命中原文，passages 不能为空")
        first = body["passages"][0]
        self.assertEqual(first["id"], "2026-11-04-disk")
        self.assertEqual(first["title"], "磁盘 inode 打满")
        self.assertIn("inode", first["text"])

    def test_refusal_still_returns_passages(self):
        self.fake.reply = {"answer": "磁盘满了", "cites": []}
        status, body = ask.handle(self.root, {"q": "磁盘"})
        self.assertTrue(body["refused"])
        self.assertTrue(body["passages"], "拒答时也要把候选原文带回去，否则用户无从判断")

    def test_unknown_cite_id_refused(self):
        self.fake.reply = {"answer": "瞎编", "cites": [{"id": "not-in-results"}]}
        status, body = ask.handle(self.root, {"q": "磁盘"})
        self.assertTrue(body["refused"])

    def test_empty_question(self):
        status, body = ask.handle(self.root, {"q": "  "})
        self.assertEqual(status, 400)


ORIGINAL_PROMPT = (
    "你只能依据给定的检索证据回答问题，不许凭常识补充。\n"
    "只输出严格 JSON（不要解释、不要代码围栏）：\n"
    '{"answer": "回答，或空串表示证据不足", "cites": [{"id": "条目 id", "seq": 1}]}\n'
    "每个结论都必须带 cites；证据不足时 answer 给空串且 cites 给空数组。"
)


class TestAskMode(AiCase):
    def setUp(self):
        AiCase.setUp(self)
        self.add("2026-11-04-disk", "磁盘 inode 打满", "根分区 inode 耗尽 磁盘")
        self.fake.reply = {"answer": "inode 耗尽",
                           "cites": [{"id": "2026-11-04-disk", "seq": 1}]}

    def _system(self):
        return self.fake.requests[-1]["messages"][0]["content"]

    def test_diagnose_prompt_appended_keeps_hard_constraints(self):
        status, body = ask.handle(self.root, {"q": "磁盘", "mode": "diagnose"})
        self.assertEqual(status, 200, body)
        system = self._system()
        self.assertTrue(system.startswith(ask.PROMPT))
        self.assertIn(ask.MODE_PROMPTS["diagnose"], system)
        for word in ("初步判断：", "###", "目的：", "判断：", "反引号", "需确认", "围栏"):
            self.assertIn(word, system)
        # 追加模式不得削弱原有硬约束
        for hard in ("只能依据给定的检索证据", "cites", "空串"):
            self.assertIn(hard, system)

    def test_mode_ids_and_prompt_length(self):
        self.assertEqual(set(ask.MODE_PROMPTS), {"qa", "diagnose", "command", "runbook"})
        for mode, text in ask.MODE_PROMPTS.items():
            # 固定骨架必然长于 120 字；这里只锁上界，防止提示词无界膨胀
            self.assertTrue(0 < len(text) <= 1200, mode)

    def test_unknown_mode_system_identical_to_no_mode(self):
        ask.handle(self.root, {"q": "磁盘"})
        baseline = self._system()
        self.assertEqual(baseline, ORIGINAL_PROMPT)  # 与改动前一字不差
        self.assertEqual(baseline, ask.PROMPT)
        for bad in ("不存在的模式", "", None, 123, ["diagnose"], {"mode": "qa"}):
            ask.handle(self.root, {"q": "磁盘", "mode": bad})
            self.assertEqual(self._system(), baseline, repr(bad))
        ask.handle(self.root, {"q": "磁盘", "mode": "qa"})
        self.assertNotEqual(self._system(), baseline)

    def test_mode_echoed_on_success_and_refusal(self):
        status, body = ask.handle(self.root, {"q": "磁盘", "mode": "runbook"})
        self.assertEqual(status, 200, body)
        self.assertFalse(body["refused"])
        self.assertEqual(body["mode"], "runbook")
        self.fake.reply = {"answer": "磁盘满了", "cites": []}
        status, body = ask.handle(self.root, {"q": "磁盘", "mode": "command"})
        self.assertEqual(status, 200)
        self.assertTrue(body["refused"])
        self.assertEqual(body["mode"], "command")
        self.fake.reply = {"answer": "inode 耗尽",
                           "cites": [{"id": "2026-11-04-disk", "seq": 1}]}
        status, body = ask.handle(self.root, {"q": "磁盘"})
        self.assertFalse(body["refused"])
        self.assertEqual(body["mode"], "")

    def test_unknown_mode_echoed_empty(self):
        status, body = ask.handle(self.root, {"q": "磁盘", "mode": "不存在的模式"})
        self.assertEqual(status, 200)
        self.assertEqual(body["mode"], "")


class TestChatReplyShape(AiCase):
    def test_chat_returns_finish(self):
        reply = client.chat([{"role": "user", "content": "hi"}])
        self.assertEqual(set(reply), {"content", "usage", "finish"})
        self.assertEqual(reply["finish"], "stop")


class TestAskMaxTokens(AiCase):
    """输出预算按模式分派：骨架越复杂给得越多，避免回答在 JSON 字符串中间被截断。"""

    def setUp(self):
        AiCase.setUp(self)
        self.add("2026-11-04-disk", "磁盘 inode 打满", "根分区 inode 耗尽 磁盘")
        self.fake.reply = {"answer": "inode 耗尽",
                           "cites": [{"id": "2026-11-04-disk", "seq": 1}]}

    def _sent(self, payload):
        status, body = ask.handle(self.root, payload)
        self.assertEqual(status, 200, body)
        return self.fake.requests[-1]["max_tokens"]

    def test_diagnose_sends_1600(self):
        self.assertEqual(self._sent({"q": "磁盘", "mode": "diagnose"}), 1600)

    def test_runbook_sends_1600(self):
        self.assertEqual(self._sent({"q": "磁盘", "mode": "runbook"}), 1600)

    def test_command_sends_900(self):
        self.assertEqual(self._sent({"q": "磁盘", "mode": "command"}), 900)

    def test_qa_and_default_send_512(self):
        self.assertEqual(self._sent({"q": "磁盘", "mode": "qa"}), 512)
        self.assertEqual(self._sent({"q": "磁盘"}), 512)
        self.assertEqual(self._sent({"q": "磁盘", "mode": "不存在的模式"}), 512)


TRUNCATED_CONTENT = ('{"answer": "初步判断：Jenkins 部署要留意 inode 与并发", '
                     '"cites": [{"id": "2026-11-04-di')


class TestAskTruncation(AiCase):
    def setUp(self):
        AiCase.setUp(self)
        self.add("2026-11-04-disk", "磁盘 inode 打满", "根分区 inode 耗尽 磁盘")

    def test_length_finish_reports_truncation(self):
        self.fake.finish = "length"
        self.fake.render = lambda _reply: TRUNCATED_CONTENT
        status, body = ask.handle(self.root, {"q": "磁盘", "mode": "diagnose"})
        self.assertEqual(status, 200, body)
        self.assertTrue(body["refused"])
        self.assertEqual(body["answer"], "")
        self.assertIn("截断", body["reason"])
        self.assertIn("1600", body["reason"])

    def test_unparsable_with_stop_keeps_parse_error(self):
        self.fake.render = lambda _reply: TRUNCATED_CONTENT  # finish 保持 stop
        status, body = ask.handle(self.root, {"q": "磁盘", "mode": "diagnose"})
        self.assertEqual(status, 200, body)
        self.assertTrue(body["refused"])
        self.assertIn("模型响应不可解析", body["reason"])
        self.assertNotIn("截断", body["reason"])


class TestModeSkeletons(unittest.TestCase):
    """三种行动模式必须锁定前端可结构化渲染的固定骨架。"""

    def test_diagnose_skeleton(self):
        system = ask._system_prompt("diagnose")
        for word in ("初步判断：", "###", "目的：", "判断：", "围栏", "```",
                     "24", "需确认", "反引号"):
            self.assertIn(word, system)
        self.assertTrue(system.startswith(ask.PROMPT))

    def test_command_skeleton(self):
        system = ask._system_prompt("command")
        for word in ("风险：", "回滚：", "- 参数：作用", "围栏", "```"):
            self.assertIn(word, system)

    def test_runbook_skeleton(self):
        system = ask._system_prompt("runbook")
        for word in ("- [ ]", "验收：", "回滚：", "围栏", "```"):
            self.assertIn(word, system)

    def test_qa_semantics_unchanged(self):
        system = ask._system_prompt("qa")
        for word in ("结论先行", "引号标出原话"):
            self.assertIn(word, system)
        self.assertNotIn("###", system)

    def test_four_mode_systems_distinct(self):
        systems = [ask._system_prompt(mode)
                   for mode in ("qa", "diagnose", "command", "runbook")]
        self.assertEqual(len(set(systems)), 4)
        self.assertEqual(len({len(text) for text in systems}), 4)
        for text in systems:
            self.assertGreater(len(text), len(ask.PROMPT))


class TestBudget(AiCase):
    def test_third_call_rejected(self):
        ids = [self.add("2026-11-04-b%d" % i, "磁盘 条目 %d" % i, "磁盘 inode %d" % i)
               for i in range(3)]
        replies = [{"tldr": ["磁盘 inode"], "keywords": ["磁盘"], "cause": "磁盘",
                    "cites": [entry_id]} for entry_id in ids]
        with mock.patch.dict(os.environ, {"KB_AI_BUDGET": "2"}):
            for index, entry_id in enumerate(ids):
                self.fake.reply = replies[index]
                status, body = summarize.handle(self.root, {"id": entry_id})
                if index < 2:
                    self.assertEqual(status, 200, body)
                else:
                    self.assertEqual(status, 429)
                    self.assertEqual(body["error"], "超出今日预算")
        usage = os.path.join(client.derived_dir(self.root), "usage.jsonl")
        with open(usage, encoding="utf-8") as handle:
            lines = [json.loads(line) for line in handle if line.strip()]
        self.assertEqual(len(lines), 3)
        self.assertEqual([row["counted"] for row in lines], [True, True, False])


class TestFailures(AiCase):
    def test_500_retries_three_times_then_502(self):
        entry_id = self.add()
        self.fake.status = 500
        status, body = summarize.handle(self.root, {"id": entry_id})
        self.assertEqual(status, 502)
        self.assertEqual(body["error"], "模型调用失败")
        self.assertEqual(len(self.fake.requests), 3)  # 3 次尝试

    def test_timeout_then_502(self):
        entry_id = self.add()
        self.fake.delay = 1.0
        with mock.patch.dict(os.environ, {"KB_AI_TIMEOUT": "0.2"}):
            status, body = summarize.handle(self.root, {"id": entry_id})
        self.assertEqual(status, 502)
        self.assertEqual(len(self.fake.requests), 3)
        self.assertEqual(os.path.exists(os.path.join(client.derived_dir(self.root), "usage.jsonl")), True)


class TestArtifacts(AiCase):
    def test_vault_untouched_and_derived_created(self):
        entry_id = self.add()
        path = store.find_path(self.root, entry_id)
        before = os.stat(path).st_mtime_ns
        self.fake.reply = {"tldr": ["磁盘 inode"], "keywords": ["磁盘"],
                           "cause": "磁盘", "cites": [entry_id]}
        summarize.handle(self.root, {"id": entry_id})
        ask.handle(self.root, {"q": "磁盘"})
        self.assertEqual(os.stat(path).st_mtime_ns, before)  # 条目未被改写
        derived = os.path.join(self.root, "_derived")
        self.assertTrue(os.path.isdir(derived))
        self.assertEqual(oct(os.stat(derived).st_mode & 0o777), "0o700")
        self.assertTrue(os.path.isfile(os.path.join(derived, "digest", entry_id + ".md")))
        self.assertTrue(os.path.isfile(os.path.join(derived, "usage.jsonl")))

    def test_status_fields(self):
        from ai import status as ai_status
        code, payload = ai_status(self.root)
        self.assertEqual(code, 200)
        self.assertEqual(set(payload), {"enabled", "model", "base", "key_present",
                                        "budget_used_today", "budget_limit"})
        self.assertTrue(payload["enabled"])
        self.assertEqual(payload["model"], "fake-model")
        self.assertEqual(payload["budget_limit"], 200)


class TestRoutes(AiCase):
    def test_handlers_registered(self):
        entry_id = self.add()
        self.fake.reply = {"tldr": ["磁盘 inode"], "keywords": ["磁盘"],
                           "cause": "磁盘", "cites": [entry_id]}
        code, payload = api.ai_status(self.root)
        self.assertEqual(code, 200)
        code, payload = api.ai_summarize(self.root, {"id": entry_id})
        self.assertEqual(code, 200)
        self.assertTrue(payload["ok"])
        code, payload = api.ai_ask(self.root, {"q": "磁盘"})
        self.assertEqual(code, 200)


if __name__ == "__main__":
    unittest.main()
