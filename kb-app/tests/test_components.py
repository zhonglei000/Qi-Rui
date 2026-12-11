"""组件目录 GET /api/components：按 front-matter systems 聚合（P1 §5.6）。"""

import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import api, store  # noqa: E402


class ComponentsCase(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="kbv-comp-")
        store.ensure_vault(self.root)
        self._index = mock.patch.dict(
            os.environ, {"KB_INDEX_PATH": os.path.join(self.root, "_index", "index.db")})
        self._index.start()

    def tearDown(self):
        self._index.stop()
        shutil.rmtree(self.root, ignore_errors=True)

    def note(self, type_="command", title="笔记", systems=None, date_str="2026-12-05", meta=None):
        extra = dict(meta or {})
        if systems is not None:
            extra["systems"] = systems
        payload = {"type": type_, "title": title, "body": "正文", "date": date_str, "meta": extra}
        status, body = api.create_entry(self.root, payload)
        self.assertEqual(status, 201, body)
        return body["id"]

    def components(self):
        status, payload = api.components(self.root)
        self.assertEqual(status, 200, payload)
        return payload

    def item(self, name):
        for row in self.components()["items"]:
            if row["name"] == name:
                return row
        self.fail("组件 %r 不在返回里" % name)


class TestComponentsAggregation(ComponentsCase):
    def test_counts_and_types(self):
        self.note("command", "etcd 备份", ["etcd"])
        self.note("command", "etcd 恢复", ["etcd", "Kubernetes"])
        self.note("guide", "etcd 运维", ["etcd"])
        payload = self.components()
        etcd = self.item("etcd")
        self.assertEqual(etcd["count"], 3)
        self.assertEqual(etcd["types"], {"command": 2, "guide": 1})
        self.assertEqual(self.item("Kubernetes")["count"], 1)
        self.assertEqual(self.item("Kubernetes")["types"], {"command": 1})
        self.assertEqual(payload["scanned"], 3)
        self.assertFalse(payload["degraded"])
        self.assertIsNone(etcd["docId"])
        self.assertEqual(etcd["updated"], "2026-12-05")

    def test_doc_id_prefers_component_field(self):
        doc_id = self.note("system", "etcd 组件", ["etcd"], meta={"component": "etcd"})
        self.note("command", "etcdctl 用法", ["etcd"])
        row = self.item("etcd")
        self.assertEqual(row["docId"], doc_id)
        self.assertEqual(row["count"], 2)
        self.assertEqual(row["types"], {"system": 1, "command": 1})

    def test_doc_id_falls_back_to_title(self):
        doc_id = self.note("system", "Kubernetes", [])
        self.note("guide", "k8s 排障", ["Kubernetes"])
        self.assertEqual(self.item("Kubernetes")["docId"], doc_id)

    def test_sorted_by_count_then_name(self):
        self.note("command", "a", ["zeta"])
        self.note("command", "b", ["alpha"])
        self.note("command", "c", ["alpha"])
        self.note("command", "d", ["beta"])
        names = [row["name"] for row in self.components()["items"]]
        self.assertEqual(names, ["alpha", "beta", "zeta"])

    def test_updated_takes_latest_date(self):
        self.note("command", "旧", ["etcd"], date_str="2026-01-02")
        self.note("guide", "新", ["etcd"], date_str="2026-03-04")
        self.assertEqual(self.item("etcd")["updated"], "2026-03-04")

    def test_blank_systems_entries_ignored(self):
        self.note("command", "空数组", [])
        self.note("command", "空白项", ["etcd", "  ", ""])
        payload = self.components()
        names = [row["name"] for row in payload["items"]]
        self.assertEqual(names, ["etcd"])
        self.assertEqual(payload["scanned"], 2)


class TestComponentsEdges(ComponentsCase):
    def test_empty_vault(self):
        payload = self.components()
        self.assertEqual(payload["items"], [])
        self.assertEqual(payload["scanned"], 0)
        self.assertFalse(payload["degraded"])

    def test_directory_is_complete_beyond_tag_candidate_scan_limit(self):
        for i in range(3):
            self.note("command", "笔记 %d" % i, ["etcd"])
        with mock.patch.object(api, "COMPONENT_SCAN_LIMIT", 2):
            payload = self.components()
        self.assertFalse(payload["degraded"])
        self.assertEqual(payload["scanned"], 3)
        self.assertEqual(payload["items"][0]["count"], 3)


if __name__ == "__main__":
    unittest.main()
