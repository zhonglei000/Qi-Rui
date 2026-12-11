"""v19 BE-1：Runbook 验证闭环 / 故障—问题—变更关联（契约 §4.19）。

运行：python3 -m unittest tests.test_verify_chain -v
"""

import hashlib
import os
import re
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import api, store  # noqa: E402

VERIFY_KEYS = ("verify_at", "verify_body_hash", "verify_env", "verify_version",
               "verify_evidence")
TIME_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")


def sha16(body):
    return hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]


class Base(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="kbvc-")
        store.ensure_vault(self.root)
        self._env = mock.patch.dict(
            os.environ, {"KB_INDEX_PATH": os.path.join(self.root, "_index.db")})
        self._env.start()

    def tearDown(self):
        self._env.stop()
        shutil.rmtree(self.root, ignore_errors=True)

    def write(self, entry_id, type_, title, body="正文", status="draft", **extra):
        meta = {"id": entry_id, "type": type_, "title": title, "date": "2026-12-10",
                "updated": "2026-12-10", "status": status,
                "systems": [], "tags": [], "related": [], "relations": []}
        meta.update(extra)
        store.write_entry(self.root, entry_id, meta, body)
        return entry_id

    def verify(self, entry_id, env="prod", version="1.4", evidence=("手动执行成功",)):
        return api.verify_entry(self.root, entry_id,
                                {"env": env, "version": version,
                                 "revision": api.get_entry(self.root, entry_id)[1]["revision"],
                                 "evidence": list(evidence)})

    def summarize(self, entry_id):
        path = store.find_path(self.root, entry_id)
        meta, body = store.read_entry(path)
        return store.summarize(meta, body, path)

    def meta(self, entry_id):
        meta, _body = store.read_entry(store.find_path(self.root, entry_id))
        return meta

    def raw(self, entry_id):
        with open(store.find_path(self.root, entry_id), "rb") as handle:
            return handle.read()


class TestVerifyFields(Base):
    def test_missing_verify_fields_keep_shape(self):
        self.write("rb-1", "runbook", "未验证")
        item = self.summarize("rb-1")
        for key in VERIFY_KEYS:
            self.assertIn(key, item)
        self.assertEqual(item["verify_at"], "")
        self.assertEqual(item["verify_body_hash"], "")
        self.assertEqual(item["verify_env"], "")
        self.assertEqual(item["verify_version"], "")
        self.assertEqual(item["verify_evidence"], [])
        self.assertIs(item["review_pending"], False)
        self.assertEqual(item["review_reason"], "")

    def test_verified_without_snapshot_is_pending(self):
        self.write("rb-1", "runbook", "手写已验证", status="verified")
        item = self.summarize("rb-1")
        self.assertIs(item["review_pending"], True)
        self.assertEqual(item["review_reason"], "正文已修改")

    def test_non_runbook_never_pending(self):
        self.write("cmd-1", "command", "命令", status="verified")
        item = self.summarize("cmd-1")
        self.assertIs(item["review_pending"], False)
        self.assertEqual(item["review_reason"], "")


