"""PDF 版面重建：坐标 → 标题 / 段落 / 代码块 / 表格。"""

import os
import re
import subprocess
import unittest
from unittest import mock
from xml.sax.saxutils import escape

from ingest import docs, pdflayout

FENCE = chr(96) * 3


def _xml(pages):
    """pages: [[(top, left, width, height, size, text), ...], ...]"""
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<pdf2xml producer="poppler" version="21.01.0">']
    for number, texts in enumerate(pages, 1):
        out.append('<page number="%d" position="absolute" top="0" left="0" '
                   'height="1264" width="893">' % number)
        sizes = sorted({item[4] for item in texts})
        for fid, size in enumerate(sizes):
            out.append('<fontspec id="%d" size="%g" family="Times" color="#000000"/>'
                       % (fid, size))
        for top, left, width, height, size, text in texts:
            out.append('<text top="%g" left="%g" width="%g" height="%g" font="%d">%s</text>'
                       % (top, left, width, height, sizes.index(size), escape(text)))
        out.append("</page>")
    out.append("</pdf2xml>")
    return "\n".join(out)


def _body(top, text, left=67.0, size=12.0):
    return (top, left, 700.0, size * 1.9, size, text)


class ParseTest(unittest.TestCase):
    def test_paragraph_merges_hard_wrapped_lines(self):
        xml = _xml([[
            _body(160, "这是第一行被硬折的"),
            _body(191, "中文段落，应当合并。"),
            _body(280, "The quick brown"),
            _body(311, "fox jumps over the line."),
        ]])
        markdown, warnings = pdflayout.parse_pdf2xml(xml)
        self.assertIn("这是第一行被硬折的中文段落，应当合并。", markdown)
        self.assertIn("The quick brown fox jumps over the line.", markdown)
        self.assertEqual(warnings, [pdflayout.PDF_LAYOUT_WARNING])

    def test_code_block_fence_keeps_four_log_lines(self):
        xml = _xml([[
            _body(160, "下面是启动日志，用于说明服务启动过程。"),
            _body(191, "日志里包含时间戳、级别与线程名等信息。"),
            _body(222, "每一行都是一条独立的日志记录。"),
            _body(253, "阅读时应当逐行对照，不要合并。"),
            (400, 74.0, 500.0, 18.0, 9.0, "16:56:24.073 [main] INFO  Starting"),
            (418, 74.0, 500.0, 18.0, 9.0, "16:56:24.078 [main] DEBUG Running"),
            (436, 74.0, 500.0, 18.0, 9.0, "16:56:28.694 [main] INFO  Cache ready"),
            (454, 74.0, 500.0, 18.0, 9.0, "16:56:29.152 [main] INFO  Protocol up"),
        ]])
        markdown, _warnings = pdflayout.parse_pdf2xml(xml)
        block = FENCE + "text\n16:56:24.073 [main] INFO  Starting\n" \
                        "16:56:24.078 [main] DEBUG Running\n" \
                        "16:56:28.694 [main] INFO  Cache ready\n" \
                        "16:56:29.152 [main] INFO  Protocol up\n" + FENCE
        self.assertIn(block, markdown)

    def test_table_rebuilt_with_header_row(self):
        xml = _xml([[
            _body(160, "下面用一张表对比三个演进阶段的差异。"),
            _body(191, "表格的每一列都对应一个固定的判断维度。"),
            _body(222, "阶段差异决定了后续的拆分节奏与投入。"),
            (500, 100.0, 40.0, 20.0, 12.0, "阶段"),
            (500, 300.0, 40.0, 20.0, 12.0, "部署形态"),
            (500, 500.0, 40.0, 20.0, 12.0, "典型问题"),
            (530, 100.0, 40.0, 20.0, 12.0, "单体"),
            (530, 300.0, 40.0, 20.0, 12.0, "单一 war 包"),
            (530, 500.0, 40.0, 20.0, 12.0, "发布耦合"),
            (560, 100.0, 40.0, 20.0, 12.0, "微服务"),
            (560, 300.0, 40.0, 20.0, 12.0, "多服务部署"),
            (560, 500.0, 40.0, 20.0, 12.0, "链路治理"),
        ]])
        markdown, _warnings = pdflayout.parse_pdf2xml(xml)
        self.assertIn("| 阶段 | 部署形态 | 典型问题 |", markdown)
        self.assertIn("| --- | --- | --- |", markdown)
        self.assertIn("| 单体 | 单一 war 包 | 发布耦合 |", markdown)
        self.assertIn("| 微服务 | 多服务部署 | 链路治理 |", markdown)

    def test_heading_levels_follow_font_size(self):
        xml = _xml([[
            (100, 67.0, 400.0, 44.0, 24.0, "第三章 架构演进"),
            (150, 67.0, 300.0, 30.0, 17.0, "3.1 拆分前提"),
            (200, 67.0, 200.0, 26.0, 13.9, "3.1.1 边界判断"),
            _body(250, "正文第一行用于确立基准字号与主栏位置。"),
            _body(281, "正文第二行继续说明拆分之前必须确认的事情。"),
            _body(312, "正文第三行补充团队与链路的实际约束条件。"),
            _body(343, "正文第四行收尾并给出下一步的判断依据。"),
        ]])
        markdown, _warnings = pdflayout.parse_pdf2xml(xml)
        self.assertIn("# 第三章 架构演进", markdown)
        self.assertIn("## 3.1 拆分前提", markdown)
        self.assertIn("### 3.1.1 边界判断", markdown)

    def test_running_header_and_footer_dropped(self):
        pages = []
        for index in range(3):
            pages.append([
                (20, 67.0, 300.0, 15.0, 10.0, "内部技术文档 严禁外传"),
                _body(300 + index * 40, "第%d页的正文内容，用来确认页眉页脚被丢弃。" % (index + 1)),
                (1220, 67.0, 200.0, 15.0, 10.0, "机密 · 请勿外传"),
            ])
        markdown, _warnings = pdflayout.parse_pdf2xml(_xml(pages))
        self.assertNotIn("内部技术文档", markdown)
        self.assertNotIn("机密", markdown)
        for index in range(3):
            self.assertIn("第%d页的正文内容" % (index + 1), markdown)

    def test_invalid_xml_raises(self):
        with self.assertRaises(pdflayout.PdfLayoutError):
            pdflayout.parse_pdf2xml("<not-xml")

    def test_empty_text_layer_raises(self):
        xml = ('<?xml version="1.0" encoding="UTF-8"?><pdf2xml>'
               '<page number="1" height="1264" width="893"></page></pdf2xml>')
        with self.assertRaises(pdflayout.PdfLayoutError):
            pdflayout.parse_pdf2xml(xml)


