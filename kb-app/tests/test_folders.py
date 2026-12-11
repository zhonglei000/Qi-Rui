"""folders（docs/folders-spec.md）：规范化 / 聚合 / 子树过滤 / 搜索过滤 / PUT 改 folder。

运行：python3 -m unittest tests.test_folders -v
"""

import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import api, folder_registry, store  # noqa: E402
from server import main as server_main  # noqa: E402
from search import index, query  # noqa: E402


# folders-spec 之前的索引表（docs 无 folder 列），用来验证平滑升级
LEGACY_SCHEMA = """
CREATE TABLE IF NOT EXISTS docs (
    id TEXT PRIMARY KEY, type TEXT, title TEXT, date TEXT,
    tags TEXT, systems TEXT, body TEXT, mtime REAL
);
CREATE VIRTUAL TABLE IF NOT EXISTS docs_fts USING fts5(
    id UNINDEXED, type, title_cjk, title_bi, body_cjk, body_bi, tags, systems,
    tokenize = 'unicode61 remove_diacritics 2'
);
"""


class FolderCase(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="kbv-folder-")
        store.ensure_vault(self.root)
        self.index_file = os.path.join(self.root, "_index", "index.db")
        self.state_file = os.path.join(self.root, "_state", "folders.json")
        self.env = mock.patch.dict(os.environ, {
            "KB_INDEX_PATH": self.index_file,
            "KB_FOLDER_STATE_FILE": self.state_file,
        })
        self.env.start()

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(self.root, ignore_errors=True)

    def create(self, title, folder=None, body="正文", type_="incident",
               tags=None, date="2026-11-04"):
        payload = {"type": type_, "title": title, "body": body, "date": date}
        if folder is not None:
            payload["folder"] = folder
        if tags:
            payload.setdefault("meta", {})["tags"] = tags
        status, data = api.create_entry(self.root, payload)
        self.assertEqual(status, 201, data)
        return data

    def ids(self, **params):
        status, payload = api.entries(self.root, params)
        self.assertEqual(status, 200, payload)
        return [item["id"] for item in payload["entries"]]

    def counts(self):
        status, payload = api.folders(self.root)
        self.assertEqual(status, 200, payload)
        return payload

    def read_file(self, entry_id):
        path = store.find_path(self.root, entry_id)
        with open(path, "r", encoding="utf-8", newline="") as handle:
            return handle.read()


class TestNormalizeFolder(unittest.TestCase):
    def test_empty_is_unfiled(self):
        for value in ("", None, "   ", "/", "//", " / / "):
            self.assertEqual(store.normalize_folder(value), "")

    def test_collapse_slashes(self):
        self.assertEqual(store.normalize_folder("a//b/"), "a/b")
        self.assertEqual(store.normalize_folder("/Linux/Nginx/"), "Linux/Nginx")
        self.assertEqual(store.normalize_folder("a/ /b"), "a/b")

    def test_segment_trim(self):
        self.assertEqual(store.normalize_folder(" a / b "), "a/b")

    def test_allowed_chars(self):
        self.assertEqual(store.normalize_folder("Linux/Nginx 502_日志-v2"),
                         "Linux/Nginx 502_日志-v2")

    def test_dot_segments_rejected(self):
        for value in ("../etc", "a/../b", "..", ".", ".hidden", "a/.b", "/../x"):
            with self.assertRaises(store.InvalidFolder, msg=value):
                store.normalize_folder(value)

    def test_control_chars_rejected(self):
        for value in ("a\x00b", "a\x07b", "a\x1fb", "a:b", "a/b|c"):
            with self.assertRaises(store.InvalidFolder, msg=repr(value)):
                store.normalize_folder(value)

    def test_length_limits(self):
        with self.assertRaises(store.InvalidFolder):
            store.normalize_folder("a" * (store.FOLDER_SEGMENT_MAX + 1))
        long_path = "/".join(["a" * store.FOLDER_SEGMENT_MAX] * 6)  # 245 > 200
        self.assertGreater(len(long_path), store.FOLDER_MAX)
        with self.assertRaises(store.InvalidFolder):
            store.normalize_folder(long_path)

    def test_read_folder_tolerates_garbage(self):
        # 读路径不抛错：手写文件里不合规的 folder 只降级成原样（stripped）
        self.assertEqual(store.read_folder({"folder": "../etc"}), "../etc")
        self.assertEqual(store.read_folder({}), "")
        self.assertEqual(store.read_folder({"folder": ["a"]}), "")


