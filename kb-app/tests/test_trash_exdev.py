"""回收站跨盘兜底（EXDEV）：os.replace 失败时必须 copy2 目标成功后才删源。"""

import errno
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import store, store_trash  # noqa: E402

BODY = "# 跨盘\n\n源文件内容\n"
STAMP = "2026-12-06/101010"


class TestTrashCrossDevice(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="kbv-exdev-")
        store.ensure_vault(self.root)
        self.src = os.path.join(self.root, "note.md")
        with open(self.src, "w", encoding="utf-8") as handle:
            handle.write(BODY)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_exdev_copies_then_unlinks_and_succeeds(self):
        boom = OSError(errno.EXDEV, "Invalid cross-device link")
        with mock.patch("server.store_trash.os.replace", side_effect=boom) as patched:
            rel = store_trash.trash_entry(self.root, self.src, stamp=STAMP)
        self.assertEqual(patched.call_count, 1)
        self.assertEqual(rel, "_trash/2026-12-06/note.md")
        dest = os.path.join(self.root, *rel.split("/"))
        self.assertTrue(os.path.isfile(dest))
        with open(dest, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), BODY)
        self.assertFalse(os.path.exists(self.src))

    def test_exdev_branch_raises_no_nameerror(self):
        boom = OSError(errno.EXDEV, "Invalid cross-device link")
        with mock.patch("server.store_trash.os.replace", side_effect=boom):
            try:
                store_trash.trash_entry(self.root, self.src, stamp=STAMP)
            except NameError as exc:
                self.fail("EXDEV 兜底分支抛出 NameError：%s" % exc)

    def test_non_exdev_oserror_propagates_and_keeps_source(self):
        denied = OSError(errno.EACCES, "Permission denied")
        with mock.patch("server.store_trash.os.replace", side_effect=denied):
            with self.assertRaises(OSError):
                store_trash.trash_entry(self.root, self.src, stamp=STAMP)
        self.assertTrue(os.path.exists(self.src))