class ConvertFallbackTest(unittest.TestCase):
    def test_missing_pdftohtml_falls_back(self):
        with mock.patch("ingest.pdflayout.shutil.which", return_value=None), \
             mock.patch("ingest.docs._pdf_text", return_value=("回退路径文本 " * 4, 1)):
            result = docs.convert_pdf(b"%PDF-1.4", "样例.pdf")
        self.assertEqual(result["warnings"], [docs.PDF_WARNING])
        self.assertIn("回退路径文本", result["markdown"])

    def test_pdftohtml_timeout_falls_back(self):
        expired = subprocess.TimeoutExpired("pdftohtml", 1)
        with mock.patch("ingest.pdflayout.shutil.which", return_value="/usr/bin/pdftohtml"), \
             mock.patch("ingest.pdflayout.subprocess.run", side_effect=expired), \
             mock.patch("ingest.docs._pdf_text", return_value=("超时回退文本 " * 4, 1)):
            result = docs.convert_pdf(b"%PDF-1.4", "超时.pdf")
        self.assertEqual(result["warnings"], [docs.PDF_WARNING])
        self.assertIn("超时回退文本", result["markdown"])

    def test_layout_title_not_duplicated_when_it_matches_filename(self):
        markdown = "# 示例文档\n\n正文内容足够长，用于通过字符数下限检查。"
        with mock.patch("ingest.pdflayout.extract",
                        return_value=(markdown, [pdflayout.PDF_LAYOUT_WARNING], 1)):
            result = docs.convert_pdf(b"%PDF-1.4", "示例文档.pdf")
        self.assertNotIn("# 示例文档", result["markdown"])
        self.assertEqual(result["title"], "示例文档")
        self.assertEqual(result["warnings"], [pdflayout.PDF_LAYOUT_WARNING])


def _xml_fam(pages):
    """pages: [[(top, left, width, height, size, text, family), ...], ...]

    fontspec 是文档级 id 表：按 (size, family) 全局编号，跨页才不会因局部编号覆盖。
    """
    keys = []
    for texts in pages:
        for item in texts:
            if (item[4], item[6]) not in keys:
                keys.append((item[4], item[6]))
    keys.sort()
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<pdf2xml producer="poppler" version="21.01.0">']
    for number, texts in enumerate(pages, 1):
        out.append('<page number="%d" position="absolute" top="0" left="0" '
                   'height="1264" width="893">' % number)
        if number == 1:
            for fid, (size, family) in enumerate(keys):
                out.append('<fontspec id="%d" size="%g" family="%s" color="#000000"/>'
                           % (fid, size, escape(family)))
        for top, left, width, height, size, text, family in texts:
            out.append('<text top="%g" left="%g" width="%g" height="%g" font="%d">%s</text>'
                       % (top, left, width, height, keys.index((size, family)),
                          escape(text)))
        out.append("</page>")
    out.append("</pdf2xml>")
    return "\n".join(out)


