"""P0 类型可见化：command 目录、V2 新字段写盘不丢、内置模板补齐不覆盖。

运行：python3 -m unittest tests.test_p0_types -v
"""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import store, store_templates  # noqa: E402


class P0Case(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="kbp0-")
        store.ensure_vault(self.root)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)


class TestCommandType(P0Case):
    def test_command_type_dir(self):
        self.assertEqual(store.TYPE_DIRS["command"], "60-commands")
        self.assertEqual(store.TYPE_DIRS["system"], "90-systems")
        self.assertEqual(store.TYPE_DIRS["scratch"], "00-inbox")

    def test_command_path_for(self):
        path = store.path_for(self.root, "cmd-1", "command", "2026-12-05")
        self.assertEqual(path, os.path.join(self.root, "60-commands", "cmd-1.md"))

    def test_known_order_covers_v2_fields(self):
        for field in ("risk", "readonly", "env", "expires", "severity",
                      "signature", "command", "component"):
            self.assertIn(field, store.KNOWN_ORDER)

    def test_command_entry_survives_listing(self):
        meta = {"id": "cmd-1", "type": "command", "title": "查看 etcd 健康",
                "date": "2026-12-05", "updated": "2026-12-05",
                "status": "verified", "systems": [], "tags": [], "related": []}
        store.write_entry(self.root, "cmd-1", meta, "## 命令本体\n\n~~~bash\netcdctl endpoint health\n~~~\n")
        items = store.list_entries(self.root)
        found = [it for it in items if it["id"] == "cmd-1"]
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["type"], "command")


class TestV2FieldRoundTrip(P0Case):
    FIELDS = {
        "risk": "high",
        "readonly": "true",
        "env": "prod",
        "expires": "2026-12-31",
        "severity": "P1",
        "signature": ["OOMKilled", "mysqld 被 OOM Killer 杀死"],
        "command": "systemctl restart nginx # 重启 Nginx",
        "component": "mysql-prod",
    }

    def test_write_then_read_keeps_paths(self):
        meta = {"id": "cmd-rt", "type": "command", "title": "重启 Nginx",
                "date": "2026-12-05", "updated": "2026-12-05",
                "systems": ["nginx"], "tags": ["重启"], "related": []}
        meta.update(self.FIELDS)
        path = store.write_entry(self.root, "cmd-rt", meta, "## 命令本体\n")
        back, body = store.read_entry(path)
        self.assertEqual(body, "## 命令本体\n")
        for key, expected in self.FIELDS.items():
            self.assertEqual(back.get(key), expected, "字段丢失或被改写: " + key)
        self.assertEqual(back.get("systems"), ["nginx"])

    def test_header_order_follows_known_order(self):
        meta = {"id": "cmd-order", "type": "command", "title": "顺序",
                "date": "2026-12-05", "updated": "2026-12-05",
                "risk": "low", "component": "etcd", "env": "any"}
        keys = [line.split(":", 1)[0] for line in store.serialize_header(meta).splitlines()]
        self.assertEqual(keys, ["id", "type", "title", "date", "updated",
                                "risk", "env", "component"])


class TestTemplates(P0Case):
    def test_builtin_templates_have_command_and_system(self):
        self.assertEqual(store_templates.BUILTIN_TEMPLATES["command"]["type"], "command")
        self.assertEqual(store_templates.BUILTIN_TEMPLATES["system"]["type"], "system")
        command_body = store_templates.BUILTIN_TEMPLATES["command"]["body"]
        for section in ("命令本体", "参数解释", "使用场景", "预期输出", "常见错误", "注意事项"):
            self.assertIn("## " + section, command_body)
        system_body = store_templates.BUILTIN_TEMPLATES["system"]["body"]
        for section in ("定位", "依赖", "常见故障模式", "监控指标", "关联 Runbook"):
            self.assertIn("## " + section, system_body)

    def test_ensure_templates_fills_missing_without_overwrite(self):
        directory = store_templates.templates_dir(self.root)
        os.makedirs(directory, exist_ok=True)
        legacy = os.path.join(directory, "incident.md")
        with open(legacy, "w", encoding="utf-8") as handle:
            handle.write("---\nid: incident\ntype: incident\ntitle: 我自己改过的模板\n---\n\n旧正文不再覆盖\n")
        store_templates.ensure_templates(self.root)
        with open(legacy, "r", encoding="utf-8") as handle:
            self.assertIn("我自己改过的模板", handle.read())
            self.assertNotIn("事故模板", handle.read())
        for name in ("command", "system"):
            path = os.path.join(directory, name + ".md")
            self.assertTrue(os.path.isfile(path), "缺少模板: " + name)
            meta, body = store.read_entry(path)
            self.assertEqual(meta.get("type"), name)
            self.assertTrue(body.strip())
        # 再跑一次仍不覆盖
        store_templates.ensure_templates(self.root)
        with open(legacy, "r", encoding="utf-8") as handle:
            self.assertIn("我自己改过的模板", handle.read())


if __name__ == "__main__":
    unittest.main()
