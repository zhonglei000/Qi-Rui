"""S1 单元测试：vault 读写 + /api 处理器。运行：python3 -m unittest tests.test_store -v"""

import json
import os
import shutil
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import api, store  # noqa: E402


SAMPLE = """---
id: 2026-11-04-etcd-slow-fsync
type: incident
title: etcd 慢 fsync 导致 apiserver 5xx
date: 2026-11-04
updated: 2026-11-04
status: closed
impact: 订单接口 5xx 约 4 分钟
systems: [etcd, k8s-prod]
tags: [慢查询, 磁盘]
related: []
---

## 现象

磁盘 fsync 慢。
"""


class VaultCase(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="kbv-test-")
        store.ensure_vault(self.root)
        # 保存/删除会触发索引钩子：索引写到临时目录，别去碰 /var/lib/kb
        self._index_env = mock.patch.dict(
            os.environ, {"KB_INDEX_PATH": os.path.join(self.root, "_index", "index.db")})
        self._index_env.start()

    def tearDown(self):
        self._index_env.stop()
        shutil.rmtree(self.root, ignore_errors=True)

    def write_raw(self, rel, text):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        return path


class TestFrontMatter(VaultCase):
    def test_parse_sample(self):
        header, body = store.split_front_matter(SAMPLE)
        meta = store.parse_header(header)
        self.assertEqual(meta["id"], "2026-11-04-etcd-slow-fsync")
        self.assertEqual(meta["systems"], ["etcd", "k8s-prod"])
        self.assertEqual(meta["tags"], ["慢查询", "磁盘"])
        self.assertEqual(meta["related"], [])
        self.assertEqual(meta["title"], "etcd 慢 fsync 导致 apiserver 5xx")
        self.assertTrue(body.startswith("\n## 现象\n"))

    def test_unknown_fields_roundtrip(self):
        text = SAMPLE.replace("related: []", "related: []\ncustom_field: xxx\ncustom_list: [a, b]\nquoted: \"x: y # z\"")
        path = self.write_raw("10-incidents/2026/11/2026-11-04-etcd-slow-fsync.md", text)
        meta, body = store.read_entry(path)
        self.assertEqual(meta["custom_field"], "xxx")
        self.assertEqual(meta["custom_list"], ["a", "b"])
        self.assertEqual(meta["quoted"], "x: y # z")

        store.atomic_write(path, store.render_document(meta, body))
        meta2, body2 = store.read_entry(path)
        self.assertEqual(meta2, meta)
        self.assertEqual(body2, body)

        with open(path, "r", encoding="utf-8") as handle:
            written = handle.read()
        self.assertIn("custom_field: xxx", written)
        self.assertIn("custom_list: [a, b]", written)

    def test_comment_is_stripped(self):
        header, _ = store.split_front_matter("---\nstatus: closed  # 见 §3.1\n---\n")
        self.assertEqual(store.parse_header(header)["status"], "closed")

    def test_missing_front_matter_raises(self):
        with self.assertRaises(store.StoreError):
            store.split_front_matter("# 没有 front-matter\n")

    def test_unterminated_front_matter_raises(self):
        with self.assertRaises(store.StoreError):
            store.split_front_matter("---\nid: x\n")


class TestAtomicWrite(VaultCase):
    def test_write_read_is_byte_exact(self):
        body = "正文 line1\n\n## 小节\n- 项目 中文 ✓\n"
        meta = {"id": "2026-11-04-x", "type": "incident", "title": "t", "date": "2026-11-04",
                "updated": "2026-11-04", "systems": [], "tags": [], "related": []}
        path = store.write_entry(self.root, "2026-11-04-x", meta, body)
        self.assertEqual(os.path.realpath(path),
                         os.path.realpath(os.path.join(self.root, "10-incidents/2026/11/2026-11-04-x.md")))
        meta2, body2 = store.read_entry(path)
        self.assertEqual(body2, body)
        self.assertEqual(meta2["title"], "t")

    def test_no_tmp_leftovers(self):
        store.write_entry(self.root, "2026-11-04-y",
                          {"id": "2026-11-04-y", "type": "guide", "title": "g",
                           "date": "2026-11-04", "updated": "2026-11-04"}, "b")
        leftovers = [n for _, _, fs in os.walk(self.root) for n in fs if n.startswith(".tmp-")]
        self.assertEqual(leftovers, [])

    def test_newline_and_utf8(self):
        path = store.write_entry(self.root, "2026-11-04-z",
                                 {"id": "2026-11-04-z", "type": "note", "title": "标题"},
                                 "行1\r\n行2\n")
        _, body = store.read_entry(path)
        self.assertEqual(body, "行1\r\n行2\n")


