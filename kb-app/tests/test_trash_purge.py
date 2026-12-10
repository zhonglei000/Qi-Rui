"""P1 · 回收站彻底删除（契约 §4.18）与路由 / 鉴权回归。"""

import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import api, store  # noqa: E402
from server import main as server_main  # noqa: E402


class PurgeCase(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="kbv-purge-")
        store.ensure_vault(self.root)
        self._index = mock.patch.dict(
            os.environ, {"KB_INDEX_PATH": os.path.join(self.root, "_index", "index.db")})
        self._index.start()

    def tearDown(self):
        self._index.stop()
        shutil.rmtree(self.root, ignore_errors=True)

    def create(self, title="回收站条目", folder=""):
        payload = {"type": "incident", "title": title, "body": "正文"}
        if folder:
            payload["folder"] = folder
        status, created = api.create_entry(self.root, payload)
        self.assertEqual(status, 201, created)
        return created["id"]

    def delete(self, entry_id):
        status, payload = api.delete_entry(self.root, entry_id)
        self.assertEqual(status, 200, payload)
        return payload["trashed"]

    def trash_file(self, rel):
        return os.path.join(self.root, *rel.split("/"))

    def items(self):
        status, payload = api.trash_list(self.root)
        self.assertEqual(status, 200)
        return payload["items"]


class TestPurgeList(PurgeCase):
    def test_list_item_carries_frontend_fields(self):
        entry_id = self.create("inode 打满", folder="运维/Linux")
        trashed = self.delete(entry_id)
        items = self.items()
        self.assertEqual(len(items), 1)
        item = items[0]
        for key in ("path", "id", "title", "type", "folder", "deleted_at", "size", "mtime"):
            self.assertIn(key, item, key)
        self.assertEqual(item["path"], trashed)
        self.assertEqual(item["id"], entry_id)
        self.assertEqual(item["title"], "inode 打满")
        self.assertEqual(item["type"], "incident")
        self.assertEqual(item["folder"], "运维/Linux")
        self.assertRegex(item["deleted_at"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertEqual(item["deleted_at"], trashed.split("/")[1])
        self.assertGreater(item["size"], 0)
        self.assertGreater(item["mtime"], 0)

    def test_unparsable_item_still_listed_with_empty_folder(self):
        day = os.path.join(self.root, store.TRASH_DIR, "2026-12-01")
        os.makedirs(day, exist_ok=True)
        with open(os.path.join(day, "broken.md"), "w", encoding="utf-8") as handle:
            handle.write("没有 front-matter 的正文")
        items = self.items()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["folder"], "")
        self.assertEqual(items[0]["deleted_at"], "2026-12-01")


class TestPurgeSingle(PurgeCase):
    def test_purge_removes_file_and_row(self):
        entry_id = self.create()
        trashed = self.delete(entry_id)
        self.assertEqual(len(self.items()), 1)
        status, payload = api.trash_purge(self.root, {"path": trashed})
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["ok"], True)
        self.assertEqual(payload["removed"], 1)
        self.assertEqual(payload["failed"], [])
        self.assertEqual(payload["path"], trashed)
        self.assertFalse(os.path.exists(self.trash_file(trashed)))
        self.assertEqual(self.items(), [])

    def test_traversal_path_is_rejected_and_file_kept(self):
        entry_id = self.create()
        trashed = self.delete(entry_id)
        for bad in ("../../etc/passwd", "/etc/passwd", "_trash/../../../etc/passwd",
                    "10-incidents/x.md", "_trash"):
            status, payload = api.trash_purge(self.root, {"path": bad})
            self.assertEqual(status, 400, bad)
            self.assertIn("error", payload)
        self.assertTrue(os.path.isfile(self.trash_file(trashed)))

    def test_missing_path_is_404(self):
        status, payload = api.trash_purge(self.root, {"path": "_trash/2026-11-05/nope.md"})
        self.assertEqual(status, 404)
        self.assertEqual(payload["error"], "文件不存在")

    def test_non_md_is_rejected_and_file_kept(self):
        day = os.path.join(self.root, store.TRASH_DIR, "2026-12-02")
        os.makedirs(day, exist_ok=True)
        keep = os.path.join(day, "notes.txt")
        with open(keep, "w", encoding="utf-8") as handle:
            handle.write("不是笔记")
        status, payload = api.trash_purge(self.root, {"path": "_trash/2026-12-02/notes.txt"})
        self.assertEqual(status, 400, payload)
        self.assertEqual(payload["field"], "path")
        self.assertTrue(os.path.isfile(keep))

    def test_payload_must_pick_path_or_all(self):
        for body in ({}, {"all": False}, {"all": "true"}, {"path": ""}):
            status, payload = api.trash_purge(self.root, body)
            self.assertEqual(status, 400, body)
        status, payload = api.trash_purge(self.root, ["path"])
        self.assertEqual(status, 400, payload)
        entry_id = self.create()
        trashed = self.delete(entry_id)
        status, _payload = api.trash_purge(self.root, {"path": trashed, "all": True})
        self.assertEqual(status, 400)
        self.assertTrue(os.path.isfile(self.trash_file(trashed)))
        # 空 path + all:true 是合法的「清空」（空回收站 → removed 0）
        status, payload = api.trash_purge(self.root, {"path": "", "all": True})
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["removed"], 1)


