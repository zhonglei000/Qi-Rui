"""P1 字段读取 / 过滤 / 聚合 / 到期体检。

运行：python3 -m unittest tests.test_p1_fields -v
"""

import datetime
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from search import index, query  # noqa: E402
from server import api, store  # noqa: E402

NEW_KEYS = ("risk", "readonly", "env", "expires", "severity", "signature", "command")
OLD_KEYS = ("id", "type", "folder", "title", "date", "status", "systems", "tags",
            "excerpt", "chars", "pinned", "mtime")


class P1Case(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="kbp1-")
        self.index_dir = tempfile.mkdtemp(prefix="kbp1-idx-")
        self.index_file = os.path.join(self.index_dir, "index.db")
        store.ensure_vault(self.root)
        self.env = mock.patch.dict(os.environ, {"KB_INDEX_PATH": self.index_file})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(self.root, ignore_errors=True)
        shutil.rmtree(self.index_dir, ignore_errors=True)

    def write(self, entry_id, type_, title, body="", systems=(), tags=(),
              date="2026-12-05", **extra):
        meta = {"id": entry_id, "type": type_, "title": title, "date": date,
                "updated": date, "status": "verified",
                "systems": list(systems), "tags": list(tags), "related": []}
        meta.update(extra)
        store.write_entry(self.root, entry_id, meta, body)
        return entry_id

    def item(self, entry_id, **kwargs):
        items = store.list_entries(self.root, **kwargs)
        found = [row for row in items if row["id"] == entry_id]
        self.assertEqual(len(found), 1, "条目未出现: " + entry_id)
        return found[0]

    def reindex(self):
        index.rebuild(self.root, self.index_file)


class TestSummarizeFields(P1Case):
    def test_reads_v2_fields(self):
        self.write("cmd-1", "command", "重启 Nginx", "## 命令本体\n",
                   risk="high", readonly="true", env="prod",
                   expires="2026-12-31", severity="P2",
                   signature=["OOMKilled", "mysqld 被 OOM Killer 杀死"],
                   command="systemctl restart nginx")
        item = self.item("cmd-1")
        self.assertEqual(item["risk"], "high")
        self.assertIs(item["readonly"], True)
        self.assertEqual(item["env"], "prod")
        self.assertEqual(item["expires"], "2026-12-31")
        self.assertEqual(item["severity"], "P2")
        self.assertEqual(item["signature"], ["OOMKilled", "mysqld 被 OOM Killer 杀死"])
        self.assertEqual(item["command"], "systemctl restart nginx")

    def test_missing_fields_keep_shape(self):
        self.write("rb-1", "runbook", "没有新字段")
        item = self.item("rb-1")
        self.assertEqual(item["risk"], "")
        self.assertIs(item["readonly"], False)
        self.assertEqual(item["env"], "")
        self.assertEqual(item["expires"], "")
        self.assertEqual(item["severity"], "")
        self.assertEqual(item["command"], "")
        self.assertEqual(item["signature"], [])
        for key in OLD_KEYS + NEW_KEYS:
            self.assertIn(key, item)

    def test_readonly_false_is_bool(self):
        self.write("cmd-2", "command", "只读命令", "## 命令本体\n", readonly="false")
        self.assertIs(self.item("cmd-2")["readonly"], False)

    def test_unparsed_entry_keeps_same_shape(self):
        directory = os.path.join(self.root, store.TYPE_DIRS["command"])
        os.makedirs(directory, exist_ok=True)
        with open(os.path.join(directory, "broken.md"), "w", encoding="utf-8") as handle:
            handle.write("---\n  bad: 缩进行\n---\n\n正文\n")
        items = store.list_entries(self.root)
        self.assertEqual(len(items), 1)
        self.assertTrue(items[0].get("unparsed"))
        for key in OLD_KEYS + NEW_KEYS:
            self.assertIn(key, items[0])