class TestListAndIds(VaultCase):
    def add(self, rel, meta_lines, body="正文"):
        text = "---\n%s\n---\n%s" % (meta_lines, body)
        return self.write_raw(rel, text)

    def test_sorted_by_date_desc(self):
        self.add("20-problems/a.md", "id: a\ntype: problem\ntitle: A\ndate: 2026-01-01\nupdated: 2026-01-01")
        self.add("20-problems/b.md", "id: b\ntype: problem\ntitle: B\ndate: 2026-11-04\nupdated: 2026-11-04")
        self.add("20-problems/c.md", "id: c\ntype: problem\ntitle: C\ndate: 2026-06-01\nupdated: 2026-06-01")
        ids = [e["id"] for e in store.list_entries(self.root)]
        self.assertEqual(ids, ["b", "c", "a"])

    def test_filters(self):
        self.add("20-problems/a.md", "id: a\ntype: problem\ntitle: 磁盘满\ndate: 2026-01-01\nupdated: 2026-01-01\ntags: [磁盘]\nsystems: [jumpbox]")
        self.add("30-changes/2026/01/b.md", "id: b\ntype: change\ntitle: 升级内核\ndate: 2026-02-01\nupdated: 2026-02-01\ntags: [内核]")
        self.assertEqual([e["id"] for e in store.list_entries(self.root, type_="change")], ["b"])
        self.assertEqual([e["id"] for e in store.list_entries(self.root, tag="磁盘")], ["a"])
        self.assertEqual([e["id"] for e in store.list_entries(self.root, q="内核")], ["b"])
        self.assertEqual(len(store.list_entries(self.root, limit=1)), 1)

    def test_unparsed_file_not_dropped(self):
        self.write_raw("20-problems/broken.md", "no front matter here\n")
        items = store.list_entries(self.root)
        self.assertEqual(len(items), 1)
        self.assertIn("unparsed", items[0])

    def test_derived_dir_excluded_from_listing(self):
        self.add("20-problems/a.md",
                 "id: a\ntype: problem\ntitle: A\ndate: 2026-01-01\nupdated: 2026-01-01")
        self.write_raw("_derived/digest/a.md",
                       "---\nid: a\nsource_hash: deadbeef\n---\n## TL;DR\n- 摘要\n")
        self.assertEqual([e["id"] for e in store.list_entries(self.root)], ["a"])
        self.assertEqual(store.count_entries(self.root), 1)
        status, payload = api.health(self.root)
        self.assertEqual(status, 200)
        self.assertEqual(payload["count"], 1)

    def test_similarly_named_dir_is_not_excluded(self):
        self.add("20-problems/a.md",
                 "id: a\ntype: problem\ntitle: A\ndate: 2026-01-01\nupdated: 2026-01-01")
        self.write_raw("20-problems/xxx_derived/b.md",
                       "---\nid: b\ntype: problem\ntitle: B\ndate: 2026-01-02\n"
                       "updated: 2026-01-02\n---\n正文\n")
        ids = [e["id"] for e in store.list_entries(self.root)]
        self.assertIn("b", ids)  # 只按路径首段排除，名字里带 _derived 的目录不能被误伤

    def test_attachments_ignored(self):
        self.write_raw("99-attachments/2026/11/note.md", SAMPLE)
        self.assertEqual(store.count_entries(self.root), 0)

    def test_make_id_and_collision(self):
        first = store.make_id(self.root, "2026-11-04", "ETCD 慢 fsync")
        self.assertTrue(first.startswith("2026-11-04-etcd"))
        store.write_entry(self.root, first, {"id": first, "type": "incident", "title": "x",
                                             "date": "2026-11-04", "updated": "2026-11-04"}, "b")
        second = store.make_id(self.root, "2026-11-04", "ETCD 慢 fsync")
        self.assertNotEqual(first, second)
        self.assertTrue(second.endswith("-2"))

    def test_find_path_rejects_traversal(self):
        self.assertIsNone(store.find_path(self.root, "../etc/passwd"))
        self.assertIsNone(store.find_path(self.root, "不存在的id"))


