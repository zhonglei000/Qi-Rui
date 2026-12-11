"""v19 BE-3：meta-only 更新 / base_mtime 409 / 列表分页 / review 投影。"""

import hashlib
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import api, store  # noqa: E402


def meta_for(entry_id, type_, title, date_str, **extra):
    data = {"id": entry_id, "type": type_, "title": title, "date": date_str,
            "updated": date_str, "tags": [], "systems": [], "related": []}
    data.update(extra)
    return data


class Base(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="kbv-v19-")
        store.ensure_vault(self.root)
        self._index = mock.patch.dict(
            os.environ, {"KB_INDEX_PATH": os.path.join(self.root, "_index", "index.db")})
        self._index.start()

    def tearDown(self):
        self._index.stop()
        shutil.rmtree(self.root, ignore_errors=True)

    def seed(self, entry_id, type_, title, body, date_str="2026-12-10", **extra):
        path = store.path_for(self.root, entry_id, type_, date_str)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        data = store.render_document(meta_for(entry_id, type_, title, date_str, **extra),
                                     body).encode("utf-8")
        with open(path, "wb") as handle:
            handle.write(data)
        return path

    def put(self, entry_id, payload):
        return api.update_entry(self.root, entry_id, payload)

    def page(self, **params):
        return api.entries(self.root, params)[1]

    def read_bytes(self, path):
        with open(path, "rb") as handle:
            return handle.read()


class TestReadMeta(Base):
    def test_read_meta_parses_header_without_body(self):
        path = self.seed("m1", "scratch", "标题", "第一行\n第二行\n")
        meta = store.read_meta(path)
        self.assertEqual(meta["id"], "m1")
        self.assertEqual(meta["title"], "标题")
        self.assertEqual(meta["tags"], [])


class TestMetaOnlyUpdate(Base):
    def test_write_meta_only_keeps_crlf_body_bytes(self):
        body = b"a\r\nb\r\n"
        head = ("---\n" + store.serialize_header(
            meta_for("crlf", "scratch", "旧标题", "2026-12-10")) + "---\n").encode("utf-8")
        path = os.path.join(self.root, "00-inbox", "crlf.md")
        with open(path, "wb") as handle:
            handle.write(head + body)
        before_hash = hashlib.md5(body).hexdigest()

        meta = store.read_meta(path)
        meta["title"] = "新标题"
        store.write_meta_only(path, meta)

        raw = self.read_bytes(path)
        self.assertTrue(raw.endswith(body))
        self.assertEqual(raw.count(b"\r\n"), 2)
        self.assertEqual(hashlib.md5(raw[len(raw) - len(body):]).hexdigest(), before_hash)
        self.assertEqual(store.read_entry(path)[0]["title"], "新标题")

    def test_put_title_only_preserves_crlf_and_returns_200(self):
        path = self.seed("crlf-api", "scratch", "旧标题", "a\r\nb\r\n")
        before = self.read_bytes(path)
        before_body = store.split_header_bytes(before)[1]

        status, payload = self.put("crlf-api", {
            "meta": {"title": "新标题"},
            "base_mtime": int(os.path.getmtime(path)),
        })
        self.assertEqual(status, 200, payload)
        after = self.read_bytes(path)
        self.assertEqual(store.split_header_bytes(after)[1], before_body)
        self.assertEqual(after.count(b"\r\n"), before.count(b"\r\n"))
        meta, body = store.read_entry(path)
        self.assertEqual(meta["title"], "新标题")
        self.assertEqual(body, "a\r\nb\r\n")

    def test_put_with_body_still_rewrites_body(self):
        path = self.seed("rewrite", "scratch", "标题", "旧正文")
        status, payload = self.put("rewrite", {"body": "新正文"})
        self.assertEqual(status, 200, payload)
        self.assertEqual(store.read_entry(path)[1], "新正文")


class TestBaseMtime(Base):
    def test_put_stale_base_mtime_returns_409_without_write(self):
        path = self.seed("conflict", "scratch", "标题", "正文")
        before = self.read_bytes(path)
        stale = int(os.path.getmtime(path)) - 10
        status, payload = self.put("conflict", {"body": "改了", "base_mtime": stale})
        self.assertEqual(status, 409, payload)
        self.assertEqual(payload["error"], "条目已被外部修改")
        self.assertEqual(payload["field"], "base_mtime")
        self.assertIsInstance(payload["server_mtime"], int)
        self.assertEqual(self.read_bytes(path), before)

    def test_put_matching_or_absent_base_mtime_succeeds(self):
        path = self.seed("mtime-ok", "scratch", "标题", "正文")
        status, payload = self.put("mtime-ok", {
            "meta": {"title": "改一"}, "base_mtime": int(os.path.getmtime(path))})
        self.assertEqual(status, 200, payload)
        status, payload = self.put("mtime-ok", {"meta": {"title": "改二"}})
        self.assertEqual(status, 200, payload)
        self.assertEqual(store.read_entry(path)[0]["title"], "改二")


