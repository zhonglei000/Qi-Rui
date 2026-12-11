"""S25：知识库体检（契约 §4.13）。"""

import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import api, store  # noqa: E402


class AuditCase(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="kbv-audit-")
        store.ensure_vault(self.root)
        self._index = mock.patch.dict(
            os.environ, {"KB_INDEX_PATH": os.path.join(self.root, "_index", "index.db")})
        self._index.start()

    def tearDown(self):
        self._index.stop()
        shutil.rmtree(self.root, ignore_errors=True)

    def add(self, entry_id, title, body="正文", tags=None, systems=None, mtime=None):
        store.write_entry(self.root, entry_id, {
            "id": entry_id, "type": "incident", "title": title, "date": "2026-11-06",
            "updated": "2026-11-06", "tags": tags or [], "systems": systems or [],
            "related": []}, body)
        path = store.find_path(self.root, entry_id)
        if mtime is not None:
            os.utime(path, (mtime, mtime))
        return entry_id

    def audit(self):
        status, payload = api.audit_report(self.root)
        self.assertEqual(status, 200)
        return payload


class TestUntagged(AuditCase):
    def test_untagged_vs_tagged(self):
        self.add("a", "无标签", tags=[], systems=[])
        self.add("b", "有标签", tags=["磁盘"])
        self.add("c", "有系统", systems=["jumpbox"])
        payload = self.audit()
        self.assertEqual([item["id"] for item in payload["untagged"]], ["a"])
        self.assertEqual(payload["stats"]["untagged"], 1)
        self.assertIn("chars", payload["untagged"][0])
        self.assertIn("date", payload["untagged"][0])


class TestDeadlinks(AuditCase):
    def test_dead_and_alive_links(self):
        self.add("target", "目标条目", "正文")
        self.add("a", "来源", "活着 [[目标条目]]，死了 [[不存在的条目]]")
        payload = self.audit()
        targets = [item["target"] for item in payload["deadlinks"]]
        self.assertEqual(targets, ["不存在的条目"])
        self.assertEqual(payload["deadlinks"][0]["from"], "a")
        self.assertEqual(payload["deadlinks"][0]["from_title"], "来源")

    def test_traversal_link_is_dead_but_reads_nothing(self):
        self.add("a", "来源", "恶意 [[../etc/passwd]] 与 [[/etc/shadow]]")
        payload = self.audit()
        self.assertEqual(sorted(item["target"] for item in payload["deadlinks"]),
                         ["../etc/passwd", "/etc/shadow"])


class TestDuplicates(AuditCase):
    def test_normalised_titles_group_together(self):
        self.add("a", "磁盘 打满", "正文 1")
        self.add("b", "磁盘打满", "正文 2")          # 空白差异
        self.add("c", "磁盘打满！", "正文 3")        # 标点差异
        self.add("d", "ＤＩＳＫ 打满", "正文 4")     # 全角
        self.add("e", "disk 打满", "正文 5")         # 大小写 + 半角
        payload = self.audit()
        groups = {tuple(sorted(item["ids"])) for item in payload["duplicates"]}
        # 空白/标点/大小写/全半角都要归一：
        #   磁盘 打满 / 磁盘打满 / 磁盘打满！ -> 一组
        #   ＤＩＳＫ 打满 / disk 打满 -> 一组（全角字母 NFKC 后就是 ASCII）
        self.assertEqual(groups, {("a", "b", "c"), ("d", "e")})
        self.assertEqual(payload["stats"]["duplicates"], 2)

    def test_case_insensitive_group(self):
        self.add("a", "ETCD Slow Fsync", "正文 1")
        self.add("b", "etcd slow fsync", "正文 2")
        payload = self.audit()
        self.assertEqual(len(payload["duplicates"]), 1)
        self.assertEqual(sorted(payload["duplicates"][0]["ids"]), ["a", "b"])


class TestStale(AuditCase):
    def test_boundary_89_vs_90_days(self):
        now = time.time()
        self.add("fresh", "89 天", mtime=now - 89 * 86400)
        self.add("stale", "90 天", mtime=now - 90 * 86400 - 60)
        payload = self.audit()
        ids = [item["id"] for item in payload["stale"]]
        self.assertEqual(ids, ["stale"])
        self.assertGreaterEqual(payload["stale"][0]["days"], 90)

    def test_stale_sorted_by_days(self):
        now = time.time()
        self.add("older", "更旧", mtime=now - 200 * 86400)
        self.add("old", "旧", mtime=now - 120 * 86400)
        payload = self.audit()
        self.assertEqual([item["id"] for item in payload["stale"]], ["older", "old"])


class TestAuditShape(AuditCase):
    def test_stats_and_empty_vault(self):
        payload = self.audit()
        # 审计 C2：stats 由五键变六键，新增 expiring 计数（= len(expiring)），
        # 体检页才能显示「即将到期」而无须再数列表长度。
        # 契约 §4.19：stats 第七键 pending_review（= len(pending_review)）。
        self.assertEqual(payload["stats"], {"total": 0, "untagged": 0, "deadlinks": 0,
                                            "duplicates": 0, "stale": 0, "expiring": 0,
                                            "pending_review": 0})
        for field in ("untagged", "deadlinks", "duplicates", "stale", "expiring",
                      "pending_review"):
            self.assertEqual(payload[field], [])

    def test_four_categories(self):
        now = time.time()
        self.add("untagged", "无标签文档")
        self.add("src", "来源文档", "引用 [[不存在的东西]]", tags=["x"])
        self.add("dup1", "重复标题", tags=["x"])
        self.add("dup2", "重复标题", tags=["x"])
        self.add("old", "过期文档", tags=["x"], mtime=now - 100 * 86400)
        payload = self.audit()
        self.assertEqual(payload["stats"]["total"], 5)
        self.assertEqual(payload["stats"]["untagged"], 1)
        self.assertEqual(payload["stats"]["deadlinks"], 1)
        self.assertEqual(payload["stats"]["duplicates"], 1)
        self.assertEqual(payload["stats"]["stale"], 1)
        self.assertEqual(payload["stats"]["expiring"], len(payload["expiring"]))


if __name__ == "__main__":
    unittest.main()
