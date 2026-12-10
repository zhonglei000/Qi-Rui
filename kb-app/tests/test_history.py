"""S20：版本历史（契约 §4.11）。"""

import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import api, store  # noqa: E402


class HistoryCase(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="kbv-hist-")
        store.ensure_vault(self.root)
        self._index = mock.patch.dict(
            os.environ, {"KB_INDEX_PATH": os.path.join(self.root, "_index", "index.db")})
        self._index.start()
        status, payload = api.create_entry(self.root, {
            "type": "incident", "title": "磁盘 inode 打满", "body": "第一版正文"})
        self.entry_id = payload["id"]

    def tearDown(self):
        self._index.stop()
        shutil.rmtree(self.root, ignore_errors=True)

    def update(self, body, title=None):
        patch = {"body": body}
        if title:
            patch["meta"] = {"title": title}
        return api.update_entry(self.root, self.entry_id, patch)

    def history(self):
        status, payload = api.entry_history(self.root, self.entry_id)
        self.assertEqual(status, 200)
        return payload["items"]


class TestHistory(HistoryCase):
    def test_three_updates_leave_three_versions(self):
        for text in ("第二版正文", "第三版正文", "第四版正文"):
            self.assertEqual(self.update(text)[0], 200)
        items = self.history()
        self.assertEqual(len(items), 3)
        self.assertEqual([item["ts"] for item in items], sorted([item["ts"] for item in items],
                                                               reverse=True))
        for item in items:
            self.assertGreater(item["size"], 0)
            self.assertGreater(item["chars"], 0)
            self.assertEqual(item["title"], "磁盘 inode 打满")

    def test_history_capped_at_twenty(self):
        for index in range(25):
            self.update("正文 %d" % index)
        self.assertEqual(len(self.history()), 20)

    def test_read_one_version(self):
        self.update("第二版正文")
        items = self.history()
        ts = items[0]["ts"]
        status, payload = api.entry_history_version(self.root, self.entry_id, ts)
        self.assertEqual(status, 200)
        self.assertEqual(payload["body"], "第一版正文")  # 快照存的是被覆盖前的旧内容
        self.assertEqual(payload["meta"]["id"], self.entry_id)

    def test_revert_restores_and_backs_up_current(self):
        self.update("第二版正文")
        self.update("第三版正文")
        items = self.history()
        oldest = items[-1]["ts"]  # 最早的一份 = 第一版
        status, payload = api.entry_revert(self.root, self.entry_id, {"ts": oldest})
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["restored_from"], oldest)
        meta, body = store.read_entry(store.find_path(self.root, self.entry_id))
        self.assertEqual(body, "第一版正文")
        self.assertEqual(len(self.history()), 3)  # 2 次更新 + revert 前的备份

    def test_revert_with_bad_ts(self):
        self.assertEqual(api.entry_revert(self.root, self.entry_id, {"ts": "../../etc/passwd"})[0], 400)
        self.assertEqual(api.entry_revert(self.root, self.entry_id, {"ts": "20990101-000000"})[0], 404)
        self.assertEqual(api.entry_revert(self.root, self.entry_id, {})[0], 400)

    def test_history_version_traversal_is_400(self):
        for ts in ("../2026", "../../etc/passwd", "..%2f..%2fetc%2fpasswd", ""):
            status, payload = api.entry_history_version(self.root, self.entry_id, ts)
            self.assertIn(status, (400, 404), ts)

    def test_unknown_entry_is_404(self):
        self.assertEqual(api.entry_history(self.root, "no-such-entry")[0], 404)

    def test_snapshot_failure_does_not_block_save(self):
        blocker = os.path.join(self.root, "_derived", "history", self.entry_id)
        os.makedirs(os.path.dirname(blocker), exist_ok=True)
        with open(blocker, "w", encoding="utf-8") as handle:  # 用同名文件顶掉目录
            handle.write("not a directory")
        status, _payload = self.update("写入仍然成功")
        self.assertEqual(status, 200)
        _meta, body = store.read_entry(store.find_path(self.root, self.entry_id))
        self.assertEqual(body, "写入仍然成功")

    def test_permissions(self):
        self.update("第二版正文")
        directory = store.history_dir(self.root, self.entry_id)
        self.assertEqual(oct(os.stat(directory).st_mode & 0o777), "0o700")
        for name in os.listdir(directory):
            self.assertEqual(oct(os.stat(os.path.join(directory, name)).st_mode & 0o777), "0o600")

    def test_same_second_collision_gets_suffix(self):
        with mock.patch.object(store.time, "strftime", return_value="20260101-000000"):
            self.update("第二版正文")
            self.update("第三版正文")
        names = sorted(os.listdir(store.history_dir(self.root, self.entry_id)))
        self.assertIn("20260101-000000.md", names)
        self.assertIn("20260101-000000-1.md", names)


if __name__ == "__main__":
    unittest.main()
