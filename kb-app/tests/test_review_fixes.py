"""Regressions for revision protection, task identity, and list completeness."""
import concurrent.futures
import os
import tempfile
import unittest
from unittest import mock

from server import api, store


class AuditFixTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = directory.name
        index_env = mock.patch.dict(os.environ, {
            "KB_INDEX_PATH": os.path.join(self.root, "index.db"),
            "KB_STATE_DIR": self.root,
        })
        index_env.start()
        self.addCleanup(index_env.stop)
        store.ensure_vault(self.root)

    def note(self, entry_id, body="", **fields):
        meta = {"id": entry_id, "title": entry_id, "type": "runbook",
                "date": "2026-12-06", "status": "draft"}
        meta.update(fields)
        store.write_entry(self.root, entry_id, meta, body)

    def get(self, entry_id):
        status, entry = api.get_entry(self.root, entry_id)
        self.assertEqual(status, 200)
        return entry

    def test_concurrent_saves_with_same_revision_have_only_one_winner(self):
        self.note("concurrent", "original")
        revision = self.get("concurrent")["revision"]

        def update(body):
            return api.update_entry(self.root, "concurrent", {"body": body, "revision": revision})

        with concurrent.futures.ThreadPoolExecutor(2) as workers:
            results = list(workers.map(update, ["first", "second"]))
        self.assertEqual(sorted(status for status, _ in results), [200, 409])
        entry = self.get("concurrent")
        self.assertEqual(entry["revision"], next(result["revision"] for status, result in results if status == 200))
        self.assertEqual(len(api.entry_history(self.root, "concurrent")[1]["items"]), 1)

    def test_old_todo_cannot_toggle_note_after_lines_shift(self):
        self.note("tasks", "- [ ] first\n- [ ] second\n")
        old = api.todos(self.root)[1]["items"][0]
        moved = "- [ ] second\n- [ ] first\n"
        api.update_entry(self.root, "tasks", {"body": moved, "revision": old["revision"]})
        result, _ = api.set_task_done(self.root, "tasks", {**old, "done": True})
        self.assertEqual(result, 409)
        self.assertEqual(self.get("tasks")["body"], moved)

    def test_task_patch_preserves_markdown_and_rejects_fenced_lines(self):
        body = "````text\n```\n- [ ] example\n````\n+ [ ] **same**\n+ [ ] **same**\n"
        self.note("example", body)
        entry = self.get("example")
        self.assertEqual([task["line"] for task in entry["tasks"]], [5, 6])
        self.assertEqual(api.set_task_done(self.root, "example", {
            "line": 3, "revision": entry["revision"], "done": True,
        })[0], 409)
        status, updated = api.set_task_done(self.root, "example", {
            "line": 6, "revision": entry["revision"], "done": True,
        })
        self.assertEqual(status, 200)
        self.assertEqual(updated["body"], body[:body.rfind("[ ]")] + "[x] **same**\n")

    def test_status_filter_precedes_pagination_and_has_stable_offsets(self):
        for i in range(201):
            self.note("recent-%03d" % i, date="2026-12-10", status="draft")
        self.note("old-a", status="verified", pinned="true")
        self.note("old-b", status="verified", pinned="true")
        _, first = api.entries(self.root, {"status": "verified", "pinned": "1", "limit": 1})
        _, second = api.entries(self.root, {"status": "verified", "pinned": "1",
                                          "limit": 1, "offset": first["next_offset"]})
        self.assertEqual(first["total"], 2)
        self.assertEqual(second["total"], 2)
        self.assertIsNone(second["next_offset"])
        self.assertEqual({first["entries"][0]["id"], second["entries"][0]["id"]}, {"old-a", "old-b"})

    def test_component_directory_and_page_include_all_entries(self):
        self.note("overview", type="system", title="Kubernetes")
        for i in range(501):
            systems = ["Kubernetes", "kubernetes"] if i % 2 else ["kubernetes"]
            self.note("kb-%03d" % i, systems=systems)
        _, directory = api.components(self.root)
        _, page = api.entry_aggregate(self.root, "overview")
        self.assertEqual(len(directory["items"]), 1)
        self.assertEqual(directory["items"][0]["docId"], "overview")
        self.assertEqual(directory["items"][0]["count"], 501)
        self.assertEqual(page["total"], 501)
        self.assertEqual(len(page["groups"]["runbook"]), 501)


if __name__ == "__main__":
    unittest.main()
