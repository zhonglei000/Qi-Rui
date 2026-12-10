"""S22：双向链接（出链 / 反链）契约 §4.12。"""

import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import api, store  # noqa: E402


class LinksCase(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="kbv-links-")
        store.ensure_vault(self.root)
        self._index = mock.patch.dict(
            os.environ, {"KB_INDEX_PATH": os.path.join(self.root, "_index", "index.db")})
        self._index.start()

    def tearDown(self):
        self._index.stop()
        shutil.rmtree(self.root, ignore_errors=True)

    def add(self, entry_id, title, body, type_="incident"):
        store.write_entry(self.root, entry_id, {
            "id": entry_id, "type": type_, "title": title, "date": "2026-11-06",
            "updated": "2026-11-06", "tags": [], "systems": [], "related": []}, body)
        return entry_id

    def links(self, entry_id):
        status, payload = api.entry_links(self.root, entry_id)
        self.assertEqual(status, 200, payload)
        return payload


class TestOutgoing(LinksCase):
    def test_by_id(self):
        self.add("2026-11-06-target", "目标条目", "正文")
        self.add("2026-11-06-src", "来源", "先看 [[2026-11-06-target]] 再动手")
        out = self.links("2026-11-06-src")["outgoing"]
        self.assertEqual(out[0]["id"], "2026-11-06-target")
        self.assertTrue(out[0]["exists"])

    def test_by_exact_title(self):
        self.add("2026-11-06-target", "目标条目", "正文")
        self.add("2026-11-06-src", "来源", "参见 [[目标条目]]")
        out = self.links("2026-11-06-src")["outgoing"]
        self.assertEqual(out[0]["id"], "2026-11-06-target")
        self.assertEqual(out[0]["title"], "目标条目")

    def test_by_unique_fuzzy_title(self):
        self.add("2026-11-06-target", "磁盘 inode 打满排查", "正文")
        self.add("2026-11-06-src", "来源", "参见 [[inode 打满]]")
        out = self.links("2026-11-06-src")["outgoing"]
        self.assertTrue(out[0]["exists"])
        self.assertEqual(out[0]["id"], "2026-11-06-target")

    def test_missing_target_marks_not_exists(self):
        self.add("2026-11-06-src", "来源", "参见 [[不存在的目标]]")
        out = self.links("2026-11-06-src")["outgoing"]
        self.assertFalse(out[0]["exists"])
        self.assertEqual(out[0]["id"], "不存在的目标")

    def test_alias_and_anchor_are_stripped(self):
        self.add("2026-11-06-target", "目标条目", "正文")
        self.add("2026-11-06-src", "来源", "见 [[目标条目#根因|那个条目]]")
        out = self.links("2026-11-06-src")["outgoing"]
        self.assertEqual(out[0]["id"], "2026-11-06-target")

    def test_traversal_target_reads_nothing(self):
        self.add("2026-11-06-src", "来源", "恶意链接 [[../etc/passwd]] 与 [[/etc/shadow]]")
        out = self.links("2026-11-06-src")["outgoing"]
        self.assertEqual(len(out), 2)
        self.assertTrue(all(not item["exists"] for item in out))


class TestBacklinks(LinksCase):
    def test_backlinks_with_contexts(self):
        self.add("2026-11-06-b", "B 条目", "B 的正文")
        self.add("2026-11-06-a", "A 条目",
                 "第一段提到 [[B 条目]] 的用法。\n\n"
                 "第二段也提到 [[2026-11-06-b|别名]]，还有一句很长的上下文" + "很长" * 40 + "\n")
        payload = self.links("2026-11-06-b")
        self.assertEqual(len(payload["backlinks"]), 1)
        item = payload["backlinks"][0]
        self.assertEqual(item["id"], "2026-11-06-a")
        self.assertEqual(item["count"], 2)
        self.assertLessEqual(len(item["contexts"]), 2)
        for context in item["contexts"]:
            self.assertLessEqual(len(context), 61)

    def test_no_backlinks(self):
        self.add("2026-11-06-a", "A 条目", "没有任何链接")
        self.assertEqual(self.links("2026-11-06-a")["backlinks"], [])

    def test_degraded_flag_when_too_many_entries(self):
        for index in range(3):
            self.add("2026-11-06-%d" % index, "条目 %d" % index, "正文")
        items, degraded = store.backlinks(self.root, "2026-11-06-0", limit=1)
        self.assertTrue(degraded)

    def test_unknown_entry_404(self):
        self.assertEqual(api.entry_links(self.root, "nope")[0], 404)


if __name__ == "__main__":
    unittest.main()
