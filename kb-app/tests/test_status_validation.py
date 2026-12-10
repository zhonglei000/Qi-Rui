"""status 值校验回归：PUT /api/entry/<id> 按合并后的最终 type 校验 status。

缺陷（实测）：update_entry 对 front-matter patch 是泛化拷贝，
{"meta":{"status":"bogus-w3"}} 会把非法值原样写进 runbook 文件。
修复后：非法值 400 且完全不落盘（文件字节不变）。
"""

import hashlib
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import api, store  # noqa: E402


def md5(path):
    with open(path, "rb") as handle:
        return hashlib.md5(handle.read()).hexdigest()


class Base(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="kbv-status-")
        store.ensure_vault(self.root)
        self._index = mock.patch.dict(
            os.environ, {"KB_INDEX_PATH": os.path.join(self.root, "_index", "index.db")})
        self._index.start()

    def tearDown(self):
        self._index.stop()
        shutil.rmtree(self.root, ignore_errors=True)

    def make(self, type_, title="t"):
        status, payload = api.create_entry(self.root, {"type": type_, "title": title, "body": "正文"})
        self.assertEqual(status, 201, payload)
        return payload["id"]

    def path_of(self, entry_id):
        path = store.find_path(self.root, entry_id)
        self.assertTrue(path, entry_id)
        return path

    def meta_of(self, entry_id):
        return store.read_entry(self.path_of(entry_id))[0]


class TestLegalStatus(Base):
    def test_legal_status_is_persisted(self):
        entry_id = self.make("command", "重启 nginx")
        for value in ("verified", "deprecated", "draft"):
            status, payload = api.update_entry(self.root, entry_id, {"meta": {"status": value}})
            self.assertEqual(status, 200, payload)
            self.assertTrue(payload["ok"])
            self.assertEqual(self.meta_of(entry_id)["status"], value)

    def test_clearing_status_still_works(self):
        entry_id = self.make("runbook", "发布流程")
        status, payload = api.update_entry(self.root, entry_id, {"meta": {"status": None}})
        self.assertEqual(status, 200, payload)
        self.assertEqual(self.meta_of(entry_id)["status"], "")


class TestIllegalStatus(Base):
    def test_illegal_status_rejected_without_touching_file(self):
        entry_id = self.make("runbook", "发布流程")
        path = self.path_of(entry_id)
        before = md5(path)
        status, payload = api.update_entry(self.root, entry_id, {"meta": {"status": "bogus-w3"}})
        self.assertEqual(status, 400, payload)
        self.assertEqual(payload["error"], "非法状态值")
        self.assertEqual(payload["field"], "status")
        self.assertEqual(payload["detail"], "允许: draft, verified, deprecated")
        self.assertEqual(md5(path), before)
        self.assertEqual(self.meta_of(entry_id)["status"], "draft")

    def test_type_and_status_merged_then_validated(self):
        entry_id = self.make("runbook", "发布流程")
        path = self.path_of(entry_id)
        before = md5(path)
        # runbook 的 draft 不属于 incident 的枚举：合并后必须拒绝
        status, payload = api.update_entry(self.root, entry_id,
                                           {"meta": {"type": "incident", "status": "draft"}})
        self.assertEqual(status, 400, payload)
        self.assertEqual(payload["detail"], "允许: open, mitigated, closed")
        self.assertEqual(md5(path), before)
        meta = self.meta_of(entry_id)
        self.assertEqual(meta["type"], "runbook")
        self.assertEqual(meta["status"], "draft")

    def test_type_change_alone_is_validated_against_new_type(self):
        entry_id = self.make("runbook", "发布流程")
        status, payload = api.update_entry(self.root, entry_id, {"meta": {"type": "problem"}})
        self.assertEqual(status, 400, payload)  # problem 只认 open/known-error/fixed
        self.assertEqual(payload["detail"], "允许: open, known-error, fixed")
        self.assertEqual(self.meta_of(entry_id)["type"], "runbook")


class TestNonEnumType(Base):
    def test_scratch_allows_empty_only(self):
        entry_id = self.make("scratch", "随手记")
        status, payload = api.update_entry(self.root, entry_id, {"meta": {"status": ""}})
        self.assertEqual(status, 200, payload)
        path = self.path_of(entry_id)
        before = md5(path)
        status, payload = api.update_entry(self.root, entry_id, {"meta": {"status": "open"}})
        self.assertEqual(status, 400, payload)
        self.assertEqual(payload["field"], "status")
        self.assertEqual(md5(path), before)
        self.assertEqual(self.meta_of(entry_id)["status"], "")


if __name__ == "__main__":
    unittest.main()