class TestPagedEntries(Base):
    def test_paged_shape_total_has_more_and_body_reads(self):
        for i in range(1, 8):
            self.seed("p%d" % i, "scratch", "条目%d" % i, "正文%d" % i,
                      date_str="2026-12-%02d" % i)
        first = self.page(page="1", page_size="3")
        self.assertEqual(first["total"], 7)
        self.assertEqual(first["page"], 1)
        self.assertEqual(first["page_size"], 3)
        self.assertEqual(len(first["entries"]), 3)
        self.assertTrue(first["has_more"])
        self.assertLessEqual(first["body_reads"], 3)

        last = self.page(page="3", page_size="3")
        self.assertEqual(len(last["entries"]), 1)
        self.assertFalse(last["has_more"])
        self.assertEqual(last["body_reads"], 1)

    def test_paged_type_total_matches_legacy_limit(self):
        for i in range(4):
            self.seed("r%d" % i, "runbook", "手册%d" % i, "步骤%d" % i,
                      date_str="2026-12-0%d" % (i + 1))
        for i in range(3):
            self.seed("s%d" % i, "scratch", "随手%d" % i, "记录%d" % i)
        legacy = api.entries(self.root, {"type": "runbook", "limit": "500"})[1]["entries"]
        paged = self.page(type="runbook", page="1", page_size="20")
        self.assertEqual(paged["total"], 4)
        self.assertEqual(paged["total"], len(legacy))

    def test_page_filters_before_counting_and_slicing(self):
        self.seed("match", "runbook", "符合全部条件", "步骤", status="published",
                  pinned=True, systems=["kubernetes", "etcd"])
        self.seed("wrong-status", "runbook", "状态不同", "步骤", status="draft",
                  pinned=True, systems=["kubernetes", "etcd"])
        self.seed("not-pinned", "runbook", "未置顶", "步骤", status="published",
                  systems=["kubernetes", "etcd"])
        self.seed("wrong-component", "runbook", "组件不同", "步骤", status="published",
                  pinned=True, systems=["kubernetes"])
        filters = {"status": "published", "pinned": "1",
                   "component": "etcd", "system": "kubernetes"}
        payload = self.page(page="1", page_size="1", **filters)
        self.assertEqual(payload["total"], 1)
        self.assertFalse(payload["has_more"])
        self.assertEqual([item["id"] for item in payload["entries"]], ["match"])
        self.assertEqual(payload["entries"], self.page(**filters)["entries"])

    def test_q_falls_back_to_full_body_read_and_reports_it(self):
        for i in range(5):
            self.seed("q%d" % i, "scratch", "标题%d" % i, "普通正文 %d" % i)
        payload = self.page(q="普通正文", page="1", page_size="2")
        self.assertEqual(payload["total"], 5)
        self.assertEqual(len(payload["entries"]), 2)
        self.assertEqual(payload["body_reads"], 5)

    def test_without_page_keeps_legacy_shape(self):
        for i in range(6):
            self.seed("old%d" % i, "scratch", "旧%d" % i, "正文%d" % i,
                      date_str="2026-12-0%d" % (i + 1))
        status, payload = api.entries(self.root, {"limit": "5"})
        self.assertEqual(status, 200)
        self.assertEqual(len(payload["entries"]), 5)
        # main 的 offset 分页给不分页的清单加了 total / next_offset；条目数仍受 limit 约束
        self.assertEqual(payload.get("total"), 6)
        self.assertEqual(payload.get("next_offset"), 5)


class TestEntryReview(Base):
    def test_review_pending_lifecycle(self):
        body = "步骤一\n"
        meta = meta_for("rb", "runbook", "手册", "2026-12-10",
                        status="verified", env="prod", version="1.4",
                        verify_at="2026-12-10 21:00",
                        verify_body_hash=store.body_hash(body),
                        verify_env="prod", verify_version="1.4")
        path = store.path_for(self.root, "rb", "runbook", "2026-12-10")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(store.render_document(meta, body).encode("utf-8"))

        status, payload = api.get_entry(self.root, "rb")
        self.assertEqual(status, 200)
        self.assertFalse(payload["review"]["pending"])
        self.assertEqual(payload["review"]["reason"], "")
        self.assertEqual(payload["review"]["verified_at"], "2026-12-10 21:00")

        self.assertEqual(self.put("rb", {"body": "步骤二\n"})[0], 200)
        review = api.get_entry(self.root, "rb")[1]["review"]
        self.assertTrue(review["pending"])
        self.assertEqual(review["reason"], "正文已修改")

        meta, current = store.read_entry(path)
        meta["verify_body_hash"] = store.body_hash(current)
        meta["env"] = "prod"
        meta["verify_env"] = "prod"
        store.write_entry(self.root, "rb", meta, current, path=path)
        self.assertEqual(self.put("rb", {"meta": {"env": "test"}})[0], 200)
        review = api.get_entry(self.root, "rb")[1]["review"]
        self.assertTrue(review["pending"])
        self.assertEqual(review["reason"], "适用环境变化")


if __name__ == "__main__":
    unittest.main()