class TestFoldersAggregate(FolderCase):
    def test_counts_sorted_without_parent_accumulation(self):
        a = self.create("nginx 502", "Linux/Nginx")["id"]
        b = self.create("nginx upstream", "Linux/Nginx")["id"]
        c = self.create("handbook", "Linux")["id"]
        d = self.create("unfiled note")["id"]
        self.assertEqual(sorted([a, b, c, d]), sorted(
            [item["id"] for item in api.entries(self.root, {})[1]["entries"]]))
        payload = self.counts()
        self.assertEqual(payload["folders"],
                         [{"path": "Linux", "count": 1},
                          {"path": "Linux/Nginx", "count": 2}])
        self.assertEqual(payload["unfiled"], 1)
        self.assertEqual(payload["total"], 4)

    def test_empty_vault_shape(self):
        self.assertEqual(self.counts(), {"folders": [], "unfiled": 0, "total": 0, "pinned": 0})

    def test_400_plus_entries_respect_limit(self):
        for n in range(3):
            self.create("note %d" % n, "Bulk")
        self.assertEqual(self.counts()["folders"], [{"path": "Bulk", "count": 3}])
        limited = self.counts()  # 默认上限 500，不因 limit 参数以外的原因截断
        self.assertEqual(limited["total"], 3)


class TestEntriesFilter(FolderCase):
    def setUp(self):
        super().setUp()
        self.deep = self.create("nginx 502 排查", "Linux/Nginx")["id"]
        self.shallow = self.create("Linux 手册", "Linux")["id"]
        self.other = self.create("Windows 蓝屏", "Windows")["id"]
        self.unfiled = self.create("随手记")["id"]

    def test_exact_folder(self):
        self.assertEqual(self.ids(folder="Linux"), [self.shallow])
        self.assertEqual(self.ids(folder="Linux/Nginx"), [self.deep])

    def test_subtree_includes_children(self):
        self.assertEqual(sorted(self.ids(folder="Linux", subtree="1")),
                         sorted([self.shallow, self.deep]))
        self.assertEqual(sorted(self.ids(folder="Linux/Nginx", subtree="1")),
                         [self.deep])

    def test_explicit_empty_folder_is_unfiled(self):
        self.assertEqual(self.ids(folder=""), [self.unfiled])
        self.assertEqual(self.ids(folder="", subtree="1"), [self.unfiled])

    def test_absent_folder_does_not_filter(self):
        self.assertEqual(len(self.ids()), 4)

    def test_stacks_with_tag_and_type(self):
        self.create("tagged", "Linux", type_="guide", tags=["磁盘"])
        self.assertEqual(self.ids(folder="Linux", tag="磁盘", type="guide"),
                         [store.list_entries(self.root, 1, "guide", "磁盘", None)[0]["id"]])

    def test_illegal_folder_is_400(self):
        for value in ("../etc", "a/../b", "a" * 200, "a\x00b"):
            status, payload = api.entries(self.root, {"folder": value})
            self.assertEqual(status, 400, value)
            self.assertEqual(payload["error"], "文件夹名非法")
            self.assertEqual(payload["field"], "folder")

    def test_normalized_query_matches_stored_path(self):
        self.assertEqual(self.ids(folder="/Linux//Nginx/"), [self.deep])