class FontTest(unittest.TestCase):
    def test_mono_family_is_code_block_at_body_size(self):
        xml = _xml_fam([[
            _body(160, "下面这段是容器启动脚本。") + ("MicrosoftYaHei",),
            _body(191, "脚本里的每一行都要原样保留。") + ("MicrosoftYaHei",),
            (400, 74.0, 180.0, 17.0, 13.0, "cd /opt/app && ./start.sh", "LucidaConsole"),
            (420, 74.0, 150.0, 17.0, 13.0, "$ systemctl status app", "LucidaConsole"),
        ]])
        markdown, _warnings = pdflayout.parse_pdf2xml(xml)
        self.assertIn(FENCE + "text\ncd /opt/app && ./start.sh\n"
                      "$ systemctl status app\n" + FENCE, markdown)

    def test_color_spans_on_one_line_join_without_space(self):
        xml = _xml_fam([[
            _body(160, "这行正文用于固定基准字号。") + ("MicrosoftYaHei",),
            _body(191, "这一行同样用于固定基准字号。") + ("MicrosoftYaHei",),
            (400, 74.0, 100.0, 17.0, 13.0, "# 启动脚本", "LucidaConsole"),
            (400, 174.0, 60.0, 17.0, 13.0, "echo ok", "LucidaConsole"),
            (400, 234.0, 90.0, 17.0, 13.0, "&& sleep 3", "LucidaConsole"),
            (420, 74.0, 200.0, 17.0, 13.0, "tail -f /var/log/app.log", "LucidaConsole"),
        ]])
        markdown, _warnings = pdflayout.parse_pdf2xml(xml)
        self.assertIn("# 启动脚本echo ok&& sleep 3", markdown)
        self.assertNotIn("| # 启动脚本 |", markdown)

    def test_mono_rows_are_not_taken_as_table(self):
        xml = _xml_fam([[
            _body(160, "表格判定只对非等宽字体生效。") + ("MicrosoftYaHei",),
            _body(191, "等宽字体里同样有多列坐标。") + ("MicrosoftYaHei",),
            (400, 74.0, 100.0, 17.0, 13.0, "select *", "Courier New"),
            (400, 300.0, 100.0, 17.0, 13.0, "from t1", "Courier New"),
            (400, 500.0, 100.0, 17.0, 13.0, "where id=1", "Courier New"),
            (420, 74.0, 100.0, 17.0, 13.0, "update t2", "Courier New"),
            (420, 300.0, 100.0, 17.0, 13.0, "set a=1", "Courier New"),
            (420, 500.0, 100.0, 17.0, 13.0, "where id=2", "Courier New"),
        ]])
        markdown, _warnings = pdflayout.parse_pdf2xml(xml)
        self.assertNotIn("| --- |", markdown)
        self.assertIn(FENCE + "text", markdown)

    def test_radical_glyphs_are_normalized(self):
        xml = _xml([[_body(160, "\u9ad8\u901f\u589e\u2ed3\u9636\u6bb5\u4e0e\u5e94\u2f64")]])
        markdown, _warnings = pdflayout.parse_pdf2xml(xml)
        self.assertIn("\u9ad8\u901f\u589e\u957f\u9636\u6bb5\u4e0e\u5e94\u7528", markdown)


FENCE_LINE = re.compile(r"^(`{3,})(?:text)?$")
REAL_PAGES = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "fixtures", "real_pages_16_26.xml")


def _fence_spans(markdown):
    """每个围栏的 (正文首行, 正文末行) 下标。"""
    spans = []
    opened = None
    for pos, line in enumerate(markdown.split("\n")):
        match = FENCE_LINE.match(line)
        if not match:
            continue
        if opened is None:
            opened = (pos, match.group(1))
        elif match.group(1) == opened[1]:
            spans.append((opened[0] + 1, pos))
            opened = None
    return spans


def _outside_fences(markdown):
    lines = markdown.split("\n")
    fenced = set()
    for start, end in _fence_spans(markdown):
        fenced.update(range(start, end))
    return [line for pos, line in enumerate(lines) if pos not in fenced]


