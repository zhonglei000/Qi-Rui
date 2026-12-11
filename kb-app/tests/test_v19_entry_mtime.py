"""v19 BE-5：GET /api/entry/<id> 顶层返回服务端文件 mtime（秒）。"""

import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import api, store  # noqa: E402


def meta_for(entry_id, type_, title, date_str):
    return {"id": entry_id, "type": type_, "title": title, "date": date_str,
            "updated": date_str, "tags": [], "systems": [], "related": []}


class Base(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="kbv-v19m-")
        store.ensure_vault(self.root)
        self._index = mock.patch.dict(
            os.environ, {"KB_INDEX_PATH": os.path.join(self.root, "_index", "index.db")})
        self._index.start()

    def tearDown(self):
        self._index.stop()
        shutil.rmtree(self.root, ignore_errors=True)

    def seed(self, entry_id, type_, title, body, date_str="2026-12-10"):
        path = store.path_for(self.root, entry_id, type_, date_str)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        data = store.render_document(meta_for(entry_id, type_, title, date_str),
                                     body).encode("utf-8")
        with open(path, "wb") as handle:
            handle.write(data)
        return path

    def get(self, entry_id):
        return api.get_entry(self.root, entry_id)


class TestEntryMtime(Base):
    def test_top_level_mtime_is_positive_int(self):
        self.seed("m1", "scratch", "标题", "正文\n")
        status, payload = self.get("m1")
        self.assertEqual(status, 200)
        self.assertIsInstance(payload["mtime"], int)
        self.assertGreater(payload["mtime"], 0)

    def test_mtime_equals_server_file_mtime(self):
        path = self.seed("m2", "scratch", "标题", "正文\n")
        status, payload = self.get("m2")
        self.assertEqual(status, 200)
        self.assertEqual(payload["mtime"], int(os.path.getmtime(path)))

    def test_mtime_tracks_external_utime(self):
        path = self.seed("m3", "scratch", "标题", "正文\n")
        before = int(os.path.getmtime(path))
        os.utime(path, (before + 10, before + 10))
        status, payload = self.get("m3")
        self.assertEqual(status, 200)
        self.assertEqual(payload["mtime"], before + 10)

    def test_missing_entry_404_without_mtime(self):
        status, payload = self.get("nope")
        self.assertEqual(status, 404)
        self.assertNotIn("mtime", payload)


if __name__ == "__main__":
    unittest.main()