class TestDelete(VaultCase):
    """契约 §4.1：软删除进 _trash/<YYYY-MM-DD>/。"""

    def make(self, title="可删条目", body="待删正文\n"):
        status, payload = api.create_entry(self.root, {"type": "incident", "title": title, "body": body})
        self.assertEqual(status, 201)
        return payload["id"]

    def test_delete_moves_to_trash(self):
        entry_id = self.make()
        orig = store.find_path(self.root, entry_id)
        self.assertTrue(os.path.isfile(orig))

        status, payload = api.delete_entry(self.root, entry_id)
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        day = time.strftime("%Y-%m-%d")
        self.assertEqual(payload["trashed"], "%s/%s/%s.md" % (store.TRASH_DIR, day, entry_id))

        trashed = os.path.join(self.root, *payload["trashed"].split("/"))
        self.assertTrue(os.path.isfile(trashed))
        self.assertFalse(os.path.exists(orig))
        self.assertEqual(api.get_entry(self.root, entry_id)[0], 404)
        self.assertEqual([e["id"] for e in store.list_entries(self.root)], [])
        self.assertEqual(store.count_entries(self.root), 0)

    def test_delete_missing_returns_404(self):
        status, payload = api.delete_entry(self.root, "2026-01-01-nope")
        self.assertEqual(status, 404)
        self.assertEqual(payload["error"], "条目不存在")
        self.assertIn("detail", payload)

    def test_delete_twice_second_is_404(self):
        entry_id = self.make()
        self.assertEqual(api.delete_entry(self.root, entry_id)[0], 200)
        status, payload = api.delete_entry(self.root, entry_id)
        self.assertEqual(status, 404)
        self.assertEqual(payload["detail"], entry_id)

    def test_delete_collision_appends_time(self):
        entry_id = self.make()
        day = time.strftime("%Y-%m-%d")
        trash_dir = os.path.join(self.root, store.TRASH_DIR, day)
        os.makedirs(trash_dir, exist_ok=True)
        older = os.path.join(trash_dir, "%s.md" % entry_id)
        with open(older, "w", encoding="utf-8") as handle:
            handle.write("更早的同名文件\n")

        status, payload = api.delete_entry(self.root, entry_id)
        self.assertEqual(status, 200)
        self.assertNotEqual(payload["trashed"], "%s/%s/%s.md" % (store.TRASH_DIR, day, entry_id))
        self.assertTrue(payload["trashed"].endswith(".md"))
        self.assertTrue(os.path.isfile(os.path.join(self.root, *payload["trashed"].split("/"))))
        with open(older, "r", encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "更早的同名文件\n")

    def test_delete_keeps_content_byte_exact(self):
        body = "## 正文\n\n中文 ✓ 无结尾换行"
        entry_id = self.make(body=body)
        _, payload = api.delete_entry(self.root, entry_id)
        trashed = os.path.join(self.root, *payload["trashed"].split("/"))
        meta, got = store.read_entry(trashed)
        self.assertEqual(got, body)
        self.assertEqual(meta["id"], entry_id)

    def test_trash_excluded_from_list_and_search(self):
        day = time.strftime("%Y-%m-%d")
        self.write_raw("%s/%s/%s.md" % (store.TRASH_DIR, day, "2020-01-01-gone"),
                       "---\nid: 2020-01-01-gone\ntype: incident\ntitle: 已删除关键词\n"
                       "date: 2020-01-01\nupdated: 2020-01-01\n---\n正文\n")
        self.assertEqual(store.list_entries(self.root), [])
        self.assertEqual(store.list_entries(self.root, q="已删除关键词"), [])
        self.assertEqual(store.count_entries(self.root), 0)
        self.assertIsNone(store.find_path(self.root, "2020-01-01-gone"))


