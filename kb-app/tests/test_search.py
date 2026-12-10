"""S11：全文检索（FTS5）单测。索引写在临时目录，不碰 /var/lib/kb。"""

import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import api, store  # noqa: E402
from search import index, query  # noqa: E402


class SearchCase(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="kbv-search-")
        self.index_dir = tempfile.mkdtemp(prefix="kbidx-")
        self.index_file = os.path.join(self.index_dir, "index.db")
        store.ensure_vault(self.root)
        self.env = mock.patch.dict(os.environ, {"KB_INDEX_PATH": self.index_file})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(self.root, ignore_errors=True)
        shutil.rmtree(self.index_dir, ignore_errors=True)

    def add(self, entry_id, title, body, type_="incident", tags=None, date="2026-11-04"):
        store.write_entry(self.root, entry_id, {
            "id": entry_id, "type": type_, "title": title, "date": date,
            "updated": date, "tags": tags or [], "systems": [], "related": [],
        }, body)
        return entry_id

    def search(self, q, type_=None, limit=20):
        return query.search(self.root, q, type_, limit)

    def reindex(self):
        return index.rebuild(self.root, self.index_file)


class TestSearchBasics(SearchCase):
    def test_chinese_term_hit(self):
        self.add("a", "磁盘告警", "根分区 inode 耗尽，磁盘 100%。")
        self.reindex()
        status, body = self.search("磁盘")
        self.assertEqual(status, 200)
        self.assertEqual(body["total"], 1)
        self.assertEqual(body["results"][0]["id"], "a")

    def test_english_term_hit(self):
        self.add("a", "disk alert", "root partition inode exhausted")
        self.reindex()
        status, body = self.search("inode")
        self.assertEqual(status, 200)
        self.assertEqual(body["total"], 1)
        self.assertIn("<mark>", body["results"][0]["snippet"])

    def test_bigram_phrase_preferred_over_chars(self):
        self.add("adjacent", "证书过期", "ingress 证书过期，浏览器告警。")
        self.add("scattered", "证书与过期不是同一处", "先申请证书，后来证书又过期了。")
        self.reindex()
        status, body = self.search("证书过期")
        ids = [row["id"] for row in body["results"]]
        self.assertIn("adjacent", ids)

    def test_title_weighting(self):
        self.add("in-title", "证书过期处理", "正文与关键词无关的一段话。")
        self.add("in-body", "别的条目", "这里提到 证书过期 但标题没有。")
        self.reindex()
        status, body = self.search("证书过期")
        self.assertEqual([row["id"] for row in body["results"]][0], "in-title")

    def test_no_result(self):
        self.add("a", "磁盘告警", "根分区 inode 耗尽")
        self.reindex()
        status, body = self.search("完全不存在的词")
        self.assertEqual(status, 200)
        self.assertEqual(body["total"], 0)
        self.assertEqual(body["results"], [])

    def test_empty_query_is_400(self):
        for blank in ("", "   "):
            status, body = self.search(blank)
            self.assertEqual(status, 400)
            self.assertEqual(body["error"], "缺少查询词")

    def test_limit_applied(self):
        for i in range(5):
            self.add("doc-%d" % i, "磁盘 告警 %d" % i, "磁盘 满 %d" % i, date="2026-11-0%d" % (i + 1))
        self.reindex()
        status, body = self.search("磁盘", limit=2)
        self.assertEqual(len(body["results"]), 2)
        self.assertEqual(body["total"], 5)

    def test_type_filter(self):
        self.add("g", "磁盘指南", "磁盘 用法", type_="guide")
        self.add("i", "磁盘事故", "磁盘 故障", type_="incident")
        self.reindex()
        status, body = self.search("磁盘", type_="guide")
        self.assertEqual([row["id"] for row in body["results"]], ["g"])
        self.assertEqual([row["type"] for row in body["results"]], ["guide"])

    def test_snippet_escapes_html(self):
        self.add("x", "危险条目", "请看 <script>alert(1)</script> 以及 磁盘 相关的 <b>粗体</b>")
        self.reindex()
        status, body = self.search("磁盘")
        snippet = body["results"][0]["snippet"]
        self.assertNotIn("<script>", snippet)
        self.assertIn("&lt;script&gt;", snippet)
        self.assertIn("<mark>磁盘</mark>", snippet)
        self.assertLessEqual(len(snippet), query.SNIPPET_LIMIT + 20)