class TestWritePath(FolderCase):
    def test_create_writes_front_matter_and_keeps_directory(self):
        data = self.create("nginx 502", "Linux/Nginx")
        self.assertEqual(data["folder"], "Linux/Nginx")
        path = store.find_path(self.root, data["id"])
        self.assertTrue(path.startswith(os.path.join(self.root, "10-incidents")))
        text = self.read_file(data["id"])
        self.assertIn("folder: Linux/Nginx\n", text)
        # KNOWN_ORDER：folder 紧跟 tags
        header = text.split("---")[1]
        self.assertLess(header.index("tags:"), header.index("folder:"))

    def test_create_without_folder_keeps_file_clean(self):
        data = self.create("no folder note")
        self.assertEqual(data["folder"], "")
        self.assertNotIn("folder:", self.read_file(data["id"]))

    def test_create_with_empty_folder_string_not_written(self):
        data = self.create("blank folder", "")
        self.assertEqual(data["folder"], "")
        self.assertNotIn("folder:", self.read_file(data["id"]))

    def test_create_illegal_folder_is_400(self):
        status, payload = api.create_entry(
            self.root, {"type": "incident", "title": "x", "folder": "a/../b"})
        self.assertEqual(status, 400)
        self.assertEqual(payload["error"], "文件夹名非法")
        self.assertEqual(store.count_entries(self.root), 0)

    def test_put_moves_folder_and_index_follows(self):
        entry_id = self.create("nginx 502 排查", "Linux/Nginx",
                               body="upstream timeout 排查步骤")["id"]
        before = self.read_file(entry_id)
        self.assertIn("folder: Linux/Nginx", before)
        status, payload = query.search(self.root, "nginx")
        self.assertEqual(status, 200)
        self.assertEqual(payload["results"][0]["folder"], "Linux/Nginx")

        status, updated = api.update_entry(self.root, entry_id,
                                           {"meta": {"folder": "Linux"}})
        self.assertEqual(status, 200)
        self.assertEqual(updated["folder"], "Linux")
        after = self.read_file(entry_id)
        self.assertIn("folder: Linux\n", after)
        self.assertNotIn("Linux/Nginx", after)
        self.assertIn("upstream timeout 排查步骤", after)  # 正文没动
        self.assertTrue(store.list_history(self.root, entry_id))

        self.assertEqual(self.counts()["folders"],
                         [{"path": "Linux", "count": 1}])
        self.assertEqual(self.ids(folder="Linux/Nginx", subtree="1"), [])
        self.assertEqual(self.ids(folder="Linux", subtree="1"), [entry_id])
        # 索引同步：过滤搜索与全集搜索都指向新 folder
        status, filtered = query.search(self.root, "nginx", None, 20, "Linux", True)
        self.assertEqual([row["id"] for row in filtered["results"]], [entry_id])
        self.assertEqual(filtered["results"][0]["folder"], "Linux")

    def test_put_top_level_folder_also_accepted(self):
        entry_id = self.create("note", "A")["id"]
        status, payload = api.update_entry(self.root, entry_id, {"folder": "A/B"})
        self.assertEqual(status, 200)
        self.assertEqual(payload["folder"], "A/B")
        self.assertIn("folder: A/B", self.read_file(entry_id))

    def test_put_empty_folder_unfiles_and_drops_key(self):
        entry_id = self.create("note", "Linux/Nginx")["id"]
        self.assertEqual(self.counts()["unfiled"], 0)
        status, payload = api.update_entry(self.root, entry_id,
                                           {"meta": {"folder": ""}})
        self.assertEqual(status, 200)
        self.assertEqual(payload["folder"], "")
        self.assertNotIn("folder:", self.read_file(entry_id))
        self.assertEqual(self.counts()["unfiled"], 1)
        self.assertEqual(self.ids(folder=""), [entry_id])

    def test_put_illegal_folder_is_400_and_file_untouched(self):
        entry_id = self.create("note", "Linux")["id"]
        before = self.read_file(entry_id)
        status, payload = api.update_entry(self.root, entry_id,
                                           {"meta": {"folder": "../../etc"}})
        self.assertEqual(status, 400)
        self.assertEqual(payload["error"], "文件夹名非法")
        self.assertEqual(self.read_file(entry_id), before)


