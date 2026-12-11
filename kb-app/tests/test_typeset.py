"""S7 排版与代码块测试（纯函数，不需要 vault、不联网）。"""

import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from wechat import extract, h2md  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "wechat")
TICK = chr(96)
FENCE = TICK * 3


def fixture(name):
    with open(os.path.join(FIXTURES, name), "r", encoding="utf-8") as handle:
        return handle.read()


def fence_body(markdown):
    """取出第一个围栏代码块的正文（正确处理带语言标注的开围栏）。"""
    lines = markdown.split("\n")
    starts = [i for i, line in enumerate(lines) if line.startswith(FENCE)]
    if len(starts) < 2:
        return ""
    return "\n".join(lines[starts[0] + 1:starts[1]])


class TestLanguageLine(unittest.TestCase):
    """微信把语言标签渲染成代码第一行：要搬进围栏，且不能误删真代码行。"""

    def markdown(self, inner, **kwargs):
        html = "<div id='js_content'>" + inner + "</div>"
        markdown, _ = h2md.html_to_markdown(html, **kwargs)
        return markdown

    def test_language_first_line_moved_into_fence(self):
        markdown = self.markdown(
            "<pre><code>   promql</code>"
            "<code>rate(node_cpu_seconds_total[5m])</code></pre>")
        self.assertEqual(markdown, FENCE + "promql\nrate(node_cpu_seconds_total[5m])\n" + FENCE)

    def test_language_first_line_duplicated_with_data_lang(self):
        markdown = self.markdown(
            "<pre data-lang='ini'><code>   ini</code>"
            "<code>[Unit]</code><code>Description=vllm</code></pre>")
        self.assertEqual(markdown,
                         FENCE + "ini\n[Unit]\nDescription=vllm\n" + FENCE)

    def test_real_code_first_line_is_kept(self):
        for first in ("[Unit]", "echo hi", "for i in $(seq 1 3); do"):
            markdown = self.markdown(
                "<pre data-lang='ini'><code>" + first + "</code>"
                "<code>Description=x</code></pre>")
            self.assertIn(first, markdown, first)
            self.assertEqual(len(fence_body(markdown).split("\n")), 2)

    def test_synonym_language_line_removed(self):
        markdown = self.markdown(
            "<pre data-lang='sh'><code>bash</code><code>kubectl get pods</code></pre>")
        self.assertEqual(markdown, FENCE + "sh\nkubectl get pods\n" + FENCE)

    def test_single_line_block_not_emptied(self):
        markdown = self.markdown("<pre><code>bash</code></pre>")
        self.assertIn("bash", markdown)

    def test_lang_line_false_reproduces_leak(self):
        html = ("<div id='js_content'><pre><code>promql</code>"
                "<code>up</code></pre></div>")
        leaked, _ = h2md.html_to_markdown(html, lang_line=False)
        fixed, _ = h2md.html_to_markdown(html)
        self.assertTrue(leaked.startswith(FENCE + "\npromql"), leaked[:30])
        self.assertTrue(fixed.startswith(FENCE + "promql"), fixed[:30])