class TestIndexLifecycle(SearchCase):
    def test_delete_removes_from_index(self):
        status, payload = api.create_entry(self.root, {
            "type": "incident", "title": "磁盘告警", "body": "根分区 inode 耗尽"})
        entry_id = payload["id"]
        self.assertEqual(self.search("inode")[1]["total"], 1)
        self.assertEqual(api.delete_entry(self.root, entry_id)[0], 200)
        status, body = self.search("inode")
        self.assertEqual(body["total"], 0)

    def test_incremental_update_after_save(self):
        status, payload = api.create_entry(self.root, {
            "type": "incident", "title": "旧标题", "body": "旧正文"})
        entry_id = payload["id"]
        self.assertEqual(self.search("全新关键词")[1]["total"], 0)
        api.update_entry(self.root, entry_id,
                         {"meta": {"title": "全新关键词标题"}, "body": "正文也含 全新关键词"})
        status, body = self.search("全新关键词")
        self.assertEqual(body["total"], 1)
        self.assertEqual(body["results"][0]["id"], entry_id)

    def test_missing_index_is_rebuilt_automatically(self):
        self.add("a", "磁盘告警", "根分区 inode 耗尽")
        self.reindex()
        first = self.search("inode")[1]
        os.unlink(self.index_file)
        second = self.search("inode")[1]
        self.assertEqual([row["id"] for row in first["results"]],
                         [row["id"] for row in second["results"]])
        self.assertTrue(os.path.exists(self.index_file))

    def test_derived_digest_not_indexed(self):
        self.add("a", "磁盘告警", "根分区 inode 耗尽")
        digest_dir = os.path.join(self.root, "_derived", "digest")
        os.makedirs(digest_dir, exist_ok=True)
        with open(os.path.join(digest_dir, "a.md"), "w", encoding="utf-8") as handle:
            handle.write("---\nid: a\nsource_hash: deadbeef\n---\n"
                         "## TL;DR\n- 独有词汇蓝鲸鲸鱼\n")
        docs, _ms, _path = self.reindex()
        self.assertEqual(docs, 1)  # 只索引真条目，digest 不算
        self.assertEqual(self.search("蓝鲸鲸鱼")[1]["total"], 0)

    def test_reindex_clears_stale_rows(self):
        import sqlite3

        self.add("a", "磁盘告警", "根分区 inode 耗尽")
        self.reindex()
        conn = sqlite3.connect(self.index_file)
        conn.execute("INSERT INTO docs(id, type, title, date, tags, systems, body, mtime)"
                     " VALUES ('_derived/digest/a.md','','残留','','','','蓝鲸鲸鱼',0)")
        conn.execute("INSERT INTO docs_fts(id, type, title_cjk, title_bi, body_cjk, body_bi,"
                     " tags, systems) VALUES ('_derived/digest/a.md','','残留','残留',"
                     " '蓝 鲸 鲸 鱼','蓝鲸 鲸鲸 鲸鱼','','')")
        conn.commit()
        conn.close()
        self.reindex()  # 全量重建以当前文件列表为准，残留行必须被清掉
        conn = sqlite3.connect(self.index_file)
        left = conn.execute("SELECT count(*) FROM docs WHERE id LIKE '_derived%'").fetchone()[0]
        conn.close()
        self.assertEqual(left, 0)
        self.assertEqual(self.search("蓝鲸鲸鱼")[1]["total"], 0)

    def test_corrupt_index_is_rebuilt(self):
        self.add("a", "磁盘告警", "根分区 inode 耗尽")
        with open(self.index_file, "wb") as handle:
            handle.write(b"not a sqlite database at all" * 10)
        status, body = self.search("inode")
        self.assertEqual(status, 200)
        self.assertEqual(body["total"], 1)

    def test_degraded_when_index_unusable(self):
        self.add("a", "磁盘告警", "根分区 inode 耗尽")
        with mock.patch.dict(os.environ, {"KB_INDEX_PATH": "/proc/definitely/not/here.db"}):
            status, body = self.search("inode")
        self.assertEqual(status, 200)
        self.assertTrue(body["degraded"])
        self.assertEqual([row["id"] for row in body["results"]], ["a"])

    def test_rebuild_reports_docs_and_ms(self):
        for i in range(3):
            self.add("doc-%d" % i, "标题 %d" % i, "正文 %d" % i)
        docs, ms, path = self.reindex()
        self.assertEqual(docs, 3)
        self.assertGreaterEqual(ms, 0.0)
        self.assertEqual(os.path.abspath(path), os.path.abspath(self.index_file))
        self.assertEqual(api.reindex_entries(self.root)[0], 200)