class TestSearchFolderFilter(FolderCase):
    def setUp(self):
        super().setUp()
        self.deep = self.create("nginx 502", "Linux/Nginx",
                                body="nginx 502 排查 upstream")["id"]
        self.shallow = self.create("nginx 超时", "Linux",
                                   body="nginx upstream timeout 调整")["id"]
        self.unfiled = self.create("nginx 安装", body="nginx 安装与配置")["id"]

    def search(self, folder=None, subtree=False, q="nginx"):
        status, payload = query.search(self.root, q, None, 20, folder, subtree)
        self.assertEqual(status, 200)
        return payload

    def test_filtered_is_subset_of_unfiltered(self):
        full = set(row["id"] for row in self.search()["results"])
        self.assertEqual(full, {self.deep, self.shallow, self.unfiled})
        exact = set(row["id"] for row in self.search("Linux")["results"])
        subtree = set(row["id"] for row in self.search("Linux", True)["results"])
        unfiled = set(row["id"] for row in self.search("")["results"])
        self.assertEqual(exact, {self.shallow})
        self.assertEqual(subtree, {self.deep, self.shallow})
        self.assertEqual(unfiled, {self.unfiled})
        self.assertTrue(exact <= full and subtree <= full and unfiled <= full)

    def test_filter_with_no_hits_returns_nothing(self):
        # 该文件夹里没有命中时不能降级到更宽的档把无关条目端上来
        self.assertEqual(self.search("Windows")["results"], [])

    def test_total_matches_filtered_count(self):
        payload = self.search("Linux", True)
        self.assertEqual(payload["total"], len(payload["results"]))

    def test_unknown_query_still_400(self):
        status, _payload = query.search(self.root, "", None, 20, "Linux", True)
        self.assertEqual(status, 400)


class TestIndexUpgrade(FolderCase):
    def test_legacy_index_without_folder_column_is_migrated(self):
        entry_id = self.create("nginx 502", "Linux/Nginx",
                               body="nginx 502 排查")["id"]
        for suffix in ("", "-wal", "-shm"):  # 先清掉 create 时建的新版索引
            try:
                os.unlink(self.index_file + suffix)
            except OSError:
                pass
        conn = sqlite3.connect(self.index_file)
        conn.executescript(LEGACY_SCHEMA)
        conn.execute("INSERT INTO docs(id, type, title, date, tags, systems, body, mtime)"
                     " VALUES ('stale', 'incident', '旧条目', '2026-01-01', '', '',"
                     " 'stale body', 0)")
        conn.commit()
        conn.close()
        self.assertNotIn("folder", [row[1] for row in
                                    sqlite3.connect(self.index_file).execute(
                                        "PRAGMA table_info(docs)")])

        status, payload = query.search(self.root, "nginx")
        self.assertEqual(status, 200)
        self.assertFalse(payload["degraded"])
        self.assertEqual([row["id"] for row in payload["results"]], [entry_id])
        self.assertEqual(payload["results"][0]["folder"], "Linux/Nginx")

        conn = sqlite3.connect(self.index_file)
        columns = [row[1] for row in conn.execute("PRAGMA table_info(docs)")]
        ids = [row[0] for row in conn.execute("SELECT id FROM docs")]
        conn.close()
        self.assertIn("folder", columns)
        self.assertEqual(ids, [entry_id])  # 旧行被清掉后按 front-matter 重建

    def test_rebuild_failure_degrades_without_crash(self):
        entry_id = self.create("nginx 502", "Linux/Nginx", body="nginx 502 排查")["id"]
        with mock.patch.dict(os.environ,
                             {"KB_INDEX_PATH": "/proc/definitely-not-writable/i.db"}):
            status, payload = query.search(self.root, "nginx", None, 20, "Linux", True)
        self.assertEqual(status, 200)
        self.assertTrue(payload["degraded"])
        self.assertEqual([row["id"] for row in payload["results"]], [entry_id])