class TestTables(unittest.TestCase):
    """GFM 管道表：thead 优先 / 首行当表头 / 对齐 / colspan 补齐 / 转义。"""

    def markdown(self, inner):
        html = "<div id='js_content'>" + inner + "</div>"
        markdown, _ = h2md.html_to_markdown(html)
        return markdown

    def test_table_with_thead_and_nested_tags(self):
        markdown = self.markdown(
            "<table><thead><tr>"
            "<th style='text-align: left;'><section><span leaf=''>失败模式</span></section></th>"
            "<th>典型代价</th></tr></thead>"
            "<tbody><tr><td><p>日志没开</p></td><td><section>故障无现场</section></td></tr>"
            "<tr><td>日志反噬</td><td>卡顿 15s</td></tr></tbody></table>")
        self.assertEqual(markdown,
                         "| 失败模式 | 典型代价 |\n"
                         "| :--- | --- |\n"
                         "| 日志没开 | 故障无现场 |\n"
                         "| 日志反噬 | 卡顿 15s |")

    def test_table_without_thead_uses_first_row(self):
        markdown = self.markdown(
            "<table><tr><td>阶段</td><td>动作</td></tr>"
            "<tr><td>Young</td><td>常规回收</td></tr></table>")
        self.assertEqual(markdown,
                         "| 阶段 | 动作 |\n"
                         "| --- | --- |\n"
                         "| Young | 常规回收 |")

    def test_alignment_marks(self):
        markdown = self.markdown(
            "<table><thead><tr>"
            "<th style='text-align: left;'>左</th>"
            "<th style='text-align: center;'>中</th>"
            "<th style='text-align: right;'>右</th>"
            "<th>默认</th></tr></thead>"
            "<tbody><tr><td>1</td><td>2</td><td>3</td><td>4</td></tr></tbody></table>")
        self.assertEqual(markdown.split("\n")[1], "| :--- | :---: | ---: | --- |")

    def test_colspan_pads_empty_columns(self):
        markdown = self.markdown(
            "<table><thead><tr><th>a</th><th>b</th><th>c</th></tr></thead>"
            "<tbody><tr><td colspan='3'>合并标题</td></tr>"
            "<tr><td>1</td><td>2</td><td>3</td></tr></tbody></table>")
        rows = markdown.split("\n")
        self.assertEqual(rows[2], "| 合并标题 |  |  |")
        self.assertEqual(rows[3], "| 1 | 2 | 3 |")

    def test_pipe_escaped_and_br_kept(self):
        markdown = self.markdown(
            "<table><thead><tr><th>命令</th><th>说明</th></tr></thead>"
            "<tbody><tr><td>a | b</td><td>第一行<br>第二行</td></tr></tbody></table>")
        self.assertIn("| a \\| b | 第一行<br>第二行 |", markdown)

    def test_typeset_leaves_table_untouched(self):
        markdown = "| 失败模式 | 典型代价 |\n| --- | --- |\n| 日志没开 | 无现场 |"
        self.assertEqual(h2md.typeset(markdown), markdown)


class TestCodeBlocks(unittest.TestCase):
    """微信把每行代码渲染成一个 <li>，容器内必须还原换行；语言取 data-lang。"""

    def test_pre_with_li_lines_keeps_line_breaks(self):
        html = ("<div id='js_content'><p>示例：</p><pre>"
                "<ul><li>CFLAGS := -O2</li><li>all: build</li>"
                "<li>	$(MAKE) -C src</li></ul></pre></div>")
        markdown, _ = h2md.html_to_markdown(html)
        self.assertEqual(markdown.count(FENCE), 2)
        self.assertEqual(fence_body(markdown), "CFLAGS := -O2\nall: build\n	$(MAKE) -C src")
        self.assertTrue(markdown.startswith("示例："), markdown[:20])

    def test_pre_with_code_element_per_line(self):
        # 微信真实形态：一个 <code> 就是一行（不是 <li>）
        html = ("<div id='js_content'><pre class='code-snippet__js' data-lang=\"bash\">"
                "<code><span leaf=\"\">echo 1</span></code>"
                "<code><span leaf=\"\">echo&nbsp;2</span></code>"
                "<code><span leaf=\"\">echo 3</span></code></pre></div>")
        markdown, _ = h2md.html_to_markdown(html)
        self.assertEqual(fence_body(markdown), "echo 1\necho 2\necho 3")
        self.assertTrue(markdown.startswith(FENCE + "bash"), markdown[:30])

    def test_pre_data_lang_fence(self):
        html = ("<div id='js_content'><pre data-lang=\"java\">"
                "<li>public class A {</li><li>    int x;</li><li>}</li></pre></div>")
        markdown, _ = h2md.html_to_markdown(html)
        self.assertTrue(markdown.startswith(FENCE + "java"), markdown[:40])
        self.assertIn("public class A {", markdown)

    def test_pre_class_language_fence(self):
        html = ("<div id='js_content'><pre><code class=\"language-ruby\">"
                "<li>puts 1</li><li>puts 2</li></code></pre></div>")
        markdown, _ = h2md.html_to_markdown(html)
        self.assertTrue(markdown.startswith(FENCE + "ruby"), markdown[:40])
        self.assertIn("puts 1\nputs 2", markdown)

    def test_inline_code_stays_inline(self):
        html = "<div id='js_content'><p>用 <code>-Xlog:gc</code> 打开日志。</p></div>"
        markdown, _ = h2md.html_to_markdown(html)
        self.assertNotIn(FENCE, markdown)
        self.assertIn("用 " + TICK + "-Xlog:gc" + TICK + " 打开日志。", markdown)

    def test_plain_multiline_pre_not_broken(self):
        html = "<div id='js_content'><pre><code>line1\nline2\nline3</code></pre></div>"
        markdown, _ = h2md.html_to_markdown(html)
        self.assertEqual(fence_body(markdown), "line1\nline2\nline3")

    def test_pre_breaks_false_reproduces_collapse(self):
        html = "<div id='js_content'><pre><li>a</li><li>b</li><li>c</li></pre></div>"
        collapsed, _ = h2md.html_to_markdown(html, pre_breaks=False)
        fixed, _ = h2md.html_to_markdown(html)
        self.assertEqual(len(fence_body(collapsed).split("\n")), 1)
        self.assertEqual(len(fence_body(fixed).split("\n")), 3)


