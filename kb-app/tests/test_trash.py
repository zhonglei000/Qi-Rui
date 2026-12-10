"""S20：回收站列表与恢复（契约 §4.11）。"""

import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import api, store  # noqa: E402


class TrashCase(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="kbv-trash-")
        store.ensure_vault(self.root)
        self._index = mock.patch.dict(
            os.environ, {"KB_INDEX_PATH": os.path.join(self.root, "_index", "index.db")})
        self._index.start()

    def tearDown(self):
        self._index.stop()
        shutil.rmtree(self.root, ignore_errors=True)

    def create(self, title="磁盘 inode 打满", type_="incident", body="正文"):
        status, payload = api.create_entry(self.root, {"type": type_, "title": title,
                                                       "body": body})
        self.assertEqual(status, 201)
        return payload["id"]

    def delete(self, entry_id):
        status, payload = api.delete_entry(self.root, entry_id)
        self.assertEqual(status, 200, payload)
        return payload["trashed"]


class TestTrash(TrashCase):
    def test_list_after_delete(self):
        entry_id = self.create()
        trashed = self.delete(entry_id)
        status, payload = api.trash_list(self.root)
        self.assertEqual(status, 200)
        items = payload["items"]
        self.assertEqual(len(items), 1)
        item = items[0]
        self.assertEqual(item["path"], trashed)
        self.assertEqual(item["id"], entry_id)
        self.assertEqual(item["title"], "磁盘 inode 打满")
        self.assertEqual(item["type"], "incident")
        self.assertRegex(item["deleted_on"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertGreater(item["size"], 0)

    def test_restore_puts_file_back(self):
        entry_id = self.create()
        trashed = self.delete(entry_id)
        self.assertNotIn(entry_id, [row["id"] for row in api.entries(self.root, {})[1]["entries"]])
        status, payload = api.trash_restore(self.root, {"path": trashed})
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["id"], entry_id)
        path = os.path.join(self.root, *payload["path"].split("/"))
        self.assertTrue(os.path.isfile(path))
        self.assertFalse(os.path.exists(os.path.join(self.root, *trashed.split("/"))))
        ids = [row["id"] for row in api.entries(self.root, {})[1]["entries"]]
        self.assertIn(entry_id, ids)
        self.assertEqual(api.trash_list(self.root)[1]["items"], [])

    def test_restore_same_name_gets_suffix(self):
        entry_id = self.create()
        trashed = self.delete(entry_id)
        # 直接占回同一个 id（用 make_id 会拿到 -2 之类的新 id，测不到同名分支）
        store.write_entry(self.root, entry_id, {
            "id": entry_id, "type": "incident", "title": "占位同名条目",
            "date": "2026-11-06", "updated": "2026-11-06", "tags": [], "systems": [],
            "related": []}, "占位正文")
        status, payload = api.trash_restore(self.root, {"path": trashed})
        self.assertEqual(status, 200, payload)
        self.assertNotEqual(payload["id"], entry_id)
        self.assertTrue(payload["id"].endswith("-1"), payload["id"])
        meta, _body = store.read_entry(os.path.join(self.root, *payload["path"].split("/")))
        self.assertEqual(meta["id"], payload["id"])  # front-matter 跟着改，保持一致

    def test_non_trash_path_is_400(self):
        for bad in ("../../etc/passwd", "/etc/passwd", "10-incidents/x.md",
                    "_trash/../../etc/passwd", ""):
            status, payload = api.trash_restore(self.root, {"path": bad})
            self.assertEqual(status, 400, bad)
            self.assertIn("error", payload)

    def test_missing_file_is_404(self):
        status, payload = api.trash_restore(self.root, {"path": "_trash/2026-11-05/nope.md"})
        self.assertEqual(status, 404)
        self.assertEqual(payload["error"], "文件不存在")

    def test_restore_creates_missing_directory(self):
        entry_id = self.create("目录测试", type_="change")
        trashed = self.delete(entry_id)
        # 删掉整个 change 目录树，恢复时应自动重建
        shutil.rmtree(os.path.join(self.root, "30-changes"), ignore_errors=True)
        status, payload = api.trash_restore(self.root, {"path": trashed})
        self.assertEqual(status, 200, payload)
        self.assertTrue(os.path.isfile(os.path.join(self.root, *payload["path"].split("/"))))


if __name__ == "__main__":
    unittest.main()