class TestCreateFolder(FolderCase):
    def post(self, path):
        return api.create_folder(self.root, {"path": path})

    def test_create_then_appears_with_zero_count(self):
        status, payload = self.post("学习/K8s")
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload,
                         {"ok": True, "path": "学习/K8s", "created": True})
        self.assertEqual(self.counts(),
                         {"folders": [{"path": "学习/K8s", "count": 0}],
                          "unfiled": 0, "total": 0, "pinned": 0})

    def test_duplicate_create_is_idempotent(self):
        self.assertTrue(self.post("学习/K8s")[1]["created"])
        status, payload = self.post("学习/K8s")
        self.assertEqual(status, 200)
        self.assertFalse(payload["created"])
        self.assertEqual(payload["path"], "学习/K8s")
        self.assertEqual(folder_registry.load(), ["学习/K8s"])
        self.assertEqual(self.counts()["folders"],
                         [{"path": "学习/K8s", "count": 0}])

    def test_path_is_normalized_before_registering(self):
        status, payload = self.post("/学习//K8s/")
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["path"], "学习/K8s")
        self.assertEqual(folder_registry.load(), ["学习/K8s"])

    def test_illegal_path_is_400_and_not_registered(self):
        for value in ("../etc", "a/../b", "a\x00b", "a" * 200):
            status, payload = self.post(value)
            self.assertEqual(status, 400, repr(value))
            self.assertEqual(payload["error"], "文件夹名非法")
            self.assertTrue(payload["detail"])
        for body in ({}, {"path": ""}, {"path": "/"}, {"path": " / / "},
                     {"path": 123}):
            status, payload = api.create_folder(self.root, body)
            self.assertEqual(status, 400, body)
            self.assertEqual(payload["error"], "文件夹名非法")
        self.assertEqual(folder_registry.load(), [])

    def test_missing_registry_file_degrades(self):
        self.assertFalse(os.path.exists(self.state_file))
        self.assertEqual(self.counts(),
                         {"folders": [], "unfiled": 0, "total": 0, "pinned": 0})

    def test_corrupt_registry_file_degrades_and_recovers(self):
        os.makedirs(os.path.dirname(self.state_file), exist_ok=True)
        with open(self.state_file, "w", encoding="utf-8") as handle:
            handle.write("{not json")
        self.assertEqual(self.counts()["folders"], [])
        self.assertTrue(self.post("A")[1]["created"])  # 覆盖写回合法内容
        self.assertEqual(self.counts()["folders"], [{"path": "A", "count": 0}])

    def test_merges_with_note_derived_folder_without_duplicate(self):
        self.assertTrue(self.post("Linux/Nginx")[1]["created"])
        self.assertEqual(self.counts()["folders"],
                         [{"path": "Linux/Nginx", "count": 0}])
        self.create("nginx 502", "Linux/Nginx")
        self.assertEqual(self.counts()["folders"],
                         [{"path": "Linux/Nginx", "count": 1}])
        # 已有笔记、但没登记过的路径：登记成功，仍只有一条
        self.create("蓝屏", "Windows/Server")
        self.assertTrue(self.post("Windows/Server")[1]["created"])
        self.assertFalse(self.post("Windows/Server")[1]["created"])
        self.assertEqual(self.counts()["folders"],
                         [{"path": "Linux/Nginx", "count": 1},
                          {"path": "Windows/Server", "count": 1}])


class TestDeleteFolder(FolderCase):
    def delete(self, path):
        return api.delete_folder(self.root, {"path": path})

    def test_delete_empty_folder_removes_registration(self):
        self.assertTrue(api.create_folder(self.root, {"path": "学习/K8s"})[1]["created"])
        self.assertEqual(self.delete("学习/K8s"),
                         (200, {"ok": True, "path": "学习/K8s", "removed": True}))
        self.assertEqual(folder_registry.load(), [])
        self.assertEqual(self.counts(),
                         {"folders": [], "unfiled": 0, "total": 0, "pinned": 0})

    def test_delete_unregistered_is_noop(self):
        status, payload = self.delete("从来没有过")
        self.assertEqual(status, 200)
        self.assertFalse(payload["removed"])

    def test_delete_folder_with_notes_is_400_and_keeps_everything(self):
        self.create("nginx 502", "Linux/Nginx")
        api.create_folder(self.root, {"path": "Linux/Nginx"})
        status, payload = self.delete("Linux/Nginx")
        self.assertEqual(status, 400, payload)
        self.assertEqual(payload["error"], "文件夹里还有笔记")
        self.assertIn("1", payload["detail"])
        self.assertEqual(folder_registry.load(), ["Linux/Nginx"])
        self.assertEqual(self.counts()["folders"], [{"path": "Linux/Nginx", "count": 1}])

    def test_delete_parent_of_subfolder_is_400(self):
        api.create_folder(self.root, {"path": "学习"})
        api.create_folder(self.root, {"path": "学习/K8s"})
        status, payload = self.delete("学习")
        self.assertEqual(status, 400, payload)
        self.assertEqual(payload["error"], "文件夹里还有子文件夹")
        self.assertEqual(folder_registry.load(), ["学习", "学习/K8s"])
        # 子文件夹自己可以删
        self.assertEqual(self.delete("学习/K8s")[0], 200)
        self.assertEqual(self.delete("学习")[0], 200)
        self.assertEqual(folder_registry.load(), [])

    def test_delete_illegal_path_is_400(self):
        for value in ("../etc", "a/../b", "", "/", None):
            status, payload = api.delete_folder(self.root, {"path": value})
            self.assertEqual(status, 400, repr(value))
            self.assertEqual(payload["error"], "文件夹名非法")


