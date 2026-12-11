"""P0/P1 后端回归（审计 A6 同名恢复、D2 command 状态、C2 audit.expiring 计数）。

A6 的关键场景：两篇不同笔记的 stem 相同，但 date 落在不同年月目录。
修复前 restore_from_trash 只检查当前 type + date 目录，所以两篇会共用同一个 id，
_derived/history/<id>/ 也随之混用；修复后按全库占用判定并复制历史目录。
"""

import datetime
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import api, store  # noqa: E402

STEM = "2026-12-06-inode"


def meta(entry_id, type_, title, date_str, **extra):
    data = {"id": entry_id, "type": type_, "title": title, "date": date_str,
            "updated": date_str, "tags": [], "systems": [], "related": []}
    data.update(extra)
    return data


class Base(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="kbv-p0p1-")
        store.ensure_vault(self.root)
        self._index = mock.patch.dict(
            os.environ, {"KB_INDEX_PATH": os.path.join(self.root, "_index", "index.db")})
        self._index.start()

    def tearDown(self):
        self._index.stop()
        shutil.rmtree(self.root, ignore_errors=True)

    def ids(self):
        return [row["id"] for row in api.entries(self.root, {})[1]["entries"]]

    def rows(self):
        return {row["id"]: row for row in api.entries(self.root, {})[1]["entries"]}


class TestRestoreUniqueness(Base):
    def seed_trash(self, entry_id, type_, title, date_str):
        """把一篇「已删除」的笔记直接放进 _trash/2026-11-20/。"""
        day = os.path.join(self.root, store.TRASH_DIR, "2026-11-20")
        os.makedirs(day, exist_ok=True)
        path = os.path.join(day, entry_id + ".md")
        with open(path, "wb") as handle:
            handle.write(store.render_document(meta(entry_id, type_, title, date_str),
                                               "回收站正文").encode("utf-8"))
        return "_trash/2026-11-20/%s.md" % entry_id

    def seed_history(self, entry_id, text):
        directory = store.history_dir(self.root, entry_id)
        os.makedirs(directory, exist_ok=True)
        path = os.path.join(directory, "20260101-000000.md")
        with open(path, "wb") as handle:
            handle.write(text.encode("utf-8"))
        return path

    def test_same_id_across_different_date_dirs_gets_suffix(self):
        # 占位：10-incidents/2026/12/<STEM>.md
        store.write_entry(self.root, STEM, meta(STEM, "incident", "十二月的事故", "2026-12-06"),
                          "十二月正文")
        rel = self.seed_trash(STEM, "incident", "十一月的事故", "2026-11-06")
        old_history = self.seed_history(STEM, "十一月的旧版本")

        status, payload = api.trash_restore(self.root, {"path": rel})
        self.assertEqual(status, 200, payload)
        self.assertNotEqual(payload["id"], STEM, "不同日期目录同 id 必须改名")
        self.assertTrue(payload["id"].startswith(STEM + "-"), payload["id"])
        self.assertEqual(payload["path"],
                         "10-incidents/2026/11/%s.md" % payload["id"])

        ids = self.ids()
        self.assertIn(STEM, ids)
        self.assertIn(payload["id"], ids)
        self.assertEqual(len(ids), 2)
        # front-matter 的 id 跟着新文件名走
        new_path = os.path.join(self.root, *payload["path"].split("/"))
        new_meta, _body = store.read_entry(new_path)
        self.assertEqual(new_meta["id"], payload["id"])
        # 历史目录：新 id 下有副本，旧目录保留
        copied = os.path.join(store.history_dir(self.root, payload["id"]), "20260101-000000.md")
        self.assertTrue(os.path.isfile(copied), copied)
        with open(copied, "rb") as handle:
            self.assertEqual(handle.read().decode("utf-8"), "十一月的旧版本")
        self.assertTrue(os.path.isfile(old_history), "旧历史目录不得删除")

    def test_conflict_detected_across_type_dirs(self):
        # 全库口径：哪怕占位笔记在别的 type 目录，也算 id 被占用
        store.write_entry(self.root, STEM, meta(STEM, "command", "命令条目", "2026-12-06"),
                          "命令正文")
        rel = self.seed_trash(STEM, "incident", "十一月的事故", "2026-11-06")
        status, payload = api.trash_restore(self.root, {"path": rel})
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["id"], STEM + "-1")
        self.assertEqual(sorted(self.ids()), sorted([STEM, STEM + "-1"]))

    def test_free_id_keeps_original_stem(self):
        rel = self.seed_trash(STEM, "incident", "十一月的事故", "2026-11-06")
        status, payload = api.trash_restore(self.root, {"path": rel})
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["id"], STEM)
        self.assertEqual(payload["path"], "10-incidents/2026/11/%s.md" % STEM)


class TestCommandStatus(Base):
    def test_enum_and_default(self):
        self.assertEqual(api.STATUS_ENUM["command"], ("draft", "verified", "deprecated"))
        self.assertEqual(api.DEFAULT_STATUS["command"], "draft")

    def test_create_command_entry_defaults_to_draft(self):
        status, payload = api.create_entry(self.root, {"type": "command", "title": "重启 nginx",
                                                       "body": "systemctl restart nginx"})
        self.assertEqual(status, 201, payload)
        row = self.rows()[payload["id"]]
        self.assertEqual(row["status"], "draft")
        meta_, _body = store.read_entry(store.find_path(self.root, payload["id"]))
        self.assertEqual(meta_["status"], "draft")

    def test_update_command_status_is_persisted(self):
        status, payload = api.create_entry(self.root, {"type": "command", "title": "重启 nginx"})
        self.assertEqual(status, 201, payload)
        entry_id = payload["id"]
        status, saved = api.update_entry(self.root, entry_id, {"meta": {"status": "verified"}})
        self.assertEqual(status, 200, saved)
        self.assertEqual(self.rows()[entry_id]["status"], "verified")


class TestAuditExpiringStat(Base):
    def test_stats_has_six_keys_and_expiring_count(self):
        due = (datetime.date.today() + datetime.timedelta(days=4)).isoformat()
        store.write_entry(self.root, "soon", meta("soon", "runbook", "快到期", "2026-11-06",
                                                   expires=due), "正文")
        status, payload = api.audit_report(self.root)
        self.assertEqual(status, 200)
        self.assertEqual(sorted(payload["stats"]),
                         ["deadlinks", "duplicates", "expiring", "pending_review",
                          "stale", "total", "untagged"])
        self.assertEqual(payload["stats"]["expiring"], len(payload["expiring"]))
        self.assertEqual(payload["stats"]["expiring"], 1)


if __name__ == "__main__":
    unittest.main()
