"""S15：粘贴转 Markdown（ingest/text2md）+ 列表 chars（契约 §4.7）。"""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ingest import text2md  # noqa: E402
from server import api, store  # noqa: E402


class IngestTextCase(unittest.TestCase):
    def convert(self, payload, raw_size=None):
        return text2md.handle(payload, raw_size=raw_size)

    def markdown_of(self, payload):
        status, body = self.convert(payload)
        self.assertEqual(status, 200, body)
        return body["markdown"]


class TestInference(IngestTextCase):
    def test_ordered_lines_become_ordered_list(self):
        markdown = self.markdown_of({"text": "部署步骤\n1. 准备跳板机\n2. 安装 etcd\n3. 配置证书\n"})
        self.assertIn("1. 准备跳板机\n2. 安装 etcd\n3. 配置证书", markdown)
        status, body = self.convert({"text": "1. 甲\n2. 乙"})
        self.assertEqual(body["detected"], "text")
        self.assertEqual(body["stats"]["lists"], 2)

    def test_bullet_chars_become_unordered_list(self):
        markdown = self.markdown_of({"text": "要点\n• 备份先行\n• 先测再改\n"})
        self.assertIn("- 备份先行\n- 先测再改", markdown)

    def test_dash_lines_alone_go_through_inference_unchanged(self):
        # 契约 §4.7 规则 2（v9 修订）：单个特征不计分到阈值，'- ' 独占的内容走结构推断；
        # 推断结果必须与原文一致（不会被改写），这才是真正要保住的性质。
        status, body = self.convert({"text": "- 甲\n- 乙\n"})
        self.assertEqual(body["detected"], "text")
        self.assertEqual(body["markdown"], "- 甲\n- 乙")
        self.assertEqual(body["markdown"], "- 甲\n- 乙")
        # 而推断函数本身对短横线行也会产出无序列表
        markdown, _counts = text2md.infer_text("- 甲\n- 乙\n")
        self.assertEqual(markdown, "- 甲\n- 乙")

    def test_short_lines_become_headings(self):
        status, body = self.convert({"text": "目录\n部署路线总览（照着打勾）\n1. 第一步\n2. 第二步\n"})
        self.assertEqual(body["detected"], "text")
        self.assertIn("## 目录", body["markdown"])
        self.assertIn("## 部署路线总览（照着打勾）", body["markdown"])
        self.assertGreaterEqual(body["stats"]["headings"], 2)
        self.assertTrue(any("标题" in item for item in body["warnings"]))

    def test_long_or_punctuated_lines_stay_paragraphs(self):
        markdown = self.markdown_of({"text": "这是一句带句号的完整说明。\n另一段同样很长很长很长很长很长很长很长很长很长很长很长很长的话。\n"})
        self.assertNotIn("## ", markdown)
        self.assertIn("这是一句带句号的完整说明。", markdown)

    def test_indented_line_after_list_is_nested(self):
        markdown = self.markdown_of({"text": "1. 准备跳板机\n   先确认网络连通\n2. 安装 etcd\n   安装后立即备份\n"})
        self.assertIn("  - 先确认网络连通", markdown)
        self.assertIn("  - 安装后立即备份", markdown)

    def test_blank_line_splits_paragraphs(self):
        markdown = self.markdown_of({
            "text": "第一段第一行，带标点。\n第一段第二行，也带标点。\n\n第二段同样带标点。\n"})
        self.assertIn("第一段第一行，带标点。\n第一段第二行，也带标点。\n\n第二段同样带标点。",
                      markdown)

    def test_text_content_is_not_rewritten(self):
        source = "1. 第一步：准备跳板机\n   细节 A\n2. 第二步：安装 etcd\n"
        markdown = self.markdown_of({"text": source})
        for token in ("第一步：准备跳板机", "第二步：安装 etcd", "细节 A"):
            self.assertIn(token, markdown)