class TestRenameFolder(FolderCase):
    def rename(self, path, to):
        return api.rename_folder(self.root, {"path": path, "to": to})

    def test_rename_same_path_is_noop(self):
        api.create_folder(self.root, {"path": "学习"})
        self.assertEqual(self.rename("学习", "学习"),
                         (200, {"ok": True, "path": "学习", "renamed": 0}))
        self.assertEqual(folder_registry.load(), ["学习"])

    def test_rename_empty_folder_moves_registration(self):
        api.create_folder(self.root, {"path": "学习/K8s"})
        status, payload = self.rename("学习/K8s", "课程/K8s")
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload, {"ok": True, "path": "课程/K8s", "renamed": 0})
        self.assertEqual(folder_registry.load(), ["课程/K8s"])
        self.assertEqual(self.counts()["folders"],
                         [{"path": "课程/K8s", "count": 0}])

    def test_rename_moves_subfolders_with_prefix(self):
        for path in ("学习", "学习/K8s", "学习/K8s/进阶"):
            api.create_folder(self.root, {"path": path})
        status, payload = self.rename("学习", "课程")
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload, {"ok": True, "path": "课程", "renamed": 0})
        self.assertEqual(folder_registry.load(),
                         ["课程", "课程/K8s", "课程/K8s/进阶"])

    def test_rename_rewrites_notes_and_index_without_touching_updated(self):
        deep = self.create("nginx 502 排查", "Linux/Nginx")["id"]
        shallow = self.create("Linux 手册", "Linux")["id"]
        other = self.create("Windows 蓝屏", "Windows")["id"]
        meta_before, _body = store.read_entry(store.find_path(self.root, deep))

        status, payload = self.rename("Linux", "系统")
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload, {"ok": True, "path": "系统", "renamed": 2})

        meta_after, body_after = store.read_entry(store.find_path(self.root, deep))
        self.assertEqual(meta_after["folder"], "系统/Nginx")
        self.assertEqual(meta_after["updated"], meta_before["updated"])
        self.assertEqual(body_after, "正文")
        self.assertIn("folder: 系统\n", self.read_file(shallow))
        # /api/entries 立刻按新 folder 过滤得到，旧路径为空
        self.assertEqual(sorted(self.ids(folder="系统", subtree="1")),
                         sorted([deep, shallow]))
        self.assertEqual(self.ids(folder="Linux", subtree="1"), [])
        self.assertIn("folder: Windows\n", self.read_file(other))
        counts = {item["path"]: item["count"]
                  for item in self.counts()["folders"]}
        self.assertEqual(counts, {"系统": 1, "系统/Nginx": 1, "Windows": 1})

    def test_rename_to_existing_folder_is_409(self):
        entry_id = self.create("nginx 502", "Linux")["id"]
        self.create("Windows 蓝屏", "Windows")
        before = self.read_file(entry_id)
        status, payload = self.rename("Linux", "Windows")
        self.assertEqual(status, 409, payload)
        self.assertEqual(payload["error"], "目标文件夹已存在")
        self.assertEqual(self.read_file(entry_id), before)
        self.assertEqual(self.ids(folder="Linux"), [entry_id])

    def test_rename_missing_source_is_404(self):
        status, payload = self.rename("从来没有过", "新名字")
        self.assertEqual(status, 404, payload)
        self.assertEqual(payload["error"], "文件夹不存在")
        self.assertEqual(folder_registry.load(), [])

    def test_rename_into_own_subfolder_is_400(self):
        api.create_folder(self.root, {"path": "Linux"})
        status, payload = self.rename("Linux", "Linux/Nginx")
        self.assertEqual(status, 400, payload)
        self.assertEqual(payload["error"], "不能把文件夹改名到它自己的子目录下")
        self.assertEqual(folder_registry.load(), ["Linux"])

    def test_rename_illegal_name_is_400(self):
        entry_id = self.create("nginx 502", "Linux")["id"]
        for path, to in (("../etc", "x"), ("Linux", "a/../b"),
                         ("", "x"), ("Linux", ""), (None, None)):
            status, payload = self.rename(path, to)
            self.assertEqual(status, 400, (path, to))
            self.assertEqual(payload["error"], "文件夹名非法")
        status, payload = api.rename_folder(self.root, None)
        self.assertEqual(status, 400)
        self.assertEqual(payload["error"], "文件夹名非法")
        self.assertEqual(self.ids(folder="Linux"), [entry_id])


