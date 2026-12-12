import datetime
import json
import os
import tempfile
import unittest
from unittest import mock

from ai import ask, client, redact
from server import api, store


class ModuleWorkflows(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = folder.name
        environ = mock.patch.dict(os.environ, {"KB_INDEX_PATH": os.path.join(self.root, "index.db")})
        environ.start()
        self.addCleanup(environ.stop)

    def note(self, title, body="kubernetes kubelet mount volume permission", **meta):
        result, entry = api.create_entry(self.root, {"type": "runbook", "title": title, "body": body, "meta": meta})
        self.assertEqual(result, 201)
        return entry["id"]

    def test_review_records_evidence_reschedules_and_preserves_body(self):
        entry_id = self.note("Kubernetes", expires="2020-01-01", env="lab", version="1.33")
        _, current = api.get_entry(self.root, entry_id)
        self.assertEqual(api.verify_entry(self.root, entry_id, {
            "revision": current["revision"], "env": "lab", "version": "1.33",
        })[0], 200)
        self.assertEqual(api.update_entry(self.root, entry_id, {"body": "修订正文\r\n"})[0], 200)
        _, before = api.get_entry(self.root, entry_id)
        self.assertTrue(before["review"]["pending"])
        self.assertEqual(api.audit_report(self.root)[1]["stats"]["expiring"], 1)
        due = (datetime.date.today() + datetime.timedelta(days=90)).isoformat()
        payload = {"revision": before["revision"], "reviewer": "运维 #1", "outcome": "verified",
                   "environment": "lab", "version": "1.33",
                   "evidence": '结果: "正常"\n盘符 C:\\Logs', "next_review": due}
        code, entry = api.review_runbook(self.root, entry_id, payload)
        self.assertEqual(code, 200)
        self.assertEqual(entry["meta"]["status"], "verified")
        self.assertEqual(entry["meta"]["expires"], due)
        self.assertEqual(entry["reviews"][-1]["evidence"], payload["evidence"])
        self.assertEqual(entry["body"], before["body"])
        self.assertFalse(entry["review"]["pending"])
        audit = api.audit_report(self.root)[1]
        self.assertEqual(audit["stats"]["pending_review"], 0)
        self.assertEqual(api.audit_report(self.root)[1]["stats"]["expiring"], 0)
        self.assertEqual(api.review_runbook(self.root, entry_id, payload)[0], 409)
        self.assertEqual(len(api.entry_history(self.root, entry_id)[1]["items"]), 3)

    def test_tag_merge_deduplicates_and_remains_recoverable(self):
        first = self.note("First", tags=["k8s", "Kubernetes", "runbook"])
        self.note("Second", tags=["k8s"])
        top = api.tags(self.root)[1]["items"][0]
        self.assertEqual({key: top[key] for key in ("name", "count")}, {"name": "k8s", "count": 2})
        status, result = api.rename_tag(self.root, {"from": "k8s", "to": "Kubernetes"})
        self.assertEqual((status, result), (200, {"updated": 2, "failed": []}))
        self.assertEqual(api.get_entry(self.root, first)[1]["meta"]["tags"], ["Kubernetes", "runbook"])
        self.assertEqual(api.entries(self.root, {"tag": "Kubernetes"})[1]["total"], 2)
        self.assertEqual(len(api.entry_history(self.root, first)[1]["items"]), 1)

    def test_followup_uses_history_for_retrieval_and_redacts_all_context(self):
        entry_id = self.note("Kubernetes kubelet volume")
        reply = {"content": json.dumps({"answer": "修正判断", "cites": [{"id": entry_id}]})}
        with mock.patch.object(client, "enabled", return_value=True), \
                mock.patch.object(redact, "ai_disabled", return_value=False), \
                mock.patch.object(client, "chat", return_value=reply) as model:
            status, data = ask.handle(self.root, {
                "mode": "diagnose", "q": "zxqwyv",
                "history": [{"q": "kubernetes kubelet volume", "answer": "原判断指向 10.22.0.151"}],
                "observation": "新记录来自 10.22.0.152",
            })
        self.assertEqual(status, 200)
        self.assertFalse(data["refused"])
        self.assertEqual(data["passages"][0]["revision"], api.get_entry(self.root, entry_id)[1]["revision"])
        sent = model.call_args.args[0][1]["content"]
        self.assertIn("原判断", sent)
        self.assertIn("新记录", sent)
        self.assertNotIn("10.22.0.151", sent)
        self.assertNotIn("10.22.0.152", sent)
        self.assertGreaterEqual(data["redacted"], 2)


if __name__ == "__main__":
    unittest.main()
