"""从标签生成组件关联：GET /api/components/tag-candidates + POST /api/components/from-tags。"""

import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import api, store  # noqa: E402


class FromTagsCase(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="kbv-tags-")
        store.ensure_vault(self.root)
        self._index = mock.patch.dict(
            os.environ, {"KB_INDEX_PATH": os.path.join(self.root, "_index", "index.db")})
        self._index.start()

    def tearDown(self):
        self._index.stop()
        shutil.rmtree(self.root, ignore_errors=True)

    def note(self, type_="command", title="笔记", systems=None, tags=None,
             body="正文", date_str="2026-12-05", folder=None):
        extra = {}
        if systems is not None:
            extra["systems"] = systems
        if tags is not None:
            extra["tags"] = tags
        payload = {"type": type_, "title": title, "body": body,
                   "date": date_str, "meta": extra}
        if folder:
            payload["folder"] = folder
        status, data = api.create_entry(self.root, payload)
        self.assertEqual(status, 201, data)
        return data["id"]

    def meta_of(self, entry_id):
        path = store.find_path(self.root, entry_id)
        self.assertTrue(path, entry_id)
        return store.read_entry(path)

    def run_tags(self, tags, dry_run=False):
        status, payload = api.from_tags(self.root, {"tags": tags, "dry_run": dry_run})
        self.assertEqual(status, 200, payload)
        return payload

    def candidates(self):
        status, payload = api.tag_candidates(self.root)
        self.assertEqual(status, 200, payload)
        return payload


class TestFromTagsMerge(FromTagsCase):
    def test_merges_and_keeps_order(self):
        first = self.note(systems=["Linux"], tags=["etcd", "Kubernetes"])
        second = self.note(systems=["Linux", "etcd"], tags=["etcd", "Kubernetes"])
        done = self.run_tags(["etcd", "Kubernetes"])
        self.assertEqual(done["updated"], 2, done)
        self.assertEqual(done["skipped"], 0, done)
        self.assertEqual(self.meta_of(first)[0]["systems"],
                         ["Linux", "etcd", "Kubernetes"])
        self.assertEqual(self.meta_of(second)[0]["systems"],
                         ["Linux", "etcd", "Kubernetes"])

    def test_unchanged_note_counts_as_skipped(self):
        self.note(systems=["etcd", "Kubernetes"], tags=["etcd", "Kubernetes"])
        done = self.run_tags(["etcd", "Kubernetes"])
        self.assertEqual((done["updated"], done["skipped"]), (0, 1), done)
        self.assertEqual(done["components"], ["Kubernetes", "etcd"], done)

    def test_only_hits_notes_owning_the_tag(self):
        hit = self.note(systems=[], tags=["etcd"])
        self.note(systems=[], tags=["Kubernetes"])
        done = self.run_tags(["etcd"])
        self.assertEqual(done["updated"], 1, done)
        self.assertEqual(self.meta_of(hit)[0]["systems"], ["etcd"])
        self.assertEqual(len(self.candidates()["items"]), 2)


class TestFromTagsPreserves(FromTagsCase):
    def test_other_fields_and_body_untouched(self):
        entry_id = self.note("guide", "etcd 手册", systems=["Linux"],
                             tags=["etcd"], body="正文第一段\n\n第二段",
                             folder="Kubernetes")
        before = self.meta_of(entry_id)[0]
        self.run_tags(["etcd"])
        meta, body = self.meta_of(entry_id)
        self.assertEqual(body, "正文第一段\n\n第二段")
        self.assertEqual(meta["systems"], ["Linux", "etcd"])
        for field in ("type", "title", "date", "tags", "folder", "status", "id"):
            self.assertEqual(meta.get(field), before.get(field), field)

    def test_updated_kept(self):
        entry_id = self.note(systems=[], tags=["etcd"], date_str="2026-01-02")
        self.assertEqual(self.meta_of(entry_id)[0]["updated"], "2026-01-02")
        self.run_tags(["etcd"])
        updated = self.meta_of(entry_id)[0]["updated"]
        self.assertEqual(updated, "2026-01-02")
        self.assertNotEqual(updated, api.today())

    def test_idempotent_second_call(self):
        self.note(systems=[], tags=["etcd"])
        first = self.run_tags(["etcd"])
        second = self.run_tags(["etcd"])
        self.assertEqual((first["updated"], first["skipped"]), (1, 0), first)
        self.assertEqual((second["updated"], second["skipped"]), (0, 1), second)


class TestFromTagsValidation(FromTagsCase):
    def test_dry_run_does_not_write(self):
        entry_id = self.note(systems=["Linux"], tags=["etcd"])
        done = self.run_tags(["etcd"], dry_run=True)
        self.assertEqual((done["updated"], done["dry_run"]), (1, True), done)
        self.assertEqual(self.meta_of(entry_id)[0]["systems"], ["Linux"])
        self.assertFalse(self.candidates()["items"][0]["linked"])

    def test_empty_or_invalid_tags(self):
        self.note(systems=[], tags=["etcd"])
        for body in ({"tags": []}, {"tags": "etcd"}, {"tags": ["etcd", 3]}, {}):
            status, payload = api.from_tags(self.root, body)
            self.assertEqual(status, 400, (body, payload))

    def test_unknown_tag(self):
        self.note(systems=[], tags=["etcd"])
        status, payload = api.from_tags(self.root, {"tags": ["nginx"]})
        self.assertEqual(status, 400, payload)
        self.assertIn("nginx", payload["detail"])


class TestTagCandidates(FromTagsCase):
    def test_counts_sort_and_linked(self):
        self.note(systems=["etcd"], tags=["etcd", "巡检"])
        self.note(systems=[], tags=["etcd"])
        self.note(systems=[], tags=["K8s"])
        payload = self.candidates()
        self.assertEqual(payload["scanned"], 3)
        self.assertFalse(payload["degraded"])
        self.assertEqual([row["tag"] for row in payload["items"]],
                         ["etcd", "K8s", "巡检"])
        self.assertEqual([row["count"] for row in payload["items"]], [2, 1, 1])
        self.assertEqual(payload["items"][0]["linked"], True)
        self.assertEqual(payload["items"][1]["linked"], False)

    def test_degraded_when_limit_hit(self):
        for index in range(3):
            self.note(title="笔记 %d" % index, systems=[], tags=["etcd"])
        with mock.patch.object(api, "COMPONENT_SCAN_LIMIT", 2):
            payload = self.candidates()
        self.assertTrue(payload["degraded"], payload)
        self.assertEqual(payload["scanned"], 2)
        self.assertEqual(payload["items"][0]["count"], 2)


if __name__ == "__main__":
    unittest.main()
