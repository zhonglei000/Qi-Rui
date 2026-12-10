"""本地文件导入 /api/import/file：md / txt / html / pdf / docx。"""

import io
import os
import shutil
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ingest import docs  # noqa: E402
from server import api, store  # noqa: E402

HAS_PDFTOTEXT = bool(shutil.which("pdftotext"))
SCANNED_HINT = "这是扫描版 PDF，没有文字层，请先转成文字版再导入"
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def make_pdf(pages):
    """手拼最小文字 PDF（未压缩内容流），每页一段 ASCII 文本。"""
    objs = []
    total = len(pages)
    font_id = 3 + total * 2
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    kids = b" ".join(b"%d 0 R" % (3 + index * 2) for index in range(total))
    objs.append(b"<< /Type /Pages /Kids [" + kids + b"] /Count %d >>" % total)
    for index, text in enumerate(pages):
        page_id = 3 + index * 2
        content_id = page_id + 1
        objs.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
                    b"/Resources << /Font << /F1 %d 0 R >> >> /Contents %d 0 R >>"
                    % (font_id, content_id))
        if text:
            stream = (b"BT /F1 12 Tf 72 760 Td (" + text.encode("latin-1")
                      + b") Tj ET")
        else:
            stream = b"BT /F1 12 Tf 72 760 Td () Tj ET"
        objs.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref_at = len(out)
    out += b"xref\n0 %d\n" % (len(objs) + 1)
    out += b"0000000000 65535 f \n"
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    out += (b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
            % (len(objs) + 1, xref_at))
    return bytes(out)


def _para(text, style="", numbered=False):
    props = ""
    if style or numbered:
        props = "<w:pPr>"
        if style:
            props += '<w:pStyle w:val="%s"/>' % style
        if numbered:
            props += '<w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr>'
        props += "</w:pPr>"
    return ('<w:p>%s<w:r><w:t xml:space="preserve">%s</w:t></w:r></w:p>'
            % (props, text))


def _table(rows):
    trs = ""
    for row in rows:
        trs += "<w:tr>" + "".join(
            '<w:tc><w:p><w:r><w:t>%s</w:t></w:r></w:p></w:tc>' % cell
            for cell in row) + "</w:tr>"
    return "<w:tbl>%s</w:tbl>" % trs


def make_docx(body_xml):
    xml = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           '<w:document xmlns:w="%s"><w:body>%s</w:body></w:document>'
           % (W_NS, body_xml))
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("word/document.xml", xml)
    return buffer.getvalue()


def vault_files(root):
    found = []
    for base, _dirs, names in os.walk(root):
        for name in names:
            found.append(os.path.relpath(os.path.join(base, name), root))
    return sorted(found)


class ImportCase(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="kbv-importfile-")
        store.ensure_vault(self.root)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def post(self, raw, name, save=True):
        return api.import_file(self.root, raw, name, save=save)


class TestMarkdown(ImportCase):
    def test_front_matter_stripped_but_title_kept(self):
        raw = ("---\ntitle: 导入测试\ntags: [kb, import]\n---\n\n# 正文标题\n\n正文段落。\n"
               ).encode("utf-8")
        status, body = self.post(raw, "前端设计.md")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["title"], "导入测试")
        self.assertEqual(body["kind"], "md")
        self.assertGreater(body["chars"], 0)
        self.assertIn("已剥离原文件的 front-matter（仅保留 title）", body["warnings"])
        saved = store.find_path(self.root, body["id"])
        self.assertTrue(saved)
        with open(saved, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("正文段落。", text)
        self.assertIn("正文标题", text)
        self.assertNotIn("tags: [kb, import]", text)
        self.assertTrue(text.startswith("---\n"))
        self.assertEqual(text.count("\n---\n"), 1)

    def test_plain_markdown_untouched_without_warnings(self):
        source = "# 标题\n\n第一段。\n\n- 甲\n- 乙\n"
        status, body = self.post(source.encode("utf-8"), "原文.md")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["warnings"], [])
        self.assertEqual(docs.convert(source.encode("utf-8"), "原文.md")["markdown"], source)

    def test_first_h1_when_no_front_matter(self):
        status, body = self.post("# 一级标题\n\n内容\n".encode("utf-8"), "a.md")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["title"], "一级标题")

    def test_filename_stem_fallback(self):
        status, body = self.post("没有标题的正文\n".encode("utf-8"), "笔记A.md")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["title"], "笔记A")

    def test_gbk_markdown_decodes(self):
        status, body = self.post("# 国标编码\n\n中文内容。\n".encode("gbk"), "gbk.md")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["title"], "国标编码")