class RealPagesTest(unittest.TestCase):
    """真实 PDF（Typora 导出 64 页）第 16、26 页的原始几何回归。"""

    @classmethod
    def setUpClass(cls):
        with open(REAL_PAGES, encoding="utf-8") as handle:
            cls.markdown, _warnings = pdflayout.parse_pdf2xml(handle.read())
        cls.lines = cls.markdown.split("\n")

    def test_line_start_keeps_first_frag(self):
        """D1：行首片段 "22"（left=128 w=16）不能被当成页眉去掉。"""
        starts = [line for line in self.lines if line.startswith("22:02:19.730")]
        self.assertTrue(starts, "行首的 22 被当成页眉吃掉了")
        self.assertTrue(starts[0].startswith("22:02:19.730 [background-preinit]"))

    def test_frag_boundary_space_is_kept(self):
        """D1：片段边界的空白是版面证据，"Validator" 与 "6.2.5.Final" 之间要有空格。"""
        self.assertIn("HV000001: Hibernate Validator 6.2.5.Final", self.markdown)

    def test_docker_commands_stay_in_one_fence_in_reading_order(self):
        """D3/D5：同一视觉行按 left 排序，整段 docker 操作聚成一个围栏。"""
        login = [pos for pos, line in enumerate(self.lines) if "docker login $HARBOR" in line]
        self.assertTrue(login)
        spans = [span for span in _fence_spans(self.markdown) if span[0] <= login[0] < span[1]]
        self.assertTrue(spans, "docker 命令没有进围栏")
        body = self.lines[spans[0][0]:spans[0][1]]
        upload = [pos for pos, line in enumerate(body) if "上传镜像" in line]
        self.assertTrue(upload, "代码块里丢了 # 上传镜像")
        self.assertLess(upload[0], [pos for pos, line in enumerate(body)
                                    if "docker login" in line][0])

    def test_hash_comment_stays_inside_fence(self):
        """D5：围栏内以 # 开头的行是注释，不能变成标题。"""
        for line in _outside_fences(self.markdown):
            self.assertFalse(line.startswith("#") and "docker" in line, line)
            self.assertNotIn("上传镜像", line)
        fenced = [pos for pos, line in enumerate(self.lines) if "上传镜像" in line]
        spans = _fence_spans(self.markdown)
        self.assertTrue(any(start <= fenced[0] < end for start, end in spans))

    def test_page_without_fontspec_is_still_monospace(self):
        """fontspec 是文档级 id 表：第 26 页自己没有 fontspec，仍要认出等宽代码。"""
        fenced = [pos for pos, line in enumerate(self.lines) if line.startswith("22:02:19.730")]
        spans = _fence_spans(self.markdown)
        self.assertTrue(any(start <= fenced[0] < end for start, end in spans),
                        "第 26 页的日志没有被识别成代码块")


