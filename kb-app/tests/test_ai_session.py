"""v19 BE-2：AI 会话存储 / 引用版本绑定 / 缺失信息（全部用假 client，真实调用 0 次）。"""

import hashlib
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ai import ask, client, session  # noqa: E402
from server import store  # noqa: E402

ENTRY = "2026-11-04-disk"
QUESTION = "磁盘 inode 打满怎么办"


class FakeChat(object):
    """记录每次送出的 messages，返回固定 JSON 答案（不联网、不计费）。"""

    def __init__(self):
        self.calls = []
        self.reply = {"answer": "inode 耗尽导致写入失败",
                      "cites": [{"id": ENTRY, "seq": 1}]}

    def __call__(self, messages, max_tokens=512, temperature=None):
        self.calls.append({"messages": messages, "max_tokens": max_tokens})
        return {"content": json.dumps(self.reply, ensure_ascii=False),
                "usage": {"total_tokens": 20}, "finish": "stop"}

    def history_messages(self):
        return [item["content"] for item in self.calls[-1]["messages"][1:]
                if item.get("role") == "system"]


class SessionCase(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="kbv-sess-")
        store.ensure_vault(self.root)
        self.state = tempfile.mkdtemp(prefix="kbv-state-")
        self.env = mock.patch.dict(os.environ, {
            "KB_AI_KEY": "test-key",
            "KB_STATE_DIR": self.state,
            "KB_AI_BUDGET": "200",
            "KB_AI_KEY_FILE": "/tmp/definitely-no-such-ai-token",
            "KB_INDEX_PATH": os.path.join(self.root, "_index", "index.db"),
        })
        self.env.start()
        self.fake = FakeChat()
        self._chat = mock.patch.object(client, "chat", self.fake)
        self._chat.start()
        self.add()

    def tearDown(self):
        self._chat.stop()
        self.env.stop()
        shutil.rmtree(self.root, ignore_errors=True)
        shutil.rmtree(self.state, ignore_errors=True)

    def add(self, entry_id=ENTRY, title="磁盘 inode 打满",
            body="根分区 inode 耗尽，df -i 100%，写入失败 磁盘 inode"):
        store.write_entry(self.root, entry_id, {
            "id": entry_id, "type": "incident", "title": title,
            "date": "2026-11-04", "updated": "2026-11-04",
            "tags": ["磁盘"], "systems": ["jumpbox"], "related": [],
        }, body)
        return entry_id

    def ask(self, question=QUESTION, sid=None, **extra):
        payload = {"q": question}
        if sid:
            payload["session_id"] = sid
        payload.update(extra)
        status, body = ask.handle(self.root, payload)
        self.assertEqual(status, 200, body)
        return body

    def session_file(self, sid):
        return os.path.join(session.state_dir(), sid + ".json")

    def read_session(self, sid):
        with open(self.session_file(sid), "r", encoding="utf-8") as handle:
            return json.load(handle)