class TestVerifyEndpoint(Base):
    def test_verify_requires_current_revision(self):
        self.write("rb-1", "runbook", "etcd 重启", "原始正文\n")
        old = api.get_entry(self.root, "rb-1")[1]["revision"]
        self.assertEqual(api.update_entry(self.root, "rb-1", {"body": "修改后的正文\n"})[0], 200)
        before = self.raw("rb-1")
        evidence = {"env": "prod", "version": "1.4", "evidence": ["手动执行成功"]}
        self.assertEqual(api.verify_entry(self.root, "rb-1", evidence)[0], 428)
        self.assertEqual(api.verify_entry(self.root, "rb-1", dict(evidence, revision=old))[0], 409)
        self.assertEqual(self.raw("rb-1"), before)
        self.assertEqual(self.verify("rb-1")[0], 200)

    def test_verify_writes_snapshot_hash_and_evidence(self):
        body = "## 步骤\n1. systemctl restart etcd\n"
        self.write("rb-1", "runbook", "etcd 重启", body, env="prod", version="1.4")
        status, payload = self.verify("rb-1", env="prod", version="1.4",
                                      evidence=["2026-12-10 21:00 手动执行 systemctl restart etcd 成功"])
        self.assertEqual(status, 200, payload)
        entry = payload["entry"]
        self.assertEqual(entry["id"], "rb-1")
        self.assertEqual(entry["status"], "verified")
        self.assertEqual(entry["verify_body_hash"], sha16(body))
        self.assertEqual(entry["verify_env"], "prod")
        self.assertEqual(entry["verify_version"], "1.4")
        self.assertEqual(entry["verify_evidence"],
                         ["2026-12-10 21:00 手动执行 systemctl restart etcd 成功"])
        self.assertTrue(TIME_RE.match(entry["verify_at"]), entry["verify_at"])
        self.assertIs(entry["review_pending"], False)
        self.assertEqual(entry["review_reason"], "")
        saved = self.meta("rb-1")
        self.assertEqual(saved["status"], "verified")
        self.assertEqual(saved["verify_body_hash"], sha16(body))
        self.assertEqual(saved["verify_evidence"],
                         ["2026-12-10 21:00 手动执行 systemctl restart etcd 成功"])
        # 写盘前快照：历史里有一份旧字节
        self.assertEqual(len(store.list_history(self.root, "rb-1")), 1)

    def test_review_pending_body_env_version(self):
        self.write("rb-1", "runbook", "etcd 重启", "原始正文\n", env="prod", version="1.4")
        self.assertEqual(self.verify("rb-1")[0], 200)
        status, _ = api.update_entry(self.root, "rb-1", {"body": "原始正文改\n"})
        self.assertEqual(status, 200)
        item = self.summarize("rb-1")
        self.assertIs(item["review_pending"], True)
        self.assertEqual(item["review_reason"], "正文已修改")

        self.assertEqual(self.verify("rb-1")[0], 200)
        status, _ = api.update_entry(self.root, "rb-1", {"meta": {"env": "staging"}})
        self.assertEqual(status, 200)
        self.assertEqual(self.summarize("rb-1")["review_reason"], "适用环境变化")

        self.assertEqual(self.verify("rb-1", env="staging")[0], 200)
        status, _ = api.update_entry(self.root, "rb-1", {"meta": {"version": "1.5"}})
        self.assertEqual(status, 200)
        self.assertEqual(self.summarize("rb-1")["review_reason"], "适用版本变化")

    def test_title_only_change_keeps_not_pending(self):
        self.write("rb-1", "runbook", "etcd 重启", "正文\n", env="prod", version="1.4")
        self.assertEqual(self.verify("rb-1")[0], 200)
        before = self.meta("rb-1")
        status, payload = api.update_entry(self.root, "rb-1",
                                           {"meta": {"title": "etcd 重启（新标题）",
                                                     "tags": ["etcd"]}})
        self.assertEqual(status, 200, payload)
        item = self.summarize("rb-1")
        self.assertIs(item["review_pending"], False)
        self.assertEqual(item["review_reason"], "")
        after = self.meta("rb-1")
        for key in VERIFY_KEYS:
            self.assertEqual(after.get(key), before.get(key))

    def test_environment_supports_custom_scope_and_rejects_multiline(self):
        self.write("rb-1", "runbook", "etcd")
        status, payload = self.verify("rb-1", env="生产 / 华东集群")
        self.assertEqual(status, 200)
        self.assertEqual(payload["entry"]["verify_env"], "生产 / 华东集群")
        for bad in ("", "prod\nlab", "p" * 121):
            status, payload = self.verify("rb-1", env=bad)
            self.assertEqual(status, 400)
            self.assertEqual(payload["field"], "env")

    def test_version_too_long_rejected(self):
        self.write("rb-1", "runbook", "etcd")
        status, payload = self.verify("rb-1", version="v" * 121)
        self.assertEqual(status, 400)
        self.assertEqual(payload["field"], "version")
        self.assertEqual(self.verify("rb-1", version="v" * 120)[0], 200)

    def test_quick_verify_records_history_and_preserves_review_due_date(self):
        version = "Kubernetes 1.33 / containerd 2.0 / Ubuntu 24.04 / build 2026-12"
        self.write("rb-1", "runbook", "手册", "两行\r\n步骤\r\n",
                   env="prod", version=version, expires="2027-03-01")
        before = self.raw("rb-1")
        status, result = self.verify("rb-1", env="lab", version=version, evidence=["实验结果"])
        self.assertEqual(status, 200, result)
        pending = result["runbook"]
        self.assertTrue(pending["review"]["pending"])
        self.assertEqual(pending["review"]["reason"], "适用环境变化")
        self.assertEqual(pending["reviews"][0]["source"], "quick_verify")
        self.assertEqual(pending["reviews"][0]["evidence"], "实验结果")
        self.assertEqual(pending["meta"]["expires"], "2027-03-01")
        status, result = self.verify("rb-1", env="prod", version=version, evidence=["生产结果"])
        self.assertEqual(status, 200, result)
        self.assertFalse(result["runbook"]["review"]["pending"])
        self.assertEqual([r["evidence"] for r in result["runbook"]["reviews"]], ["实验结果", "生产结果"])
        self.assertEqual(store.split_header_bytes(self.raw("rb-1"))[1],
                         store.split_header_bytes(before)[1])

    def test_evidence_limits(self):
        self.write("rb-1", "runbook", "etcd")
        status, payload = self.verify("rb-1", evidence=["ok"] * 21)
        self.assertEqual(status, 400)
        self.assertEqual(payload["field"], "evidence")
        status, payload = self.verify("rb-1", evidence=["字" * 201])
        self.assertEqual(status, 400)
        self.assertEqual(payload["field"], "evidence")
        self.assertEqual(self.verify("rb-1", evidence=["字" * 200])[0], 200)

    def test_non_runbook_rejected(self):
        self.write("g-1", "guide", "指南")
        status, payload = self.verify("g-1")
        self.assertEqual(status, 400)
        self.assertEqual(payload, {"error": "仅 Runbook 支持验证", "detail": ""})

    def test_unknown_id_404(self):
        status, payload = api.verify_entry(self.root, "no-such", {"env": "prod"})
        self.assertEqual(status, 404)
        self.assertEqual(payload["error"], "条目不存在")