class TestTypeset(unittest.TestCase):
    """S7 排版规则：伪标题 / 裸 URL / 列表不被空行打断 / 清理 / 图片独立。"""

    def test_pseudo_heading_promoted(self):
        out = h2md.typeset("**视频版课程**\n\n正文段落。")
        self.assertIn("## 视频版课程", out)
        self.assertNotIn("**视频版课程**", out)

    def test_pseudo_heading_rejects_long_punctuation_and_real_heading(self):
        self.assertIsNone(h2md.pseudo_heading_text("**" + "很长的标题" * 5 + "**"))
        self.assertIsNone(h2md.pseudo_heading_text("**这是一句话。**"))
        self.assertIsNone(h2md.pseudo_heading_text("## 已经是标题"))
        self.assertIsNone(h2md.pseudo_heading_text("**没有闭合"))
        self.assertEqual(h2md.pseudo_heading_text("**注意**"), "注意")

    def test_bold_in_heading_and_list_untouched(self):
        out = h2md.typeset("## **已经标题**\n\n- **列表里的加粗** 不动\n- 第二项")
        self.assertIn("## **已经标题**", out)
        self.assertIn("- **列表里的加粗** 不动", out)
        self.assertIn("- 第二项", out)

    def test_bare_url_becomes_list_item(self):
        out = h2md.typeset("点击阅读原文：\n\nhttps://edu.kb-host.com/roadmap/cloudnative")
        self.assertIn("- [cloudnative](https://edu.kb-host.com/roadmap/cloudnative)", out)
        self.assertNotIn("\nhttps://edu.kb-host.com", out)

    def test_consecutive_urls_merge_into_one_list(self):
        out = h2md.typeset(
            "https://a.example.com/x\n\nhttps://b.example.com/y\n\nhttps://c.example.com/z")
        self.assertEqual(out, "- [x](https://a.example.com/x)\n"
                              "- [y](https://b.example.com/y)\n"
                              "- [z](https://c.example.com/z)")

    def test_url_after_list_item_becomes_subitem(self):
        out = h2md.typeset("- 课时 1\n\nhttps://developer.kb-host.com/article/717581")
        self.assertIn("- 课时 1", out)
        self.assertIn("  - [developer.kb-host.com](https://developer.kb-host.com/article/717581)", out)

    def test_list_not_broken_by_blank_lines(self):
        out = h2md.typeset("- 课时 1\n\n- 课时 2\n\n1. 第一步\n\n2. 第二步")
        self.assertEqual(out, "- 课时 1\n- 课时 2\n\n1. 第一步\n2. 第二步")

    def test_zero_width_chars_and_nbsp_cleaned(self):
        self.assertEqual(h2md.typeset("文\u200b本\u00a0 带\ufeff零宽"), "文本 带零宽")

    def test_blank_line_runs_collapsed(self):
        self.assertEqual(h2md.typeset("a\n\n\n\n\nb"), "a\n\nb")

    def test_image_line_isolated(self):
        out = h2md.typeset("文字段\n![图](IMGREF0)\n下一段")
        self.assertEqual(out, "文字段\n\n![图](IMGREF0)\n\n下一段")

    def test_paragraph_with_br_not_merged(self):
        out = h2md.typeset("第一行\n第二行\n\n另起一段")
        self.assertEqual(out, "第一行\n第二行\n\n另起一段")

    def test_strip_duplicate_h1_same_title(self):
        title = "JDK 21 容器 JVM GC 最佳实践"
        out = h2md.strip_duplicate_title("# JDK 21 容器 JVM GC 最佳实践\n\n正文开始。", title)
        self.assertEqual(out, "正文开始。")

    def test_strip_duplicate_h1_when_substring_of_title(self):
        # 生产那篇的真实形态：H1 是 title 的后半截，且标点/空白不同
        title = "JDK 21 容器 JVM GC 最佳实践：-Xlog 日志、参数基线与 FGC 治理告警体系"
        body = "# -Xlog 日志、参数基线与 FGC 治理告警体系\n\n\n第一段。"
        self.assertEqual(h2md.strip_duplicate_title(body, title), "第一段。")

    def test_keep_unrelated_h1(self):
        title = "JDK 21 容器 JVM GC 最佳实践"
        body = "# 强烈推荐：一个真实事故复盘\n\n正文。"
        self.assertEqual(h2md.strip_duplicate_title(body, title), body)

    def test_list_item_quote_restored_to_blockquote(self):
        out = h2md.typeset("- > **本篇定位**：这是引用\n- 正常列表项")
        self.assertIn("> **本篇定位**：这是引用", out)
        self.assertNotIn("- >", out)
        self.assertIn("- 正常列表项", out)
        self.assertEqual(h2md.typeset("1. > 有序列表里的引用"), "> 有序列表里的引用")

    def test_consecutive_quotes_merge_and_stay_separate_from_list(self):
        out = h2md.typeset("- > 第一句\n- > 第二句\n\n- 列表项")
        self.assertIn("> 第一句\n> 第二句", out)
        self.assertIn("\n\n- 列表项", out)

    def test_real_article_baseline_counts(self):
        """真文章（/s/6pS4GesPuRfFw1ly9GUL6Q）截断副本的结构基线，防排版回归。

        原文 3.5MB；fixture 只把长文本截到 24 字符，标签/列表/URL 结构全保留，
        before/after 的关键计数与原文实测完全一致（纯离线，不联网）。
        """
        page = fixture("article_real_trimmed.html")
        info = extract.extract(page)
        before, _ = h2md.html_to_markdown(info["content_html"], apply_typeset=False)
        after, _ = h2md.html_to_markdown(info["content_html"])

        def counts(markdown):
            lines = markdown.split("\n")
            return {
                "h2": sum(1 for line in lines if re.match(r"^##[^#]", line)),
                "list_items": sum(1 for line in lines
                                  if re.match(r"^\s*([-*+]|\d+\.)\s", line)),
                "bare_url": sum(1 for line in lines
                                if re.match(r"^https?://\S+$", line.strip())),
                "urls": len(re.findall(r"https?://[^\s)\]]+", markdown)),
                "lines": len(lines),
            }

        before_counts = counts(before)
        after_counts = counts(after)
        self.assertEqual(before_counts, {"h2": 0, "list_items": 21, "bare_url": 6,
                                         "urls": 24, "lines": 66})
        self.assertEqual(after_counts, {"h2": 4, "list_items": 27, "bare_url": 0,
                                        "urls": 24, "lines": 56})
        self.assertEqual(after_counts["urls"], before_counts["urls"])  # URL 一个都不能丢
        self.assertGreaterEqual(after_counts["list_items"], 15)
        self.assertEqual(after_counts["bare_url"], 0)

    def test_typeset_applied_by_default_but_optional(self):
        html = ("<div id='js_content'><p><strong>视频版课程</strong></p>"
                "<p>https://a.example.com/x</p></div>")
        on, _ = h2md.html_to_markdown(html)
        off, _ = h2md.html_to_markdown(html, apply_typeset=False)
        self.assertIn("## 视频版课程", on)
        self.assertIn("- [x](https://a.example.com/x)", on)
        self.assertNotIn("## ", off)
        self.assertIn("https://a.example.com/x", off)