class TestPurgeAll(PurgeCase):
    def test_purge_all_empties_trash_and_date_dirs(self):
        for idx in range(3):
            self.delete(self.create("条目 %d" % idx))
        self.assertEqual(len(self.items()), 3)
        status, payload = api.trash_purge(self.root, {"all": True})
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["ok"], True)
        self.assertEqual(payload["removed"], 3)
        self.assertEqual(payload["failed"], [])
        self.assertEqual(self.items(), [])
        trash_dir = os.path.join(self.root, store.TRASH_DIR)
        self.assertEqual(os.listdir(trash_dir), [])

    def test_purge_all_without_trash_dir_is_zero(self):
        shutil.rmtree(os.path.join(self.root, store.TRASH_DIR), ignore_errors=True)
        status, payload = api.trash_purge(self.root, {"all": True})
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["removed"], 0)
        self.assertEqual(payload["failed"], [])


class TestRestoreRegression(PurgeCase):
    def test_restore_still_works(self):
        entry_id = self.create("恢复回归")
        trashed = self.delete(entry_id)
        status, payload = api.trash_restore(self.root, {"path": trashed})
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["id"], entry_id)
        self.assertTrue(os.path.isfile(self.trash_file(payload["path"])))
        self.assertFalse(os.path.exists(self.trash_file(trashed)))
        self.assertEqual(self.items(), [])


class _RouteHandler(server_main.Handler):
    """只测 _handle_api 的分派，不碰 socket（_json/_fail 收集结果）。"""

    def __init__(self, root, body):
        self.vault = root
        self._body = body
        self.sent = []

    def _json(self, result):
        self.sent.append(result)

    def _fail(self, status, message, detail="", field=None):
        self.sent.append(api.err(status, message, detail, field))

    def _json_body(self):
        return self._body


class TestPurgeRoute(PurgeCase):
    def call(self, method, path, body=None):
        handler = _RouteHandler(self.root, {} if body is None else body)
        handler._handle_api(method, path, {}, self.root)
        self.assertEqual(len(handler.sent), 1)
        return handler.sent[0]

    def test_purge_is_post_only(self):
        for method in ("GET", "HEAD", "PUT", "DELETE"):
            self.assertEqual(self.call(method, "/api/trash/purge")[0], 405, method)

    def test_purge_route_deletes(self):
        trashed = self.delete(self.create())
        status, payload = self.call("POST", "/api/trash/purge", {"path": trashed})
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["removed"], 1)
        self.assertFalse(os.path.exists(self.trash_file(trashed)))

    def test_trash_routes_unchanged(self):
        self.assertEqual(self.call("GET", "/api/trash")[0], 200)
        self.assertEqual(self.call("GET", "/api/trash/restore")[0], 405)
        self.assertEqual(self.call("POST", "/api/trash")[0], 405)

    def test_purge_requires_auth(self):
        self.assertTrue(server_main._kb_needs_auth("/api/trash/purge"))
        self.assertTrue(server_main._kb_needs_auth("/api/trash"))
        self.assertTrue(server_main._kb_needs_auth("/api/wechat/bookmarklet-info"))


if __name__ == "__main__":
    unittest.main()