class TestApiHandlers(VaultCase):
    def test_health(self):
        status, payload = api.health(self.root)
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        self.assertIsInstance(payload["rss_mb"], float)
        self.assertGreater(payload["rss_mb"], 0)
        self.assertEqual(payload["version"], "0.1")
        self.assertLessEqual(payload["rss_mb"], 80.0)

    def test_create_missing_title_400(self):
        status, payload = api.create_entry(self.root, {"type": "incident", "body": "x"})
        self.assertEqual(status, 400)
        self.assertEqual(payload["field"], "title")
        self.assertIn("error", payload)

    def test_create_missing_type_400(self):
        status, payload = api.create_entry(self.root, {"title": "x"})
        self.assertEqual(status, 400)
        self.assertEqual(payload["field"], "type")

    def test_create_then_get_byte_exact(self):
        body = "## 现象\n\n中文正文，末尾无换行测试"
        status, payload = api.create_entry(
            self.root, {"type": "incident", "title": "etcd 慢 fsync",
                        "body": body, "meta": {"systems": ["etcd"], "impact": "5xx"}})
        self.assertEqual(status, 201)
        entry_id = payload["id"]
        self.assertRegex(entry_id, r"^\d{4}-\d{2}-\d{2}-etcd")

        status, got = api.get_entry(self.root, entry_id)
        self.assertEqual(status, 200)
        self.assertEqual(got["body"], body)
        self.assertEqual(got["meta"]["systems"], ["etcd"])
        self.assertEqual(got["meta"]["impact"], "5xx")

        status, listing = api.entries(self.root, {})
        self.assertEqual([e["id"] for e in listing["entries"]], [entry_id])

    def test_get_missing_404(self):
        status, payload = api.get_entry(self.root, "2026-01-01-nope")
        self.assertEqual(status, 404)
        self.assertIn("error", payload)

    def test_update_keeps_date_changes_updated(self):
        _, created = api.create_entry(self.root, {"type": "incident", "title": "t", "body": "旧",
                                                 "date": "2020-01-02"})
        entry_id = created["id"]
        path = store.find_path(self.root, entry_id)
        meta_before, _ = store.read_entry(path)
        status, payload = api.update_entry(self.root, entry_id, {"body": "新正文", "meta": {"status": "closed"}})
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        meta_after, body_after = store.read_entry(path)
        self.assertEqual(body_after, "新正文")
        self.assertEqual(meta_after["date"], "2020-01-02")
        self.assertEqual(meta_after["status"], "closed")
        self.assertGreaterEqual(meta_after["updated"], meta_before["updated"])

    def test_update_ignores_id_and_date_in_meta(self):
        _, created = api.create_entry(self.root, {"type": "incident", "title": "t", "body": "b"})
        entry_id = created["id"]
        status, _ = api.update_entry(self.root, entry_id,
                                     {"meta": {"id": "hijacked", "date": "1999-09-09", "status": "open"}})
        self.assertEqual(status, 200)
        meta, _ = store.read_entry(store.find_path(self.root, entry_id))
        self.assertEqual(meta["id"], entry_id)
        self.assertNotEqual(meta["date"], "1999-09-09")
        self.assertEqual(meta["status"], "open")

    def test_update_keeps_file_location(self):
        rel = "20-problems/2026-01-02-odd-type.md"
        self.write_raw(rel, "---\nid: 2026-01-02-odd-type\ntype: problem\ntitle: 老问题\n"
                            "date: 2026-01-02\nupdated: 2026-01-02\nstatus: open\n---\n旧正文\n")
        status, payload = api.update_entry(self.root, "2026-01-02-odd-type",
                                           {"body": "新正文", "meta": {"type": "problem", "date": "2019-05-05"}})
        self.assertEqual(status, 200)
        self.assertTrue(os.path.isfile(os.path.join(self.root, rel)))
        moved = [p for p in store.iter_md_files(self.root) if p.endswith("2026-01-02-odd-type.md")]
        self.assertEqual(len(moved), 1)
        self.assertEqual(os.path.realpath(moved[0]), os.path.realpath(os.path.join(self.root, rel)))

    def test_parse_returns_501_without_parser(self):
        # 模拟 parse 包不可用（sys.modules 置 None 会让 import 抛 ImportError）
        poisoned = {"parse": None, "parse.transcript": None, "parse.review": None}
        with mock.patch.dict(sys.modules, poisoned):
            status, payload = api.parse_text({"text": "root@jumpbox:/# df -h"})
        self.assertEqual(status, 501)
        self.assertEqual(payload["error"], "parser not ready")
        self.assertIn("detail", payload)

    def test_parse_returns_501_when_parser_raises(self):
        fake_transcript = types.ModuleType("parse.transcript")
        fake_transcript.parse_transcript = lambda text: 1 / 0
        fake_review = types.ModuleType("parse.review")
        fake_review.build_review = lambda session: {"title": "x"}
        with mock.patch.dict(sys.modules, {"parse": types.ModuleType("parse"),
                                           "parse.transcript": fake_transcript,
                                           "parse.review": fake_review}):
            status, payload = api.parse_text({"text": "df -h"})
        self.assertEqual(status, 501)
        self.assertEqual(payload["error"], "parser not ready")

    def test_parse_missing_text_400_when_parser_exists(self):
        fake_transcript = types.ModuleType("parse.transcript")
        fake_transcript.parse_transcript = lambda text: {"session": {"id": "s"}}
        fake_review = types.ModuleType("parse.review")
        fake_review.build_review = lambda session: {"title": "t"}
        with mock.patch.dict(sys.modules, {"parse": types.ModuleType("parse"),
                                           "parse.transcript": fake_transcript,
                                           "parse.review": fake_review}):
            status, payload = api.parse_text({})
            self.assertEqual(status, 400)
            self.assertEqual(payload["field"], "text")
            status, payload = api.parse_text({"text": "df -h"})
            self.assertEqual(status, 200)
            self.assertEqual(payload["review"], {"title": "t"})

    def test_import_builds_incident(self):
        session = {"session": {"id": "s", "hosts": ["jumpbox"]},
                   "events": [{"seq": 1, "host": "jumpbox", "kind": "cmd", "text": "df -h"},
                              {"seq": 2, "host": "jumpbox", "kind": "out", "ref": 1,
                               "text": "/dev/vda1 100%"}]}
        status, payload = api.import_incident(self.root, {"session": session, "title": "磁盘满",
                                                          "impact": "订单 5xx", "systems": ["jumpbox"]})
        self.assertEqual(status, 201)
        entry_id = payload["id"]
        status, got = api.get_entry(self.root, entry_id)
        self.assertEqual(status, 200)
        meta, body = got["meta"], got["body"]
        self.assertEqual(meta["type"], "incident")
        self.assertEqual(meta["status"], "closed")
        self.assertEqual(meta["systems"], ["jumpbox"])
        for heading in ("## 现象", "## 证据链", "## 时间线", "## 变更点", "## 未解与下一步"):
            self.assertIn(heading, body)
        self.assertIn("订单 5xx", body)

    def test_render_incident_template(self):
        review = {"evidence": [{"seq": 2, "excerpt": "/dev/vda1 100%", "why": "证明磁盘满"}],
                  "timeline": [{"seq": 1, "host": "jumpbox", "text": "df -h → /var 100%"}],
                  "changes": [{"seq": 9, "cmd": "systemctl restart docker"}],
                  "unknowns": ["时间未知，按命令顺序还原"]}
        body = api.render_incident_body(review, "用户补充")
        self.assertIn("- [seq 2] /dev/vda1 100% —— 证明磁盘满", body)
        self.assertIn("1. [seq 1] jumpbox: df -h → /var 100%", body)
        self.assertIn("- [seq 9] systemctl restart docker", body)
        self.assertIn("- 时间未知，按命令顺序还原", body)
        self.assertTrue(body.startswith("## 现象\n用户补充\n"))

    def test_upload_writes_attachment(self):
        png = b"\x89PNG\r\n\x1a\n" + b"0" * 32
        status, payload = api.upload(self.root, png, "image/png")
        self.assertEqual(status, 201)
        self.assertTrue(payload["path"].startswith("99-attachments/"))
        self.assertTrue(payload["path"].endswith(".png"))
        self.assertTrue(os.path.isfile(os.path.join(self.root, *payload["path"].split("/"))))


if __name__ == "__main__":
    unittest.main()