class TestTokenize(unittest.TestCase):
    def test_cjk_chars_and_bigrams(self):
        chars, grams = index.tokenize("磁盘告警 ABC")
        self.assertEqual(chars.split(), ["磁", "盘", "告", "警", "abc"])
        self.assertEqual(grams.split(), ["磁盘", "盘告", "告警", "abc"])

    def test_query_terms(self):
        grams, chars = query.parse_terms("证书 过期")
        self.assertIn("证书", grams)
        self.assertIn("过期", grams)
        self.assertEqual(chars, ["证", "书", "过", "期"])

    def test_snippet_marks_and_escapes(self):
        text = query.snippet("<script>x</script> 磁盘 满载", ["磁盘"])
        self.assertIn("&lt;script&gt;", text)
        self.assertIn("<mark>磁盘</mark>", text)


if __name__ == "__main__":
    unittest.main()

class TestBroadFallback(SearchCase):
    """整句提问：bigram AND 必然 0 命中，需退到逐字 OR + 命中率过滤。"""

    def test_natural_question_falls_back_to_broad(self):
        self.add("ob", "OceanBase", "创建租户要先建资源池，再 CREATE TENANT。",
                 type_="guide")
        self.add("ng", "Nginx 502", "上游超时导致 502，先看 error_log。")
        self.reindex()
        status, body = self.search("OceanBase中如果想要创建租户该怎么操作")
        self.assertEqual(status, 200)
        ids = [item["id"] for item in body["results"]]
        self.assertIn("ob", ids)
        self.assertNotIn("ng", ids)

    def test_broad_terms_drop_stopwords(self):
        self.assertEqual(query.broad_terms("如何创建租户"), ["创", "建", "租", "户"])

    def test_short_query_keeps_precise_and_path(self):
        self.add("a", "磁盘告警", "根分区 inode 耗尽。")
        self.add("b", "内存告警", "swap 使用过高。")
        self.reindex()
        status, body = self.search("磁盘")
        self.assertEqual(status, 200)
        self.assertEqual([item["id"] for item in body["results"]], ["a"])

class TestIdfFallback(SearchCase):
    """整句提问：bigram AND 0 命中时按 idf 质量兜底，且不能把通用词捎带上的条目一起放进来。"""

    def test_long_sentence_returns_only_relevant(self):
        self.add("ob", "OceanBase", "创建租户要先建资源池，再 CREATE TENANT。", type_="guide")
        self.add("ng", "Nginx 502", "上游超时导致 502，先看 error_log。", type_="guide")
        self.add("mem", "内存告警", "swap 使用率过高，先看 free -h。", type_="incident")
        self.reindex()
        status, body = self.search("OceanBase中如果想要创建租户该怎么操作")
        self.assertEqual(status, 200)
        self.assertEqual([item["id"] for item in body["results"]], ["ob"])

    def test_long_sentence_keeps_ranking_of_short_hits(self):
        self.add("a", "Nginx 502、503、504 错误的定位与处理", "502 多为上游超时。")
        self.add("b", "Nginx 访问日志分析", "先改日志格式，再看 $upstream_status。")
        self.reindex()
        status, body = self.search("nginx 502 怎么定位")
        self.assertEqual(status, 200)
        ids = [item["id"] for item in body["results"]]
        self.assertIn("a", ids)