class RegressionTest(unittest.TestCase):
    """第 2 轮在 /tmp/real.xml 上冒烟发现的 5 类缺陷。"""

    def test_running_header_does_not_eat_body_text(self):
        """D1：只删页眉页脚区里的重复文本，正文里同样的 "22" 要留着。"""
        pages = []
        for top in (160, 191, 222):
            pages.append([
                (40.0, 67.0, 20.0, 11.0, 12.0, "22", "MicrosoftYaHei"),
                (top, 67.0, 700.0, 23.0, 12.0, "正文行用于固定基准字号", "MicrosoftYaHei"),
            ])
        pages.append([
            (452.0, 128.0, 16.0, 12.0, 9.0, "22", "LucidaConsole"),
            (452.0, 144.0, 468.0, 12.0, 9.0,
             ":02:19.730 [background-preinit] INFO  o.h.v.i.util.Version", "LucidaConsole"),
        ])
        markdown, _warnings = pdflayout.parse_pdf2xml(_xml_fam(pages))
        self.assertIn("22:02:19.730 [background-preinit]", markdown)

    def test_table_keeps_column_when_datacell_missing(self):
        """D2：缺一格的数据行不能让整张表塌成一串。"""
        xml = _xml_fam([[
            (160.0, 67.0, 700.0, 23.0, 12.0, "下表列出贡献者信息。", "MicrosoftYaHei"),
            (191.0, 67.0, 700.0, 23.0, 12.0, "缺失的单元格应当留空。", "MicrosoftYaHei"),
            (279.0, 129.0, 73.0, 18.0, 14.0, "贡献者名称", "MicrosoftYaHei"),
            (279.0, 284.0, 44.0, 18.0, 14.0, "贡献度", "MicrosoftYaHei"),
            (279.0, 371.0, 88.0, 18.0, 14.0, "文档变更记录", "MicrosoftYaHei"),
            (279.0, 508.0, 59.0, 18.0, 14.0, "个人主页", "MicrosoftYaHei"),
            (316.0, 129.0, 76.0, 18.0, 14.0, "马哥（马永亮）", "MicrosoftYaHei"),
            (316.0, 284.0, 30.0, 18.0, 14.0, "主编", "MicrosoftYaHei"),
            (316.0, 508.0, 190.0, 18.0, 14.0, "http://github.com/iKubernetes/",
             "MicrosoftYaHei"),
            (353.0, 129.0, 44.0, 18.0, 14.0, "王晓春", "MicrosoftYaHei"),
            (353.0, 284.0, 30.0, 18.0, 14.0, "作者", "MicrosoftYaHei"),
            (353.0, 371.0, 88.0, 18.0, 14.0, "补充登录日志", "MicrosoftYaHei"),
            (353.0, 508.0, 160.0, 18.0, 14.0, "http://www.wangxiaochun.com",
             "MicrosoftYaHei"),
        ]])
        markdown, _warnings = pdflayout.parse_pdf2xml(xml)
        self.assertIn("| 贡献者名称 | 贡献度 | 文档变更记录 | 个人主页 |", markdown)
        self.assertIn("| 马哥（马永亮） | 主编 |  | http://github.com/iKubernetes/ |",
                      markdown)
        self.assertIn("| 王晓春 | 作者 | 补充登录日志 | http://www.wangxiaochun.com |",
                      markdown)

    def test_multi_column_line_keeps_two_spaces(self):
        """D2：没被识别成表格的多列行，列之间至少两个空格，不许粘死。"""
        xml = _xml_fam([[
            (160.0, 67.0, 700.0, 23.0, 12.0, "这行正文用于固定基准字号。", "MicrosoftYaHei"),
            (191.0, 67.0, 700.0, 23.0, 12.0, "这一行同样用于固定基准字号。", "MicrosoftYaHei"),
            (279.0, 129.0, 73.0, 18.0, 12.0, "贡献者名称", "MicrosoftYaHei"),
            (279.0, 284.0, 44.0, 18.0, 12.0, "贡献度", "MicrosoftYaHei"),
            (279.0, 371.0, 88.0, 18.0, 12.0, "文档变更记录", "MicrosoftYaHei"),
            (279.0, 508.0, 59.0, 18.0, 12.0, "个人主页", "MicrosoftYaHei"),
        ]])
        markdown, _warnings = pdflayout.parse_pdf2xml(xml)
        self.assertIn("贡献者名称  贡献度  文档变更记录  个人主页", markdown)
        self.assertNotIn("贡献者名称贡献度", markdown)

    def test_overlapping_redraw_is_kept_once(self):
        """D4：描边/阴影层的重绘（top 差 1、x 区间重合）只保留一份。"""
        xml = _xml_fam([[
            (160.0, 67.0, 700.0, 23.0, 12.0, "这行正文用于固定基准字号。", "MicrosoftYaHei"),
            (221.0, 267.0, 35.0, 18.0, 12.0, "RuoYi", "MicrosoftYaHei"),
            (222.0, 267.0, 35.0, 18.0, 12.0, "RuoYi", "MicrosoftYaHei"),
            (221.0, 311.0, 40.0, 18.0, 12.0, "v4.7.8", "MicrosoftYaHei"),
            (222.0, 311.0, 40.0, 18.0, 12.0, "v4.7.8", "MicrosoftYaHei"),
            (221.0, 419.0, 27.0, 18.0, 12.0, "MIT", "MicrosoftYaHei"),
            (222.0, 419.0, 27.0, 18.0, 12.0, "MIT", "MicrosoftYaHei"),
        ]])
        markdown, _warnings = pdflayout.parse_pdf2xml(xml)
        self.assertNotIn("RuoYiRuoYi", markdown)
        self.assertNotIn("v4.7.8v4.7.8", markdown)
        self.assertNotIn("MITMIT", markdown)
        self.assertIn("RuoYi", markdown)

    def test_code_block_tolerates_prose_comment_line(self):
        """D5：块级聚合，夹一行非等宽的中文注释也不能把代码块打断。"""
        xml = _xml_fam([[
            (160.0, 67.0, 700.0, 23.0, 12.0, "下面这段是构建脚本。", "MicrosoftYaHei"),
            (191.0, 67.0, 700.0, 23.0, 12.0, "脚本里的中文注释不是正文。", "MicrosoftYaHei"),
            (222.0, 67.0, 700.0, 23.0, 12.0, "三行正文用于固定基准字号。", "MicrosoftYaHei"),
            (253.0, 67.0, 700.0, 23.0, 12.0, "四行正文用于固定基准字号。", "MicrosoftYaHei"),
            (400.0, 128.0, 300.0, 12.0, 8.0, "[root@host ~]#docker login", "LucidaConsole"),
            (418.0, 128.0, 200.0, 12.0, 8.0, "#上传镜像", "MicrosoftYaHei"),
            (436.0, 128.0, 300.0, 12.0, 8.0, "[root@host ~]#docker push", "LucidaConsole"),
        ]])
        markdown, _warnings = pdflayout.parse_pdf2xml(xml)
        self.assertIn(FENCE + "text\n[root@host ~]#docker login\n# 上传镜像\n"
                      "[root@host ~]#docker push\n" + FENCE, markdown)
        self.assertEqual([line for line in _outside_fences(markdown) if line.startswith("#")],
                         [])

    def test_wrapped_code_line_is_joined_back(self):
        """D1/D5：PDF 折行（上一行顶到右边距、下一行回到左边距）要接回一行。"""
        xml = _xml_fam([[
            (160.0, 67.0, 700.0, 23.0, 12.0, "下面是启动日志。", "MicrosoftYaHei"),
            (191.0, 67.0, 700.0, 23.0, 12.0, "日志行被 PDF 折成了两行。", "MicrosoftYaHei"),
            (222.0, 67.0, 700.0, 23.0, 12.0, "第三行正文用于固定字号。", "MicrosoftYaHei"),
            (400.0, 74.0, 600.0, 12.0, 8.0, "16:56:24.073 [main] INFO  Starting ", "LucidaConsole"),
            (418.0, 74.0, 300.0, 12.0, 8.0, "RuoYiApplication with PID 5276", "LucidaConsole"),
            (436.0, 74.0, 600.0, 12.0, 8.0, "16:56:24.078 [main] DEBUG Running ", "LucidaConsole"),
            (454.0, 74.0, 200.0, 12.0, 8.0, "Spring Boot v2.5.15", "LucidaConsole"),
        ]])
        markdown, _warnings = pdflayout.parse_pdf2xml(xml)
        self.assertIn("16:56:24.073 [main] INFO  Starting RuoYiApplication with PID 5276",
                      markdown)
        self.assertIn("16:56:24.078 [main] DEBUG Running Spring Boot v2.5.15", markdown)

    def test_wrapped_heading_is_joined_back(self):
        """折行标题：上一行顶到右边距、下一行同字号同左边界 → 合成一个标题。"""
        xml = _xml_fam([[
            (160.0, 67.0, 400.0, 23.0, 13.0, "正文第一行用于固定基准字号。", "MicrosoftYaHei"),
            (191.0, 67.0, 400.0, 23.0, 13.0, "正文第二行用于固定基准字号。", "MicrosoftYaHei"),
            (222.0, 67.0, 400.0, 23.0, 13.0, "正文第三行用于固定基准字号。", "MicrosoftYaHei"),
            (300.0, 113.0, 350.0, 24.0, 18.0,
             "2.3.4.1 范例：挂载配置文件到容器内，反向代理和前端合并一个容器，所有容器运",
             "MicrosoftYaHei"),
            (325.0, 113.0, 110.0, 24.0, 18.0, "行在不同主机", "MicrosoftYaHei"),
        ]])
        markdown, _warnings = pdflayout.parse_pdf2xml(xml)
        headings = [line for line in _outside_fences(markdown) if line.startswith("#")]
        self.assertEqual(len(headings), 1)
        self.assertTrue(headings[0].endswith("所有容器运行在不同主机"))

    def test_new_prompt_line_is_not_joined_to_previous_command(self):
        """折行合并不能把上一条命令与下一条命令（行首提示符）粘成一行。"""
        xml = _xml_fam([[
            (160.0, 67.0, 700.0, 23.0, 12.0, "下面是安装过程。", "MicrosoftYaHei"),
            (191.0, 67.0, 700.0, 23.0, 12.0, "每一行是一条独立命令。", "MicrosoftYaHei"),
            (222.0, 67.0, 700.0, 23.0, 12.0, "第三行正文用于固定字号。", "MicrosoftYaHei"),
            (400.0, 128.0, 600.0, 12.0, 8.0,
             "[root@host ~]#apt update && apt install -y mysql-server ", "LucidaConsole"),
            (418.0, 128.0, 500.0, 12.0, 8.0, "[root@host ~]#sed -i s/1/2/ mysql.cnf",
             "LucidaConsole"),
        ]])
        markdown, _warnings = pdflayout.parse_pdf2xml(xml)
        self.assertIn("[root@host ~]#apt update && apt install -y mysql-server\n"
                      "[root@host ~]#sed -i s/1/2/ mysql.cnf", markdown)

    def test_leading_hash_in_body_text_is_escaped(self):
        """正文行首的 # 不是标题，必须转义，否则 markdown 会把它当一级标题。"""
        xml = _xml_fam([[
            (160.0, 67.0, 700.0, 23.0, 12.0, "正文第一行用于固定基准字号。", "MicrosoftYaHei"),
            (191.0, 67.0, 700.0, 23.0, 12.0, "正文第二行用于固定基准字号。", "MicrosoftYaHei"),
            (222.0, 67.0, 700.0, 23.0, 12.0, "正文第三行用于固定基准字号。", "MicrosoftYaHei"),
            (400.0, 67.0, 700.0, 23.0, 12.0, "#这是正文里的井号", "MicrosoftYaHei"),
        ]])
        markdown, _warnings = pdflayout.parse_pdf2xml(xml)
        self.assertIn("\\#这是正文里的井号", markdown)
        self.assertEqual([line for line in _outside_fences(markdown) if line.startswith("#")],
                         [])