class TestListFilters(P1Case):
    def setUp(self):
        super().setUp()
        self.write("a", "runbook", "MySQL 慢查询", systems=["MySQL", "prod-db"],
                   risk="high", env="prod")
        self.write("b", "runbook", "etcd 选举", systems=["etcd"], risk="low", env="staging")
        self.write("c", "change", "mysql 升级", systems=["mysql"], risk="medium", env="lab")
        self.write("d", "runbook", "无字段条目", systems=["MySQL"])

    def ids(self, **kwargs):
        return sorted(row["id"] for row in store.list_entries(self.root, **kwargs))

    def test_no_filter_keeps_all(self):
        self.assertEqual(self.ids(), ["a", "b", "c", "d"])

    def test_system_is_case_insensitive_any_member(self):
        self.assertEqual(self.ids(system="mysql"), ["a", "c", "d"])
        self.assertEqual(self.ids(system="  MYsql "), ["a", "c", "d"])
        self.assertEqual(self.ids(system="prod-db"), ["a"])
        self.assertEqual(self.ids(system="nginx"), [])

    def test_risk_multi_value_any(self):
        self.assertEqual(self.ids(risk="high"), ["a"])
        self.assertEqual(self.ids(risk="High,medium"), ["a", "c"])
        self.assertEqual(self.ids(risk="low"), ["b"])

    def test_env_multi_value_any(self):
        self.assertEqual(self.ids(env="prod,lab"), ["a", "c"])
        self.assertEqual(self.ids(env="any"), [])

    def test_filters_combine(self):
        self.assertEqual(self.ids(system="mysql", risk="high", env="prod"), ["a"])

    def test_unknown_risk_and_env_are_400(self):
        status, payload = api.entries(self.root, {"risk": "bogus"})
        self.assertEqual(status, 400)
        self.assertEqual(payload["error"], "未知 risk")
        self.assertEqual(payload["field"], "risk")
        status, payload = api.entries(self.root, {"env": "bogus"})
        self.assertEqual(status, 400)
        self.assertEqual(payload["error"], "未知 env")
        self.assertEqual(payload["field"], "env")
        status, payload = api.entries(self.root, {"risk": "high"})
        self.assertEqual(status, 200)
        self.assertEqual([row["id"] for row in payload["entries"]], ["a"])


class TestAggregate(P1Case):
    def setUp(self):
        super().setUp()
        self.write("sys-etcd", "system", "Etcd 组件", "## 定位\n",
                   component="etcd", systems=["etcd"])
        self.write("inc-1", "incident", "etcd 选举失败", systems=["etcd", "k8s"],
                   date="2026-12-01")
        self.write("inc-2", "incident", "etcd 磁盘满", systems=["etcd"], date="2026-12-03")
        self.write("rb-1", "runbook", "etcd 恢复", systems=["etcd"], date="2026-12-02")
        self.write("cmd-1", "command", "etcdctl 体检", systems=["etcd"], date="2026-12-04")
        self.write("other", "guide", "别的组件", systems=["nginx"], date="2026-12-05")

    def test_groups_by_component(self):
        status, payload = api.entry_aggregate(self.root, "sys-etcd")
        self.assertEqual(status, 200)
        self.assertEqual(payload["component"], "etcd")
        # 计数口径与 components() / entries?system= 一致：组件笔记自身也计入。
        self.assertEqual(payload["total"], 5)
        groups = payload["groups"]
        self.assertEqual(sorted(groups), ["command", "incident", "runbook", "system"])
        self.assertEqual([row["id"] for row in groups["incident"]], ["inc-2", "inc-1"])
        self.assertEqual([row["id"] for row in groups["runbook"]], ["rb-1"])
        self.assertEqual([row["id"] for row in groups["command"]], ["cmd-1"])
        self.assertEqual([row["id"] for row in groups["system"]], ["sys-etcd"])
        for rows in groups.values():
            for row in rows:
                self.assertEqual(sorted(row), ["date", "id", "status", "title", "type"])

    def test_component_falls_back_to_title(self):
        self.write("sys-redis", "system", "Redis", "## 定位\n")
        self.write("inc-redis", "incident", "Redis 连接数打满", systems=["Redis"])
        status, payload = api.entry_aggregate(self.root, "sys-redis")
        self.assertEqual(status, 200)
        self.assertEqual(payload["component"], "Redis")
        self.assertEqual([row["id"] for row in payload["groups"]["incident"]], ["inc-redis"])

    def test_component_without_backlinks_counts_itself(self):
        self.write("sys-lone", "system", "Lone 组件", "## 定位\n",
                   component="lone", systems=["lone"])
        status, payload = api.entry_aggregate(self.root, "sys-lone")
        self.assertEqual(status, 200)
        self.assertEqual(payload["total"], 1)
        self.assertEqual([row["id"] for row in payload["groups"]["system"]], ["sys-lone"])

    def test_non_system_entry_is_400(self):
        status, payload = api.entry_aggregate(self.root, "rb-1")
        self.assertEqual(status, 400)
        self.assertEqual(payload["error"], "仅 system 条目支持聚合")
        self.assertEqual(payload["field"], "type")

    def test_missing_entry_is_404(self):
        status, payload = api.entry_aggregate(self.root, "no-such-entry")
        self.assertEqual(status, 404)
        self.assertEqual(payload["error"], "条目不存在")