class TestMarkdownAndHtml(IngestTextCase):
    def test_existing_markdown_is_untouched(self):
        source = "# 标题\n\n正文段落\n\n- 甲\n- 乙\n"
        status, body = self.convert({"text": source})
        self.assertEqual(status, 200)
        self.assertEqual(body["detected"], "markdown")
        self.assertEqual(body["markdown"], source.rstrip("\n"))
        self.assertTrue(body["warnings"])

    def test_markdown_health_warning_for_unclosed_fence(self):
        status, body = self.convert({"text": "# 标题\n\n" + chr(96) * 3 + "bash\necho hi\n"})
        self.assertEqual(body["detected"], "markdown")
        self.assertTrue(any("围栏" in item for item in body["warnings"]), body["warnings"])

    def test_html_goes_through_converter(self):
        html = "<h2>标题</h2><ul><li>甲</li><li>乙</li></ul><p>段落</p>"
        status, body = self.convert({"html": html})
        self.assertEqual(status, 200)
        self.assertEqual(body["detected"], "html")
        self.assertIn("## 标题", body["markdown"])
        self.assertIn("- 甲", body["markdown"])
        self.assertIn("段落", body["markdown"])
        self.assertTrue(any("HTML" in item for item in body["warnings"]))

    def test_html_plus_text_is_mixed(self):
        status, body = self.convert({"html": "<p>来自 HTML</p>", "text": "附带纯文本"})
        self.assertEqual(body["detected"], "mixed")

    def test_html_table_and_code(self):
        html = ("<table><tr><td>甲</td><td>乙</td></tr></table>"
                "<pre data-lang='bash'><code>echo 1</code><code>echo 2</code></pre>")
        markdown = self.markdown_of({"html": html})
        self.assertIn("| 甲 | 乙 |", markdown)
        self.assertIn(chr(96) * 3 + "bash", markdown)


class TestLimits(IngestTextCase):
    def test_empty_input_is_400(self):
        for payload in ({}, {"text": "   "}, {"text": "", "html": ""}):
            status, body = self.convert(payload)
            self.assertEqual(status, 400, payload)
            self.assertEqual(body["error"], "缺少内容")

    def test_oversize_is_413(self):
        status, body = self.convert({"text": "x"}, raw_size=text2md.MAX_BYTES + 1)
        self.assertEqual(status, 413)
        self.assertEqual(body["error"], "内容过大")

    def test_stats_and_warnings_present(self):
        status, body = self.convert({"text": "目录\n1. 甲\n2. 乙\n"})
        self.assertEqual(set(body["stats"]), {"chars", "lines", "headings", "lists"})
        self.assertTrue(body["warnings"])
        self.assertGreater(body["stats"]["chars"], 0)


class TestChars(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="kbv-chars-")
        store.ensure_vault(self.root)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_chars_counts_body_without_whitespace(self):
        body = "磁" * 150 + "\n\n" + " " * 10 + "inode" * 25  # 150 + 125 = 275 非空白
        store.write_entry(self.root, "2026-11-04-chars",
                          {"id": "2026-11-04-chars", "type": "incident",
                           "title": "标题", "date": "2026-11-04",
                           "updated": "2026-11-04", "tags": [], "systems": [],
                           "related": []}, body)
        status, payload = api.entries(self.root, {})
        self.assertEqual(status, 200)
        entry = payload["entries"][0]
        self.assertEqual(entry["chars"], len("".join(body.split())))

    def test_chars_for_300_char_body(self):
        body = "磁" * 300  # 正好 300 个非空白字符
        store.write_entry(self.root, "2026-11-04-b300",
                          {"id": "2026-11-04-b300", "type": "guide",
                           "title": "300 字", "date": "2026-11-04",
                           "updated": "2026-11-04", "tags": [], "systems": [],
                           "related": []}, body)
        status, payload = api.entries(self.root, {})
        entry = payload["entries"][0]
        self.assertEqual(entry["chars"], 300)
        self.assertLess(len(entry["excerpt"]), 300)  # excerpt 依旧只是摘要

    def test_chars_mixed_latin_and_cjk(self):
        body = "abc 123 中文测试\t\n  换行"
        self.assertEqual(store.body_chars(body), len("abc123中文测试换行"))


if __name__ == "__main__":
    unittest.main()