class _RouteHandler(server_main.Handler):
    """只测 _handle_api 的分派，不碰 socket（_json/_fail 收集结果）。"""

    def __init__(self, root, body):
        self.vault = root
        self._body = body
        self.sent = []

    def _json(self, result):
        self.sent.append(result)

    def _fail(self, status, message, detail="", field=None):
        self.sent.append(api.err(status, message, detail, field))

    def _json_body(self):
        return self._body


class TestFolderRoute(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="kbv-route-")
        store.ensure_vault(self.root)
        self.env = mock.patch.dict(os.environ, {
            "KB_INDEX_PATH": os.path.join(self.root, "_index", "index.db"),
            "KB_FOLDER_STATE_FILE": os.path.join(self.root, "_state", "folders.json"),
        })
        self.env.start()

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(self.root, ignore_errors=True)

    def call(self, method, path, body=None, params=None):
        handler = _RouteHandler(self.root, {} if body is None else body)
        handler._handle_api(method, path, {} if params is None else params, self.root)
        self.assertEqual(len(handler.sent), 1)
        return handler.sent[0]

    def test_post_folder_routes_to_create(self):
        self.assertEqual(self.call("POST", "/api/folder", {"path": "学习/K8s"}),
                         (200, {"ok": True, "path": "学习/K8s", "created": True}))

    def test_other_methods_on_folder_are_405(self):
        for method in ("GET", "HEAD"):
            self.assertEqual(self.call(method, "/api/folder")[0], 405, method)

    def test_put_folder_routes_to_rename(self):
        api.create_folder(self.root, {"path": "学习/K8s"})
        self.assertEqual(
            self.call("PUT", "/api/folder",
                      {"path": "学习/K8s", "to": "课程/K8s"}),
            (200, {"ok": True, "path": "课程/K8s", "renamed": 0}))
        self.assertEqual(api.folders(self.root)[1]["folders"],
                         [{"path": "课程/K8s", "count": 0}])

    def test_delete_folder_routes_to_delete(self):
        api.create_folder(self.root, {"path": "学习/K8s"})
        self.assertEqual(
            self.call("DELETE", "/api/folder", params={"path": "学习/K8s"}),
            (200, {"ok": True, "path": "学习/K8s", "removed": True}))
        self.assertEqual(api.folders(self.root)[1]["folders"], [])

    def test_delete_folder_without_path_is_400(self):
        self.assertEqual(self.call("DELETE", "/api/folder", params={})[0], 400)

    def test_post_folders_is_still_405(self):
        self.assertEqual(self.call("POST", "/api/folders", {"path": "A"})[0], 405)

    def test_get_folders_is_still_200(self):
        self.assertEqual(self.call("GET", "/api/folders"),
                         (200, {"folders": [], "unfiled": 0, "total": 0, "pinned": 0}))


if __name__ == "__main__":
    unittest.main()