class TestAuditExpiring(P1Case):
    def test_expiring_group_and_legacy_groups(self):
        today = datetime.date.today()
        soon = (today + datetime.timedelta(days=10)).isoformat()
        past = (today - datetime.timedelta(days=5)).isoformat()
        far = (today + datetime.timedelta(days=60)).isoformat()
        self.write("rb-soon", "runbook", "即将到期", tags=["到期"], expires=soon)
        self.write("guide-past", "guide", "已经过期", tags=["到期"], expires=past)
        self.write("rb-far", "runbook", "还早", tags=["到期"], expires=far)
        self.write("rb-none", "runbook", "没有到期日", tags=["到期"])
        self.write("rb-bad", "runbook", "日期写错", tags=["到期"], expires="下个月")

        payload = store.audit(self.root)
        self.assertEqual(list(payload), ["untagged", "deadlinks", "duplicates",
                                         "stale", "expiring", "pending_review", "stats"])
        expiring = payload["expiring"]
        self.assertEqual([row["id"] for row in expiring], ["guide-past", "rb-soon"])
        by_id = {row["id"]: row for row in expiring}
        self.assertEqual(by_id["rb-soon"]["days"], 10)
        self.assertEqual(by_id["guide-past"]["days"], -5)
        self.assertEqual(by_id["rb-soon"]["expires"], soon)
        for row in expiring:
            self.assertEqual(sorted(row), ["days", "expires", "id", "title", "type"])
        # 审计 C2：stats 六键，expiring 计数取代「自己数列表长度」。
        # 契约 §4.19：stats 第七键 pending_review。这里的 4 条 runbook 由 write()
        # 直接写成 status=verified 且没有 verify_body_hash，按派生判据全部待复核。
        self.assertEqual(sorted(row["id"] for row in payload["pending_review"]),
                         ["rb-bad", "rb-far", "rb-none", "rb-soon"])
        self.assertEqual(payload["stats"], {"total": 5, "untagged": 0, "deadlinks": 0,
                                             "duplicates": 0, "stale": 0, "expiring": 2,
                                             "pending_review": 4})
        self.assertEqual(len(payload["expiring"]), 2)
        self.assertEqual(payload["untagged"], [])


class TestSearchFilters(P1Case):
    def setUp(self):
        super().setUp()
        self.write("a", "incident", "磁盘告警一", "根分区磁盘 100%。",
                   systems=["MySQL"], risk="high")
        self.write("b", "incident", "磁盘告警二", "数据盘磁盘 100%。",
                   systems=["etcd"], risk="low")
        self.write("c", "incident", "磁盘告警三", "日志盘磁盘 100%。",
                   systems=["mysql"], risk="medium")

    def search_ids(self, q, **kwargs):
        status, payload = query.search(self.root, q, **kwargs)
        self.assertEqual(status, 200)
        return sorted(row["id"] for row in payload["results"]), payload

    def test_system_filter(self):
        self.reindex()
        ids, payload = self.search_ids("磁盘", system="mysql")
        self.assertEqual(ids, ["a", "c"])
        self.assertEqual(payload["total"], len(payload["results"]))

    def test_risk_filter_multi_and_case(self):
        self.reindex()
        self.assertEqual(self.search_ids("磁盘", risk="High,medium")[0], ["a", "c"])
        self.assertEqual(self.search_ids("磁盘", risk="low", system="etcd")[0], ["b"])

    def test_filtered_total_matches_returned_count(self):
        self.reindex()
        ids, payload = self.search_ids("磁盘", system="mysql", limit=1)
        self.assertEqual(len(ids), 1)
        self.assertEqual(payload["total"], 1)

    def test_no_filter_returns_all(self):
        self.reindex()
        ids, payload = self.search_ids("磁盘")
        self.assertEqual(ids, ["a", "b", "c"])
        self.assertEqual(payload["total"], 3)


class TestSearchSignature(P1Case):
    def test_signature_bonus_outranks_equal_body(self):
        body = "同一条正文，只有签名不同。"
        self.write("plain", "incident", "同标题甲", body)
        self.write("signed", "incident", "同标题甲", body, signature=["同一签名 OOMKilled"])
        self.reindex()
        status, payload = query.search(self.root, "同一")
        self.assertEqual(status, 200)
        ids = [row["id"] for row in payload["results"]]
        self.assertEqual(ids, ["signed", "plain"])

    def test_signature_only_term_is_searchable(self):
        self.write("sig-only", "incident", "节点频繁重启", "kubelet 反复重启。",
                   signature=["节点 NotReady 反复重启 OOMKilled"])
        self.reindex()
        status, payload = query.search(self.root, "OOMKilled")
        self.assertEqual(status, 200)
        self.assertEqual([row["id"] for row in payload["results"]], ["sig-only"])
        self.assertEqual(payload["total"], 1)


if __name__ == "__main__":
    unittest.main()