class FooterNumberTest(unittest.TestCase):
    """页脚区里的纯数字：独占一行才是页码，粘在正文行开头的要保留。"""

    def test_number_glued_to_body_line_in_footer_zone_is_kept(self):
        pages = [
            [(160.0, 67.0, 700.0, 23.0, 12.0, "第一页正文用于固定基准字号。", "MicrosoftYaHei"),
             (191.0, 67.0, 700.0, 23.0, 12.0, "第二行正文用于固定基准字号。", "MicrosoftYaHei")],
            [(1162.0, 128.0, 16.0, 12.0, 8.0, "16", "LucidaConsole"),
             (1162.0, 144.0, 405.0, 12.0, 8.0,
              ":56:28.630 [main] DEBUG c.r.s.m.S.selectConfigList", "LucidaConsole")],
        ]
        markdown, _warnings = pdflayout.parse_pdf2xml(_xml_fam(pages))
        self.assertIn("16:56:28.630 [main] DEBUG", markdown)

    def test_page_number_alone_on_footer_row_is_still_dropped(self):
        pages = []
        for number in range(1, 4):
            pages.append([
                (160.0, 67.0, 700.0, 23.0, 12.0,
                 "第 %d 页的正文用于固定基准字号。" % number, "MicrosoftYaHei"),
                (191.0, 67.0, 700.0, 23.0, 12.0, "正文第二行用于固定基准字号。", "MicrosoftYaHei"),
                (1200.0, 440.0, 16.0, 12.0, 12.0, "16", "MicrosoftYaHei"),
            ])
        markdown, _warnings = pdflayout.parse_pdf2xml(_xml_fam(pages))
        self.assertEqual([line for line in markdown.split("\n") if line.strip() == "16"], [])