class TestTxt(ImportCase):
    def test_txt_converts_through_text2md(self):
        status, body = self.post("部署步骤\n1. 准备跳板机\n2. 安装 etcd\n".encode("utf-8"),
                                 "步骤.txt")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["kind"], "txt")
        self.assertEqual(body["title"], "步骤")
        saved = store.find_path(self.root, body["id"])
        with open(saved, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("1. 准备跳板机", text)


class TestHtml(ImportCase):
    def test_title_and_body(self):
        raw = ('<html><head><title>网页标题</title></head><body><article>'
               '<p>网页正文。</p></article></body></html>').encode("utf-8")
        status, body = self.post(raw, "页面.html")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["kind"], "html")
        self.assertEqual(body["title"], "网页标题")
        saved = store.find_path(self.root, body["id"])
        with open(saved, encoding="utf-8") as handle:
            self.assertIn("网页正文。", handle.read())

    def test_image_count_goes_to_warnings(self):
        fake = {"title": "图文", "markdown": "正文", "images": 3, "chars": 2}
        with mock.patch("ingest.webpage.parse_html", return_value=fake):
            status, body = self.post(b"<html></html>", "图文.html", save=False)
        self.assertEqual(status, 200, body)
        self.assertTrue(any("3 张图片" in item for item in body["warnings"]), body["warnings"])

    def test_empty_html_is_422(self):
        status, body = self.post(b"<html><body>   </body></html>", "空.html")
        self.assertEqual(status, 422)
        self.assertEqual(body["error"], "解析失败")