class TestPutGate(Base):
    def test_put_status_verified_blocked_and_file_untouched(self):
        self.write("rb-1", "runbook", "etcd 重启", "正文\n")
        before = self.raw("rb-1")
        status, payload = api.update_entry(self.root, "rb-1",
                                           {"meta": {"status": "verified"}})
        self.assertEqual(status, 400)
        self.assertEqual(payload, {"error": "请通过验证入口标记",
                                   "detail": "POST /api/entry/<id>/verify",
                                   "field": "status"})
        self.assertEqual(self.raw("rb-1"), before)
        self.assertEqual(self.meta("rb-1")["status"], "draft")

    def test_put_verified_allowed_when_hash_matches(self):
        self.write("rb-1", "runbook", "etcd 重启", "正文\n")
        self.assertEqual(self.verify("rb-1")[0], 200)
        status, payload = api.update_entry(self.root, "rb-1",
                                           {"meta": {"status": "verified"}})
        self.assertEqual(status, 200, payload)
        self.assertEqual(self.meta("rb-1")["status"], "verified")

    def test_put_verified_with_changed_body_blocked(self):
        self.write("rb-1", "runbook", "etcd 重启", "正文\n")
        self.assertEqual(self.verify("rb-1")[0], 200)
        status, payload = api.update_entry(self.root, "rb-1",
                                           {"meta": {"status": "verified"},
                                            "body": "改了\n"})
        self.assertEqual(status, 400)
        self.assertEqual(payload["field"], "status")

    def test_put_body_of_verified_runbook_still_allowed(self):
        self.write("rb-1", "runbook", "etcd 重启", "正文\n")
        self.assertEqual(self.verify("rb-1")[0], 200)
        status, payload = api.update_entry(self.root, "rb-1", {"body": "改了一个字\n"})
        self.assertEqual(status, 200, payload)
        self.assertIs(self.summarize("rb-1")["review_pending"], True)