class PageBoundaryCodeTest(unittest.TestCase):
    """分页处被拆成两块卡片的同一段代码要并成一个围栏；其它类型不并。"""

    def test_code_split_across_pages_becomes_one_fence(self):
        pages = [
            [
                (160.0, 67.0, 700.0, 23.0, 12.0, "第一页结尾是被截断的日志。", "MicrosoftYaHei"),
                (191.0, 67.0, 700.0, 23.0, 12.0, "第二行正文用于固定基准字号。", "MicrosoftYaHei"),
                (1000.0, 74.0, 600.0, 12.0, 8.0,
                 "16:56:28.630 [main] DEBUG ==>  Preparing: select config_id", "LucidaConsole"),
                (1018.0, 74.0, 600.0, 12.0, 8.0,
                 "16:56:28.634 [main] DEBUG ==> Parameters:", "LucidaConsole"),
            ],
            [
                (200.0, 74.0, 600.0, 12.0, 8.0,
                 "16:56:28.640 [main] DEBUG <==      Total: 1", "LucidaConsole"),
                (218.0, 74.0, 600.0, 12.0, 8.0, "16:56:28.700 [main] INFO  Ready",
                 "LucidaConsole"),
                (400.0, 67.0, 700.0, 23.0, 12.0, "第二页续接的正文说明。", "MicrosoftYaHei"),
                (431.0, 67.0, 700.0, 23.0, 12.0, "正文第二行用于固定基准字号。", "MicrosoftYaHei"),
            ],
        ]
        markdown, _warnings = pdflayout.parse_pdf2xml(_xml_fam(pages))
        body = ["16:56:28.630 [main] DEBUG ==>  Preparing: select config_id",
                "16:56:28.634 [main] DEBUG ==> Parameters:",
                "16:56:28.640 [main] DEBUG <==      Total: 1",
                "16:56:28.700 [main] INFO  Ready"]
        self.assertIn(FENCE + "text\n" + "\n".join(body) + "\n" + FENCE, markdown)
        self.assertEqual(markdown.count(FENCE + "text\n"), 1)
        self.assertNotIn(FENCE + "\n\n" + FENCE + "text", markdown)
        spans = _fence_spans(markdown)
        self.assertEqual(len(spans), 1)
        self.assertEqual(markdown.split("\n")[spans[0][0]:spans[0][1]], body)

    def test_code_then_heading_across_pages_stays_separate(self):
        pages = [
            [
                (160.0, 67.0, 700.0, 23.0, 12.0, "第一页正文用于固定基准字号。", "MicrosoftYaHei"),
                (191.0, 67.0, 700.0, 23.0, 12.0, "第二行正文用于固定基准字号。", "MicrosoftYaHei"),
                (1000.0, 74.0, 600.0, 12.0, 8.0, "16:56:28.630 [main] DEBUG 结束", "LucidaConsole"),
                (1018.0, 74.0, 600.0, 12.0, 8.0, "16:56:28.634 [main] DEBUG 收尾", "LucidaConsole"),
            ],
            [
                (200.0, 67.0, 300.0, 30.0, 18.0, "2.1 下一节的标题", "MicrosoftYaHei"),
                (400.0, 67.0, 700.0, 23.0, 12.0, "标题下的正文用于固定基准字号。", "MicrosoftYaHei"),
                (431.0, 67.0, 700.0, 23.0, 12.0, "正文第二行用于固定基准字号。", "MicrosoftYaHei"),
            ],
        ]
        markdown, _warnings = pdflayout.parse_pdf2xml(_xml_fam(pages))
        self.assertIn("## 2.1 下一节的标题", markdown)
        self.assertEqual(len(_fence_spans(markdown)), 1)
        spans = _fence_spans(markdown)
        self.assertNotIn("下一节的标题", markdown.split("\n")[spans[0][0]:spans[0][1]])
        self.assertEqual(markdown.split("\n")[spans[0][0]:spans[0][1]],
                         ["16:56:28.630 [main] DEBUG 结束",
                          "16:56:28.634 [main] DEBUG 收尾"])

    def test_paragraph_then_code_across_pages_stays_separate(self):
        pages = [
            [
                (160.0, 67.0, 700.0, 23.0, 12.0, "第一页正文用于固定基准字号。", "MicrosoftYaHei"),
                (900.0, 67.0, 700.0, 23.0, 12.0, "第一页末尾是正文段落而不是代码。", "MicrosoftYaHei"),
                (931.0, 67.0, 700.0, 23.0, 12.0, "段落折行继续说明下一页的内容。", "MicrosoftYaHei"),
            ],
            [
                (200.0, 74.0, 600.0, 12.0, 8.0, "16:56:28.630 [main] DEBUG ==>  Preparing:", "LucidaConsole"),
                (218.0, 74.0, 600.0, 12.0, 8.0, "16:56:28.634 [main] DEBUG ==> Parameters:", "LucidaConsole"),
                (400.0, 67.0, 700.0, 23.0, 12.0, "第二页代码之后的正文说明。", "MicrosoftYaHei"),
            ],
        ]
        markdown, _warnings = pdflayout.parse_pdf2xml(_xml_fam(pages))
        self.assertIn("第一页末尾是正文段落而不是代码。", markdown)
        spans = _fence_spans(markdown)
        self.assertEqual(len(spans), 1)
        self.assertEqual(markdown.split("\n")[spans[0][0]:spans[0][1]],
                         ["16:56:28.630 [main] DEBUG ==>  Preparing:",
                          "16:56:28.634 [main] DEBUG ==> Parameters:"])
        self.assertLess(markdown.index("第一页末尾是正文段落"),
                        markdown.index(FENCE + "text\n"))


