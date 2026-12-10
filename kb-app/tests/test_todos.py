"""S25：待办中心（契约 §4.13）。"""

import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import api, store  # noqa: E402

FENCE = chr(96) * 3


class TodosCase(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="kbv-todos-")
        store.ensure_vault(self.root)
        self._index = mock.patch.dict(
            os.environ, {"KB_INDEX_PATH": os.path.join(self.root, "_index", "index.db")})
        self._index.start()

    def tearDown(self):
        self._index.stop()
        shutil.rmtree(self.root, ignore_errors=True)

    def add(self, entry_id, title, body, date="2026-11-06", tags=None):
        store.write_entry(self.root, entry_id, {
            "id": entry_id, "type": "incident", "title": title, "date": date,
            "updated": date, "tags": tags or [], "systems": [], "related": []}, body)
        return entry_id

    def todos(self):
        status, payload = api.todos(self.root)
        self.assertEqual(status, 200)
        return payload


class TestExtract(TodosCase):
    def test_three_todos_two_open(self):
        self.add("a", "条目 A", "## 待办\n\n- [ ] 甲\n- [x] 乙\n* [ ] 丙\n")
        payload = self.todos()
        self.assertEqual(payload["total"], 3)
        self.assertEqual(payload["open"], 2)
        texts = sorted(item["text"] for item in payload["items"])
        self.assertEqual(texts, ["丙", "乙", "甲"])

    def test_fenced_todos_are_ignored(self):
        body = ("- [ ] 真待办\n\n" + FENCE + "bash\n- [ ] 代码里的不算\n" + FENCE +
                "\n\n" + FENCE + "\n- [x] 也不算\n" + FENCE + "\n")
        self.add("a", "条目 A", body)
        payload = self.todos()
        self.assertEqual([item["text"] for item in payload["items"]], ["真待办"])
        self.assertEqual(payload["total"], 1)

    def test_line_numbers_are_one_based_body_lines(self):
        body = "## 待办\n\n- [ ] 甲\n- [x] 乙\n* [ ] 丙\n"
        self.add("a", "条目 A", body)
        payload = self.todos()
        lines = {item["text"]: item["line"] for item in payload["items"]}
        self.assertEqual(lines, {"甲": 3, "乙": 4, "丙": 5})
        # 用 line 回读原文，确认确实是那一行
        _meta, stored = store.read_entry(store.find_path(self.root, "a"))
        self.assertEqual(stored.split("\n")[2], "- [ ] 甲")

    def test_sorting_open_first_then_date_desc(self):
        self.add("old", "旧条目", "- [ ] 旧待办\n", date="2026-01-01")
        self.add("new", "新条目", "- [ ] 新待办\n", date="2026-11-06")
        self.add("done", "已完成条目", "- [x] 已完成\n", date="2026-12-01")
        payload = self.todos()
        self.assertEqual([item["id"] for item in payload["items"]], ["new", "old", "done"])

    def test_fields(self):
        self.add("a", "条目 A", "- [ ] 甲\n", tags=["磁盘"])
        item = self.todos()["items"][0]
        for field in ("id", "title", "text", "line", "done", "date", "type", "tags"):
            self.assertIn(field, item)
        self.assertEqual(item["tags"], ["磁盘"])
        self.assertEqual(item["type"], "incident")
        self.assertFalse(item["done"])

    def test_empty_vault(self):
        payload = self.todos()
        self.assertEqual((payload["total"], payload["open"], payload["items"]), (0, 0, []))

    def test_truncated_at_200(self):
        body = "\n".join("- [ ] 待办 %d" % index for index in range(201))
        self.add("a", "条目 A", body)
        payload = self.todos()
        self.assertEqual(len(payload["items"]), 200)
        self.assertEqual(payload["total"], 201)
        self.assertTrue(payload.get("truncated"))


class TestWriteBack(TodosCase):
    def test_toggle_by_line_only_touches_that_line(self):
        body = "## 待办\n\n- [ ] 甲\n- [x] 乙\n* [ ] 丙\n"
        self.add("a", "条目 A", body)
        item = next(row for row in self.todos()["items"] if row["text"] == "甲")
        _meta, stored = store.read_entry(store.find_path(self.root, "a"))
        lines = stored.split("\n")
        lines[item["line"] - 1] = "- [x] 甲"
        status, _payload = api.update_entry(self.root, "a", {"body": "\n".join(lines)})
        self.assertEqual(status, 200)
        _meta2, after = store.read_entry(store.find_path(self.root, "a"))
        self.assertEqual(after.split("\n")[item["line"] - 1], "- [x] 甲")
        self.assertEqual(after.split("\n")[:2], stored.split("\n")[:2])
        self.assertEqual(after.split("\n")[3:], stored.split("\n")[3:])
        payload = self.todos()
        self.assertEqual(payload["open"], 1)
        self.assertEqual(payload["total"], 3)


if __name__ == "__main__":
    unittest.main()