class TestIdfAnchors(SearchCase):
    """df=0 的垃圾 bigram 不得占锚词；相对过滤以第一名为基准而不是全句总权重。"""

    def test_df_zero_grams_do_not_take_anchor(self):
        # 生产场景复刻：「中租」「令是」在库里 df=0（跨词切出来的垃圾 bigram），
        # 若让它们按 idf 公式拿到最高权重，锚词被占满 → 该档返回空 → 退到宽匹配捞错条目。
        self.add("ob", "OceanBase 租户", "OceanBase 里创建租户：CREATE TENANT t1; 租户是最小隔离单位。",
                 type_="guide")
        self.add("ng", "Nginx 502 定位", "上游超时导致 502，先看 error_log，查询 什么 指令 的指 是什。",
                 type_="guide")
        self.add("mem", "内存告警", "swap 使用率过高，查询 什么 指令 的指 是什，先看 free -h。",
                 type_="incident")
        self.reindex()
        status, body = self.search("查询OceanBase中租户的指令是什么")
        self.assertEqual(status, 200)
        ids = [item["id"] for item in body["results"]]
        self.assertTrue(ids, "df=0 的 bigram 不该把整条兜底链打成空结果")
        self.assertEqual(ids[0], "ob")

    def test_relative_mass_uses_best_candidate(self):
        # 5 篇：zebra df=2 / quokka df=3 / alpha df=5 / beta df=3
        # b 命中最多（best）；a 只到 0.71×best 仍保留；d 只到 0.44×best 被丢掉。
        # 阈值以第一名为基准，a 不会因为全句总权重被稀释而出局。
        self.add("a", "zebra 单条", "zebra alpha")
        self.add("b", "quokka 主条目", "quokka alpha beta")
        self.add("d", "只命中一个词", "zebra")
        self.add("e1", "陪跑条目一", "quokka alpha beta")
        self.add("e2", "陪跑条目二", "quokka alpha beta")
        self.reindex()
        import sqlite3
        conn = sqlite3.connect(self.index_file)
        try:
            kept, total = query._idf_mass_fallback(
                conn, ["zebra", "quokka", "alpha", "beta"], None, 20)
        finally:
            conn.close()
        ids = [row[0] for row in kept]
        self.assertEqual(total, len(kept))
        self.assertIn("b", ids)                 # 第一名，必然保留
        self.assertIn("a", ids)                 # 0.71 × best，按第一名为基准应保留
        self.assertNotIn("d", ids)              # 0.44 × best，低于阈值，丢掉
        self.assertGreater(query.RELATIVE_MASS_RATIO, 0.44)
        self.assertLessEqual(query.RELATIVE_MASS_RATIO, 0.71)

    def test_broad_fallback_needs_one_solid_term(self):
        # 8 个字都在两篇里出现过（df=N），但都不是实词：没有 df<=N/2 的 gram 可依据，
        # 宁可空手也不按"撞上虚词"的顺序端出无关条目。
        self.add("x", "条目甲", "甲 丙 戊 庚 乙 丁 己 辛 磁盘")
        self.add("y", "条目乙", "乙 丁 己 辛 甲 丙 戊 庚 内存")
        self.reindex()
        status, body = self.search("甲乙丙丁戊己庚辛")
        self.assertEqual(status, 200)
        self.assertEqual(body["total"], 0)
        self.assertEqual(body["results"], [])