if __name__ == "__main__":
    unittest.main()

class HeadingLevelTest(unittest.TestCase):
    """标题层级：编号深度优先，其次按本文标题字号排名。"""

    def test_numbered_heading_depth_wins(self):
        xml = _xml([[
            (60.0, 67.0, 400.0, 26.0, 16.0, "2.2.1.1 准备 DNS 名称解析"),
            _body(120.0, "正文用于固定基准字号，这一行要足够长才能成段。"),
            _body(146.0, "第二行同样字号，凑够两行便于识别段落。"),
        ]])
        markdown, _ = pdflayout.parse_pdf2xml(xml)
        self.assertIn("#### 2.2.1.1 准备 DNS 名称解析", markdown)

    def test_heading_sizes_rank_into_levels(self):
        xml = _xml([[
            (40.0, 67.0, 620.0, 34.0, 22.0, "一级标题"),
            _body(100.0, "正文用于固定基准字号，这一行要足够长才能成段。"),
            _body(126.0, "第二行同样字号，凑够两行便于识别段落。"),
            (180.0, 67.0, 520.0, 30.0, 18.0, "二级标题"),
            _body(240.0, "正文用于固定基准字号，这一行要足够长才能成段。"),
            _body(266.0, "第二行同样字号，凑够两行便于识别段落。"),
            (320.0, 67.0, 420.0, 26.0, 15.0, "三级标题"),
            _body(380.0, "正文用于固定基准字号，这一行要足够长才能成段。"),
            _body(406.0, "第二行同样字号，凑够两行便于识别段落。"),
        ]])
        markdown, _ = pdflayout.parse_pdf2xml(xml)
        self.assertIn("# 一级标题", markdown)
        self.assertIn("## 二级标题", markdown)
        self.assertIn("### 三级标题", markdown)

    def test_single_heading_size_falls_back_to_top_level(self):
        xml = _xml([[
            (60.0, 67.0, 400.0, 26.0, 16.0, "只有一个标题"),
            _body(120.0, "正文用于固定基准字号，这一行要足够长才能成段。"),
            _body(146.0, "第二行同样字号，凑够两行便于识别段落。"),
        ]])
        markdown, _ = pdflayout.parse_pdf2xml(xml)
        self.assertIn("# 只有一个标题", markdown)
