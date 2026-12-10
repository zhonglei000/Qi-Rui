"""PDF 原版页面：渲染追加、页数/体积限额、软失败，以及 import_file 接线。"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ingest import pdfpages  # noqa: E402
from server import api, store  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 32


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


def _write_pages(cmd, count, payload, pad=1):
    outroot = cmd[-1]
    limit = int(cmd[cmd.index("-l") + 1])
    for index in range(1, min(count, limit) + 1):
        with open("%s-%0*d.png" % (outroot, pad, index), "wb") as handle:
            handle.write(payload + b"page%d" % index)


class PageCase(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="kbv-pdfpages-")
        store.ensure_vault(self.root)
        self.addCleanup(shutil.rmtree, self.root, True)
        self.calls = []

    def patch_binary(self, found="/usr/bin/pdftoppm"):
        patcher = mock.patch("ingest.pdfpages.shutil.which", return_value=found)
        patcher.start()
        self.addCleanup(patcher.stop)

    def patch_run(self, runner):
        patcher = mock.patch("ingest.pdfpages.subprocess.run", side_effect=runner)
        patcher.start()
        self.addCleanup(patcher.stop)

    def render(self, count=2, payload=PNG, pad=1, code=0, stderr=b""):
        def runner(cmd, **_kwargs):
            self.calls.append(cmd)
            _write_pages(cmd, count, payload, pad)
            return subprocess.CompletedProcess(cmd, code, b"", stderr)
        self.patch_binary()
        self.patch_run(runner)

    def attachments(self):
        found = []
        for base, _dirs, names in os.walk(self.root):
            for name in names:
                rel = os.path.relpath(os.path.join(base, name), self.root)
                if rel.startswith("99-attachments/"):
                    found.append(rel)
        return sorted(found)


class AppendTest(PageCase):
    def test_appends_section_and_saves_pages(self):
        original = "# 标题\n\n正文。\n"
        self.render(2, pad=1)
        markdown, warnings = pdfpages.append_original_pages(
            self.root, make_pdf(["one", "two"]), original)

        self.assertTrue(markdown.startswith(original))
        self.assertIn("## 原版页面（PDF 逐页，共 2 页）", markdown)
        self.assertIn(pdfpages.SECTION_TIP, markdown)
        self.assertEqual(markdown.count("![第 "), 2)
        self.assertIn("![第 1 页](99-attachments/", markdown)
        self.assertIn("![第 2 页](99-attachments/", markdown)
        self.assertNotIn("](/a/", markdown)
        self.assertEqual(warnings, ["原版页面：共 2 页"])

        self.assertEqual(len(self.calls), 1)
        cmd = self.calls[0]
        self.assertEqual(cmd[cmd.index("-r") + 1], "100")
        self.assertEqual(cmd[cmd.index("-l") + 1], "2")
        self.assertIn("/proc/self/fd/", cmd[-2])
        self.assertEqual(len(self.attachments()), 2)
        for rel in self.attachments():
            self.assertRegex(rel, r"^99-attachments/\d{4}/\d{2}/[0-9a-f]{32}\.png$")

    def test_page_numbers_sorted_when_unpadded(self):
        self.render(12, pad=1)
        markdown, _warnings = pdfpages.append_original_pages(
            self.root, make_pdf(["p"] * 12), "# T\n")
        first = markdown.index("![第 1 页]")
        last = markdown.index("![第 12 页]")
        self.assertLess(first, last)

    def test_page_limit_truncates_with_warning(self):
        self.render(250)
        markdown, warnings = pdfpages.append_original_pages(
            self.root, make_pdf([""] * 250), "# T\n")

        self.assertEqual(self.calls[0][self.calls[0].index("-l") + 1], "200")
        self.assertIn("## 原版页面（PDF 逐页，共 200 页）", markdown)
        self.assertEqual(markdown.count("![第 "), 200)
        self.assertIn("PDF 共 250 页，原版页面只保留前 200 页", warnings)
        self.assertEqual(warnings[0], "原版页面：共 200 页")

    def test_unknown_page_count_at_limit_warns(self):
        self.render(3)
        with mock.patch("ingest.pdfpages._page_count", return_value=0):
            _markdown, warnings = pdfpages.append_original_pages(
                self.root, make_pdf(["one"]), "# T\n", max_pages=3)

        self.assertEqual(warnings, ["原版页面：共 3 页",
                                    "无法确定总页数，原版页面只保留了前 3 页"])
        self.assertNotIn("PDF 共", " ".join(warnings))

    def test_unknown_page_count_below_limit_does_not_warn(self):
        self.render(2)
        with mock.patch("ingest.pdfpages._page_count", return_value=0):
            _markdown, warnings = pdfpages.append_original_pages(
                self.root, make_pdf(["one"]), "# T\n", max_pages=3)

        self.assertEqual(warnings, ["原版页面：共 2 页"])

    def test_oversize_falls_back_to_low_dpi_once(self):
        payloads = {100: b"\x89PNG\r\n\x1a\n" + b"a" * 400, 72: PNG}

        def runner(cmd, **_kwargs):
            self.calls.append(cmd)
            dpi = int(cmd[cmd.index("-r") + 1])
            _write_pages(cmd, 2, payloads[dpi])
            return subprocess.CompletedProcess(cmd, 0, b"", b"")

        self.patch_binary()
        self.patch_run(runner)
        with mock.patch.object(pdfpages, "MAX_BYTES", 600):
            markdown, warnings = pdfpages.append_original_pages(
                self.root, make_pdf(["one", "two"]), "# T\n")

        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.calls[1][self.calls[1].index("-r") + 1], "72")
        self.assertEqual(warnings, ["原版页面：共 2 页",
                                    "原版页面体积较大，已按 72 dpi 渲染"])
        self.assertEqual(markdown.count("![第 "), 2)
        stored = []
        for rel in self.attachments():
            with open(os.path.join(self.root, *rel.split("/")), "rb") as handle:
                stored.append(handle.read())
        self.assertEqual(sorted(stored), sorted([PNG + b"page1", PNG + b"page2"]))

    def test_still_oversize_keeps_pages_with_warning(self):
        def runner(cmd, **_kwargs):
            self.calls.append(cmd)
            _write_pages(cmd, 2, PNG + b"b" * 200)
            return subprocess.CompletedProcess(cmd, 0, b"", b"")

        self.patch_binary()
        self.patch_run(runner)
        with mock.patch.object(pdfpages, "MAX_BYTES", 10):
            markdown, warnings = pdfpages.append_original_pages(
                self.root, make_pdf(["one", "two"]), "# T\n")

        self.assertEqual(len(self.calls), 2)
        self.assertEqual(len(warnings), 3)
        self.assertTrue(warnings[2].startswith("原版页面体积较大（"))
        self.assertTrue(warnings[2].endswith(" MB）"))
        self.assertEqual(markdown.count("![第 "), 2)
        self.assertEqual(len(self.attachments()), 2)


class SoftFailTest(PageCase):
    def test_missing_pdftoppm_keeps_markdown(self):
        original = "# T\n\n正文\n"
        self.patch_binary(found=None)
        markdown, warnings = pdfpages.append_original_pages(
            self.root, make_pdf(["one"]), original)
        self.assertEqual(markdown, original)
        self.assertEqual(len(warnings), 1)
        self.assertTrue(warnings[0].startswith("原版页面未生成："))
        self.assertIn("pdftoppm", warnings[0])

    def test_nonzero_returncode_keeps_markdown(self):
        original = "# T\n"
        self.render(1, code=1, stderr=b"Syntax Error: broken")
        markdown, warnings = pdfpages.append_original_pages(
            self.root, make_pdf(["one"]), original)
        self.assertEqual(markdown, original)
        self.assertIn("Syntax Error: broken", warnings[0])

    def test_timeout_keeps_markdown(self):
        original = "# T\n"
        self.patch_binary()
        expired = subprocess.TimeoutExpired("pdftoppm", 1)
        self.patch_run(mock.Mock(side_effect=expired))
        markdown, warnings = pdfpages.append_original_pages(
            self.root, make_pdf(["one"]), original)
        self.assertEqual(markdown, original)
        self.assertIn("超时", warnings[0])

    def test_zero_pages_rendered_keeps_markdown(self):
        original = "# T\n"

        def runner(cmd, **_kwargs):
            self.calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, b"", b"")

        self.patch_binary()
        self.patch_run(runner)
        markdown, warnings = pdfpages.append_original_pages(
            self.root, make_pdf(["one"]), original)
        self.assertEqual(markdown, original)
        self.assertEqual(len(warnings), 1)
        self.assertTrue(warnings[0].startswith("原版页面未生成："))


class ApiTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="kbv-pdfpages-api-")
        store.ensure_vault(self.root)
        self.addCleanup(shutil.rmtree, self.root, True)

    def payload(self):
        return {"title": "PDF", "markdown": "# T\n", "chars": 2,
                "kind": "pdf", "warnings": ["原有告警"]}

    def test_dry_run_skips_rendering(self):
        with mock.patch("ingest.docs.convert", return_value=self.payload()), \
             mock.patch.object(pdfpages, "append_original_pages") as fake:
            status, body = api.import_file(self.root, b"%PDF-1.4", "x.pdf", save=False)
        self.assertEqual(status, 200, body)
        fake.assert_not_called()
        self.assertEqual(body["warnings"], ["原有告警"])

    def test_saved_pdf_merges_render_warnings_after_existing(self):
        with mock.patch("ingest.docs.convert", return_value=self.payload()), \
             mock.patch.object(pdfpages, "append_original_pages",
                               return_value=("# T\n\n尾节", ["原版页面：共 1 页"])) as fake, \
             mock.patch("wechat.save", return_value=(201, {"id": "abc123"})):
            status, body = api.import_file(self.root, b"%PDF-1.4", "x.pdf")

        self.assertEqual(status, 200, body)
        fake.assert_called_once()
        self.assertEqual(fake.call_args[0][0], self.root)
        self.assertEqual(body["warnings"], ["原有告警", "原版页面：共 1 页"])
        self.assertEqual(body["chars"], 2)
        self.assertEqual(body["id"], "abc123")

    def test_non_pdf_save_skips_rendering(self):
        payload = self.payload()
        payload["kind"] = "md"
        with mock.patch("ingest.docs.convert", return_value=payload), \
             mock.patch.object(pdfpages, "append_original_pages") as fake, \
             mock.patch("wechat.save", return_value=(201, {"id": "abc123"})):
            status, _body = api.import_file(self.root, b"# T", "x.md")
        self.assertEqual(status, 200)
        fake.assert_not_called()
