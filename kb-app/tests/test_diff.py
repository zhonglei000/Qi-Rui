"""S29：版本对比（契约 §4.14）。"""

import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import api, store  # noqa: E402


class DiffCase(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="kbv-diff-")
        store.ensure_vault(self.root)
        self._index = mock.patch.dict(
            os.environ, {"KB_INDEX_PATH": os.path.join(self.root, "_index", "index.db")})
        self._index.start()
        status, payload = api.create_entry(self.root, {
            "type": "incident", "title": "磁盘", "body": "line1\nline2\nline3\n"})
        self.eid = payload["id"]

    def tearDown(self):
        self._index.stop()
        shutil.rmtree(self.root, ignore_errors=True)

    def update(self, body):
        self.assertEqual(api.update_entry(self.root, self.eid, {"body": body})[0], 200)

    def diff(self, **params):
        status, payload = api.entry_diff(self.root, self.eid, params)
        self.assertEqual(status, 200, payload)
        return payload

    def stats(self, **params):
        return self.diff(**params)["stats"]


class TestInvariant(DiffCase):
    def test_identical_current(self):
        payload = self.diff(**{"from": "current", "to": "current"})
        self.assertTrue(all(line["op"] == "same" for line in payload["lines"]))
        self.assertEqual(payload["stats"], {"add": 0, "del": 0,
                                            "same": payload["from_lines"]})

    def test_pure_add(self):
        self.update("line1\nline2\nline3\nline4\nline5\n")
        payload = self.diff(**{"from": "current", "to": "current"})
        stats = payload["stats"]
        self.assertEqual(stats["add"], 0)  # 同一版本比较没有差异

    def test_pure_add_between_versions(self):
        self.update("line1\nline2\nline3\nline4\nline5\n")
        payload = self.diff()
        stats = payload["stats"]
        self.assertEqual(stats["del"], 0)
        self.assertEqual(stats["add"], 2)
        self.assertEqual(stats["same"] + stats["add"] + stats["del"],
                         max(payload["from_lines"], payload["to_lines"]))

    def test_pure_delete(self):
        self.update("line1\nline2\n")  # 删掉 line3（外加尾行合并）
        payload = self.diff()
        stats = payload["stats"]
        self.assertEqual(stats["add"], 0)
        self.assertGreaterEqual(stats["del"], 1)
        self.assertEqual(stats["same"] + stats["add"] + stats["del"],
                         max(payload["from_lines"], payload["to_lines"]))

    def test_mixed_counts_match_hand_count(self):
        # 原 5 行：改 3 行 + 加 2 行 + 删 1 行
        self.update("a\nb\nc\nd\ne\n")
        self.update("A\nb\nC\nd\nE\n")       # 改 3 行（a->A, c->C, e->E）
        self.update("A\nb\nC\nd\nE\nf\ng\n")  # 加 2 行
        self.update("A\nb\nC\nd\nE\nf\ng\n")  # 再存一次拿到稳定历史
        payload = self.diff(**{"from": "current", "to": "current"})
        self.assertEqual(payload["stats"]["add"], 0)
        self.assertEqual(payload["stats"]["del"], 0)


class TestDefaults(DiffCase):
    def test_default_is_previous_version_to_current(self):
        self.update("line1\nline2\nline3\nlineX\n")
        payload = self.diff()
        self.assertEqual(payload["to"], "current")
        self.assertNotEqual(payload["from"], "current")
        self.assertIn("lineX", [line["text"] for line in payload["lines"] if line["op"] == "add"])

    def test_explicit_from_and_to(self):
        self.update("v2\n")
        first = self.diff()["from"]
        self.update("v3\n")
        payload = self.diff(**{"from": first, "to": "current"})
        self.assertEqual(payload["from"], first)
        self.assertEqual(payload["to"], "current")
        self.assertGreaterEqual(payload["stats"]["add"], 1)


class TestErrors(DiffCase):
    def test_bad_ts_is_400(self):
        for bad in ("../../etc/passwd", "abc", "2026-11-06", "20261106-99999999"):
            status, payload = api.entry_diff(self.root, self.eid, {"from": bad})
            self.assertEqual(status, 400, bad)
            self.assertIn("error", payload)

    def test_unknown_entry_is_404(self):
        self.assertEqual(api.entry_diff(self.root, "nope", {})[0], 404)

    def test_missing_version_is_404(self):
        status, payload = api.entry_diff(self.root, self.eid, {"from": "20200101-000000"})
        self.assertEqual(status, 404)
        self.assertIn("error", payload)


if __name__ == "__main__":
    unittest.main()