class TestDocx(ImportCase):
    def test_headings_bullets_table(self):
        body_xml = "".join([
            _para("一级标题", style="Heading1"),
            _para("二级标题", style="Heading2"),
            _para("要点一", numbered=True),
            _para("普通段落"),
            _table([["列1", "列2"], ["甲", "乙"]]),
        ])
        status, body = self.post(make_docx(body_xml), "文档.docx")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["kind"], "docx")
        self.assertEqual(body["title"], "一级标题")
        converted = docs.convert(make_docx(body_xml), "文档.docx")
        self.assertIn("# 一级标题", converted["markdown"])
        saved = store.find_path(self.root, body["id"])
        with open(saved, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("## 二级标题", text)
        self.assertIn("- 要点一", text)
        self.assertIn("| 列1 | 列2 |", text)
        self.assertIn("| --- | --- |", text)
        self.assertIn("| 甲 | 乙 |", text)

    def test_bad_zip_is_422(self):
        status, body = self.post(b"not a zip at all", "坏.docx")
        self.assertEqual(status, 422)
        self.assertEqual(body["error"], "docx 解析失败")

    def test_missing_document_xml_is_422(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("word/styles.xml", "<x/>")
        status, body = self.post(buffer.getvalue(), "缺.xml.docx")
        self.assertEqual(status, 422)
        self.assertIn("document.xml", body["detail"])


@unittest.skipUnless(HAS_PDFTOTEXT, "需要 pdftotext")
class TestPdf(ImportCase):
    def test_pdftotext_extracts_and_postprocesses(self):
        raw = make_pdf(["Hello Page One, this page carries enough characters to count",
                        "Hello Page Two also carries enough characters here"])
        status, body = self.post(raw, "样例.pdf")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["kind"], "pdf")
        saved = store.find_path(self.root, body["id"])
        with open(saved, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("Hello Page One", text)
        self.assertIn("Hello Page Two", text)
        self.assertNotIn("\f", text)
        self.assertIn("PDF 版面按坐标重建，复杂分栏与图注可能仍不准确",
                      body["warnings"])

    def test_scanned_pdf_422(self):
        status, body = self.post(make_pdf([""]), "扫描.pdf")
        self.assertEqual(status, 422)
        self.assertEqual(body["error"], SCANNED_HINT)

    def test_not_a_pdf_422(self):
        status, body = self.post(b"hello not a pdf", "假的.pdf")
        self.assertEqual(status, 422)
        self.assertEqual(body["error"], "PDF 解析失败")


class TestPdfFallback(ImportCase):
    def test_fallback_when_pdftotext_missing(self):
        raw = make_pdf(["Fallback PDF text extraction works"])
        with mock.patch("ingest.docs.shutil.which", return_value=None):
            status, body = self.post(raw, "兜底.pdf", save=False)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["kind"], "pdf")
        self.assertIn("Fallback PDF text extraction works", body["sample"])

    def test_fallback_scanned_still_422(self):
        raw = make_pdf([""])
        with mock.patch("ingest.docs.shutil.which", return_value=None):
            status, body = self.post(raw, "兜底扫描.pdf")
        self.assertEqual(status, 422)
        self.assertEqual(body["error"], SCANNED_HINT)


class TestErrors(ImportCase):
    def test_missing_name_400(self):
        status, body = self.post(b"x", "")
        self.assertEqual(status, 400)
        self.assertEqual(body["error"], "缺少文件名")

    def test_empty_file_400(self):
        status, body = self.post(b"", "空.md")
        self.assertEqual(status, 400)
        self.assertEqual(body["error"], "空文件")

    def test_unsupported_extension_415(self):
        status, body = self.post(b"data", "程序.exe")
        self.assertEqual(status, 415)
        self.assertIn(".md", body["detail"])
        self.assertIn(".docx", body["detail"])

    def test_too_large_413(self):
        with mock.patch.object(api, "FILE_IMPORT_MAX_BYTES", 16), \
             mock.patch.object(api, "FILE_IMPORT_MAX_LABEL", "16MB"):
            status, body = self.post(b"x" * 17, "大.md")
        self.assertEqual(status, 413)
        self.assertEqual(body["error"], "文件过大")
        self.assertEqual(body["detail"], "上限 16MB")

    def test_max_bytes_is_70mb(self):
        self.assertEqual(api.FILE_IMPORT_MAX_BYTES, 70 * 1024 * 1024)

    def test_kind_whitelist_is_exact(self):
        self.assertEqual(docs.kind_of("A.MD"), "md")
        self.assertEqual(docs.kind_of("a.htm"), "html")
        self.assertEqual(docs.kind_of("a.pdf"), "pdf")
        self.assertEqual(docs.kind_of("a.markdown"), "")


class TestDryRun(ImportCase):
    def test_dry_run_does_not_touch_vault(self):
        before = vault_files(self.root)
        status, body = self.post("# 只预览\n\n正文\n".encode("utf-8"), "预览.md", save=False)
        self.assertEqual(status, 200, body)
        self.assertTrue(body["ok"])
        self.assertEqual(body["kind"], "md")
        self.assertIn("sample", body)
        self.assertNotIn("id", body)
        self.assertIn("正文", body["sample"])
        self.assertEqual(vault_files(self.root), before)

    def test_sample_is_capped_at_4000(self):
        raw = ("# 长文\n\n" + "正文内容。" * 2000 + "\n").encode("utf-8")
        status, body = self.post(raw, "长.md", save=False)
        self.assertEqual(status, 200, body)
        self.assertLessEqual(len(body["sample"]), 4000)


if __name__ == "__main__":
    unittest.main()