class TestAuditPending(Base):
    def test_pending_review_matches_stats(self):
        self.write("rb-1", "runbook", "已偏离", "正文\n", env="prod", version="1.4")
        self.assertEqual(self.verify("rb-1")[0], 200)
        self.assertEqual(api.update_entry(self.root, "rb-1", {"body": "正文改\n"})[0], 200)
        self.write("rb-2", "runbook", "干净", "正文\n", env="prod", version="1.4",
                   folder="平台/etcd")
        self.assertEqual(self.verify("rb-2")[0], 200)
        self.write("rb-3", "runbook", "草稿")
        self.write("g-1", "guide", "指南")

        status, payload = api.audit_report(self.root)
        self.assertEqual(status, 200)
        self.assertEqual(list(payload), ["untagged", "deadlinks", "duplicates",
                                         "stale", "expiring", "pending_review", "stats"])
        pending = payload["pending_review"]
        self.assertEqual([row["id"] for row in pending], ["rb-1"])
        self.assertEqual(sorted(pending[0]), ["folder", "id", "reason", "title", "verify_at"])
        self.assertEqual(pending[0]["reason"], "正文已修改")
        self.assertEqual(pending[0]["title"], "已偏离")
        self.assertEqual(pending[0]["folder"], "")
        self.assertEqual(payload["stats"]["pending_review"], len(pending))
        self.assertEqual(payload["stats"]["pending_review"], 1)

    def test_pending_review_over_limit_reports_total_and_has_second_page(self):
        for i in range(201):
            self.write("pending-%03d" % i, "runbook", "手册 %03d" % i,
                       status="verified", systems=["lab"])
        _, first = api.audit_report(self.root, {"pending_page": "1"})
        _, second = api.audit_report(self.root, {"pending_page": "2"})
        self.assertEqual(first["stats"]["pending_review"], 201)
        self.assertTrue(first["truncated"])
        self.assertEqual(first["pending_review_pagination"], {"page": 1, "pages": 2})
        self.assertEqual(len(first["pending_review"]), 200)
        self.assertEqual([row["id"] for row in second["pending_review"]], ["pending-200"])
        self.assertEqual(second["pending_review_pagination"], {"page": 2, "pages": 2})