class TestSessionStore(SessionCase):
    def test_first_ask_creates_session_file(self):
        body = self.ask()
        sid = body["session_id"]
        self.assertEqual(len(sid), 16)
        self.assertTrue(session.valid_id(sid))
        self.assertEqual(body["turn"], 1)
        self.assertEqual(body["history_turns"], 0)
        self.assertTrue(os.path.isfile(self.session_file(sid)))
        data = self.read_session(sid)
        self.assertEqual(set(data), {"id", "updated", "turns", "turn"})
        self.assertEqual((data["id"], len(data["turns"]), data["turn"]), (sid, 1, 1))
        turn = data["turns"][0]
        self.assertEqual(set(turn), {"q", "answer", "cites", "ids", "missing", "at"})
        self.assertEqual(turn["ids"], [ENTRY])

    def test_three_turns_share_session_and_carry_history(self):
        first = self.ask("磁盘 inode 打满怎么办")
        second = self.ask("inode 打满 磁盘", first["session_id"])
        # 第二轮送出的是「第一轮问题 + 第一轮 answer 前 600 字 + 第一轮条目 id」
        texts = self.fake.history_messages()
        self.assertEqual(len(texts), 1)
        self.assertIn("磁盘 inode 打满怎么办", texts[0])
        self.assertIn("inode 耗尽导致写入失败", texts[0])
        self.assertIn(ENTRY, texts[0])
        third = self.ask("写入失败 磁盘 inode", second["session_id"])
        self.assertEqual([first["turn"], second["turn"], third["turn"]], [1, 2, 3])
        self.assertEqual(first["session_id"], third["session_id"])
        self.assertEqual([first["history_turns"], second["history_turns"],
                          third["history_turns"]], [0, 1, 2])
        # 第三轮同时带上第 1、2 轮，时序旧→新
        texts = self.fake.history_messages()
        self.assertEqual(len(texts), 2)
        self.assertIn("磁盘 inode 打满怎么办", texts[0])
        self.assertIn("inode 打满 磁盘", texts[1])
        # 上文是额外的 system 消息，用户消息仍在最后
        self.assertEqual(self.fake.calls[-1]["messages"][0]["role"], "system")
        self.assertEqual(self.fake.calls[-1]["messages"][-1]["role"], "user")

    def test_history_keeps_only_three_turns_and_budget(self):
        self.fake.reply = {"answer": "证" * 600,
                           "cites": [{"id": ENTRY, "seq": 1}]}
        long_question = "磁盘 inode 写入失败 " * 11
        sid = ""
        for index in range(5):
            body = self.ask(long_question + " 第 %d 轮" % index, sid)
            sid = body["session_id"]
        texts = self.fake.history_messages()
        self.assertLessEqual(len(texts), ask.MAX_HISTORY_TURNS)
        self.assertLessEqual(sum(len(text) for text in texts), ask.MAX_HISTORY_CHARS)
        joined = "".join(texts)
        self.assertEqual(len(texts), 2)      # 2000 字装不下 3 轮，只保留最近 2 轮
        self.assertIn("第 3 轮", joined)      # 最新一轮一定在
        self.assertNotIn("第 1 轮", joined)   # 预算装不下的最旧一轮被丢掉
        self.assertEqual(body["history_turns"], len(texts))

    def test_outbound_history_is_redacted(self):
        sid = self.ask(QUESTION + " password=exampleHistorySecret")["session_id"]
        self.ask(sid=sid)
        self.assertTrue(self.fake.history_messages())
        sent = json.dumps(self.fake.calls[-1]["messages"], ensure_ascii=False)
        self.assertNotIn("exampleHistorySecret", sent)

    def test_explicit_history_does_not_fall_back_to_saved_context(self):
        first = self.ask(QUESTION + " 旧工单标记")
        sid = first["session_id"]
        blank = self.ask(QUESTION + " 显式清空", sid=sid, history=[])
        self.assertEqual(blank["session_id"], sid)
        self.assertEqual(blank["history_turns"], 0)
        supplied = self.ask(QUESTION, sid=sid, history=[{"q": "本地工单标记"}])
        self.assertEqual(supplied["history_turns"], 1)
        sent = json.dumps(self.fake.calls[-1]["messages"], ensure_ascii=False)
        self.assertIn("本地工单标记", sent)
        self.assertNotIn("旧工单标记", sent)
        self.assertNotIn("显式清空", sent)

        new = self.ask(QUESTION + " 新工单标记", history=[])
        self.assertNotEqual(new["session_id"], sid)
        self.assertEqual(new["turn"], 1)
        resumed = self.ask(QUESTION, sid=sid)
        self.assertEqual(resumed["session_id"], sid)
        self.assertTrue(any("旧工单标记" in text for text in self.fake.history_messages()))
        self.assertFalse(any("新工单标记" in text for text in self.fake.history_messages()))

    def test_seven_turns_keep_latest_six(self):
        sid = ""
        for index in range(7):
            body = self.ask("磁盘 inode 第 %d 轮" % index, sid)
            sid = body["session_id"]
        data = self.read_session(sid)
        self.assertEqual(len(data["turns"]), session.MAX_TURNS)
        self.assertEqual(data["turn"], 7)
        self.assertEqual(body["turn"], 7)
        self.assertEqual(data["turns"][-1]["q"], "磁盘 inode 第 6 轮")
        self.assertEqual(data["turns"][0]["q"], "磁盘 inode 第 1 轮")
        self.assertLessEqual(os.path.getsize(self.session_file(sid)), session.MAX_BYTES)


class TestCiteBinding(SessionCase):
    def test_cites_bind_version_and_alive(self):
        body = self.ask()
        cite = body["cites"][0]
        path = store.find_path(self.root, ENTRY)
        with open(path, "rb") as handle:
            expected = hashlib.sha256(handle.read()).hexdigest()[:16]
        self.assertEqual(len(cite["version"]), 16)
        self.assertEqual(cite["version"], expected)
        self.assertTrue(cite["alive"])
        self.assertEqual(cite["mtime"], int(os.path.getmtime(path)))
        self.assertEqual(cite["title"], "磁盘 inode 打满")
        for group in ("sources", "passages"):
            item = body[group][0]
            self.assertEqual(item["version"], expected, group)
            self.assertEqual(item["mtime"], cite["mtime"], group)

    def test_citation_lookup_and_followup_use_current_source(self):
        first = self.ask(QUESTION + " password=exampleHistorySecret")
        previous = first["cites"][0]["version"]

        def lookup():
            status, result = ask.citation_versions(self.root, {"ids": [ENTRY]})
            self.assertEqual(status, 200)
            return result["items"][0]

        self.assertEqual(lookup()["version"], previous)
        self.add(body="磁盘 inode 现场 新的证据 写入失败")
        fresh = lookup()
        self.assertEqual(fresh["state"], "present")
        self.assertNotEqual(fresh["version"], previous)
        followup = self.ask(sid=first["session_id"])
        self.assertEqual(followup["cites"][0]["version"], fresh["version"])
        sent = json.dumps(self.fake.calls[-1]["messages"], ensure_ascii=False)
        self.assertIn("新的证据", sent)
        self.assertNotIn("exampleHistorySecret", sent)

        os.unlink(store.find_path(self.root, ENTRY))
        self.assertEqual(lookup()["state"], "missing")
        unanswered = self.ask(sid=first["session_id"])
        self.assertTrue(unanswered["refused"])
        self.assertEqual(unanswered["cites"], [])

    def test_source_changed_during_answer_invalidates_cite(self):
        def answer_after_update(*args, **kwargs):
            self.add(body="磁盘 inode 正文已替换")
            return self.fake(*args, **kwargs)

        with mock.patch.object(client, "chat", answer_after_update):
            result = self.ask()

        self.assertTrue(result["refused"])
        self.assertEqual(result["answer"], "")
        self.assertEqual(result["cites"], [])
        self.assertEqual(result["invalid_cites"], 1)
        self.assertIn("已更新", result["reason"])

    def test_deleted_source_invalidates_cite(self):
        sid = self.ask()["session_id"]
        os.unlink(store.find_path(self.root, ENTRY))
        body = self.ask(sid=sid)
        self.assertTrue(body["refused"])
        self.assertEqual(body["answer"], "")
        self.assertEqual(body["cites"], [])
        self.assertEqual(body["reason"], "引用的源笔记已删除")
        self.assertEqual(body["invalid_cites"], 1)

    def test_rejects_answer_when_one_of_two_cited_sources_changes_or_disappears(self):
        peer = self.add("2026-11-05-net", "网络抖动", "网络抖动 磁盘 inode 打满 写入失败")
        self.fake.reply = {"answer": "旧阈值 95%，同时检查网络抖动",
                           "cites": [{"id": ENTRY, "seq": 1}, {"id": peer, "seq": 2}]}
        for change in ("none", "edit", "delete"):
            with self.subTest(change=change):
                self.add()
                def answer_with_change(*args, **kwargs):
                    if change == "edit":
                        self.add(body="磁盘 inode 打满 写入失败，阈值改为 70%")
                    if change == "delete":
                        os.unlink(store.find_path(self.root, ENTRY))
                    return self.fake(*args, **kwargs)

                with mock.patch.object(client, "chat", answer_with_change):
                    result = self.ask()

                if change == "none":
                    self.assertFalse(result["refused"])
                    self.assertEqual(len(result["cites"]), 2)
                else:
                    self.assertTrue(result["refused"])
                    self.assertEqual(result["answer"], "")
                    self.assertEqual(result["cites"], [])
                    self.assertEqual(result["invalid_cites"], 1)
                    self.assertIn("重新提问", result["reason"])
                    self.assertEqual(self.read_session(result["session_id"])["turns"][-1]["answer"], "")


class TestMissingSlots(SessionCase):
    def test_missing_lists_component_slot(self):
        self.fake.reply = {"answer": "磁盘满了", "cites": []}
        body = self.ask("报错了怎么办")
        self.assertTrue(body["refused"])
        self.assertTrue(1 <= len(body["missing"]) <= 3, body["missing"])
        self.assertTrue(any("组件" in hint for hint in body["missing"]), body["missing"])

    def test_missing_empty_on_success(self):
        body = self.ask()
        self.assertFalse(body["refused"])
        self.assertEqual(body["missing"], [])


class TestDiagnoseCorrectionRule(unittest.TestCase):
    def test_prompt_carries_correction_rule(self):
        system = ask._system_prompt("diagnose")
        self.assertIn("修正判断：", system)
        self.assertIn("没有新证据不许改判", system)
        self.assertTrue(system.startswith(ask.PROMPT))
        self.assertLessEqual(len(ask.MODE_PROMPTS["diagnose"]), 1200)
        self.assertEqual(len({len(ask._system_prompt(mode)) for mode in ask.MODE_PROMPTS}), 4)


class TestStoreModule(SessionCase):
    def test_load_guards_and_atomic_write(self):
        self.assertIsNone(session.load(self.root, ""))
        self.assertIsNone(session.load(self.root, "../../etc/passwd"))
        self.assertIsNone(session.load(self.root, "f" * 16))
        sid = session.append(self.root, "../../etc/passwd", {"q": "越权"})
        self.assertTrue(session.valid_id(sid))
        self.assertEqual(session.load(self.root, sid)["turns"][0]["q"], "越权")
        with open(self.session_file(sid), "w", encoding="utf-8") as handle:
            handle.write("{not json")
        self.assertIsNone(session.load(self.root, sid))
        leftovers = [name for name in os.listdir(session.state_dir())
                     if name.endswith(".tmp")]
        self.assertEqual(leftovers, [])

    def test_session_files_stay_out_of_vault(self):
        sid = self.ask()["session_id"]
        hits = []
        for dirpath, _dirnames, filenames in os.walk(self.root):
            hits.extend(os.path.join(dirpath, name) for name in filenames
                        if name == sid + ".json" or name == "ai-sessions")
        self.assertEqual(hits, [])
        self.assertTrue(self.session_file(sid).startswith(session.state_dir()))
        self.assertIn(os.path.join(self.state, "ai-sessions"), self.session_file(sid))


if __name__ == "__main__":
    unittest.main()