class TestChain(Base):
    def test_out_edges_first_then_in_edges_and_broken(self):
        self.write("p-1", "problem", "etcd OOM")
        self.write("rb-1", "runbook", "etcd 重启", "正文\n",
                   relations=["problem:p-1", "runbook:missing-rb"])
        self.write("i-1", "incident", "etcd 5xx", "正文\n", relations=["runbook:rb-1"])
        self.write("g-1", "guide", "无关指南")
        status, payload = api.entry_chain(self.root, "rb-1")
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["id"], "rb-1")
        self.assertEqual([node["id"] for node in payload["chain"]],
                         ["p-1", "missing-rb", "i-1"])
        self.assertEqual(sorted(payload["chain"][0]),
                         ["exists", "id", "status", "title", "type", "verified"])
        first, missing, in_edge = payload["chain"]
        self.assertEqual((first["type"], first["title"], first["exists"]),
                         ("problem", "etcd OOM", True))
        self.assertEqual((missing["type"], missing["exists"], missing["title"]),
                         ("runbook", False, ""))
        self.assertEqual((in_edge["type"], in_edge["id"], in_edge["exists"]),
                         ("incident", "i-1", True))
        self.assertEqual(payload["broken"], ["runbook:missing-rb"])
        self.assertEqual(payload["scanned"], 4)
        self.assertNotIn("degraded", payload)

    def test_chain_verified_flag(self):
        self.write("rb-1", "runbook", "etcd 重启", "正文\n", env="prod", version="1.4")
        self.assertEqual(self.verify("rb-1")[0], 200)
        self.write("i-1", "incident", "etcd 5xx", "正文\n", relations=["runbook:rb-1"])
        status, payload = api.entry_chain(self.root, "i-1")
        self.assertEqual(status, 200)
        node = [item for item in payload["chain"] if item["id"] == "rb-1"][0]
        self.assertIs(node["verified"], True)
        self.assertEqual(node["status"], "verified")

    def test_malformed_relation_goes_to_broken(self):
        self.write("p-1", "problem", "etcd OOM")
        self.write("rb-1", "runbook", "etcd", "正文\n",
                   relations=["problem", "bogus:p-1", "runbook:p-1"])
        status, payload = api.entry_chain(self.root, "rb-1")
        self.assertEqual(status, 200)
        self.assertEqual(payload["broken"], ["problem", "bogus:p-1"])
        self.assertEqual([node["id"] for node in payload["chain"]], ["p-1"])

    def test_chain_unknown_entry_404(self):
        status, payload = api.entry_chain(self.root, "no-such")
        self.assertEqual(status, 404)
        self.assertEqual(payload["error"], "条目不存在")

    def test_chain_degraded_at_scan_limit(self):
        for index in range(4):
            self.write("e-%d" % index, "guide", "条目 %d" % index)
        with mock.patch.object(api, "RELATION_SCAN_LIMIT", 2):
            status, payload = api.entry_chain(self.root, "e-0")
        self.assertEqual(status, 200)
        self.assertEqual(payload["scanned"], 2)
        self.assertIs(payload["degraded"], True)

    def test_aggregate_chain_counts_match(self):
        self.write("sys-1", "system", "Etcd 组件", "正文\n", component="etcd",
                   relations=["incident:i-1", "problem:p-1", "runbook:rb-1",
                              "change:c-1", "guide:g-1"])
        for entry_id, type_ in (("i-1", "incident"), ("p-1", "problem"),
                                ("rb-1", "runbook"), ("c-1", "change"),
                                ("g-1", "guide")):
            self.write(entry_id, type_, entry_id + " 标题")
        self.write("rb-2", "runbook", "入边 runbook", "正文\n", relations=["system:sys-1"])

        status, payload = api.entry_aggregate(self.root, "sys-1")
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["chain"],
                         {"incident": 1, "problem": 1, "change": 1, "runbook": 2})
        status, chain = api.entry_chain(self.root, "sys-1")
        self.assertEqual(status, 200)
        counted = {name: 0 for name in ("incident", "problem", "change", "runbook")}
        for node in chain["chain"]:
            if node["type"] in counted:
                counted[node["type"]] += 1
        self.assertEqual(payload["chain"], counted)


class TestRelationsField(Base):
    def test_relations_roundtrip_and_known_order(self):
        self.assertIn("relations", store.LIST_FIELDS)
        self.assertIn("relations", store.KNOWN_ORDER)
        for key in ("verify_at", "verify_body_hash", "verify_env", "verify_version",
                    "verify_evidence"):
            self.assertIn(key, store.KNOWN_ORDER)
        self.assertGreater(store.KNOWN_ORDER.index("relations"),
                           store.KNOWN_ORDER.index("component"))
        self.write("rb-1", "runbook", "etcd", "正文\n",
                   relations=["problem:2026-12-01-etcd-oom",
                              "runbook:2026-11-20-etcd-restart"])
        meta = self.meta("rb-1")
        self.assertEqual(meta["relations"], ["problem:2026-12-01-etcd-oom",
                                             "runbook:2026-11-20-etcd-restart"])
        with open(store.find_path(self.root, "rb-1"), "r", encoding="utf-8") as handle:
            text = handle.read()
        # 含 ":" 的值按 §3 序列化规则加引号，读回仍是同一个字符串
        self.assertIn('relations: ["problem:2026-12-01-etcd-oom", '
                      '"runbook:2026-11-20-etcd-restart"]', text)


if __name__ == "__main__":
    unittest.main()
