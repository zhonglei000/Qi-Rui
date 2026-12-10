"""S22：导出（md / html / 整库 zip）契约 §4.12。"""

import io
import os
import shutil
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import api, export, store  # noqa: E402

FENCE = chr(96) * 3


class ExportCase(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="kbv-export-")
        store.ensure_vault(self.root)
        self._index = mock.patch.dict(
            os.environ, {"KB_INDEX_PATH": os.path.join(self.root, "_index", "index.db")})
        self._index.start()
        self.entry_id = self.create()

    def tearDown(self):
        self._index.stop()
        shutil.rmtree(self.root, ignore_errors=True)

    def create(self, title="磁盘 inode 打满", body=None, type_="incident"):
        body = body or ("## 现象\n\n写入失败 <script>alert(1)</script>\n\n"
                        "## 证据链\n\n- 甲\n- 乙\n\n"
                        + FENCE + "bash\ndf -i\n" + FENCE + "\n\n"
                        "| 列 A | 列 B |\n| --- | --- |\n| 1 | 2 |\n")
        status, payload = api.create_entry(self.root, {"type": type_, "title": title,
                                                       "body": body})
        self.assertEqual(status, 201)
        return payload["id"]


class TestMarkdownExport(ExportCase):
    def test_md_matches_file_bytes(self):
        status, payload = api.entry_export(self.root, self.entry_id, "md")
        self.assertEqual(status, 200)
        with open(store.find_path(self.root, self.entry_id), "rb") as handle:
            self.assertEqual(payload["data"], handle.read())
        self.assertTrue(payload["data"].startswith(b"---"))
        self.assertEqual(payload["content_type"], "text/markdown; charset=utf-8")

    def test_unknown_entry_404(self):
        self.assertEqual(api.entry_export(self.root, "nope", "md")[0], 404)

    def test_bad_format_400(self):
        status, payload = api.entry_export(self.root, self.entry_id, "pdf")
        self.assertEqual(status, 400)
        self.assertEqual(payload["field"], "format")

    def test_chinese_filename_fallback(self):
        status, payload = api.entry_export(self.root, self.entry_id, "html")
        header = dict(payload["headers"])["Content-Disposition"]
        self.assertIn('filename="', header)
        self.assertIn("filename*=UTF-8''", header)
        self.assertIn("%E7%A3%81", header)

    def test_ascii_title_uses_id(self):
        entry_id = self.create(title="ascii only title")
        filename, fallback = export.export_name(entry_id, "ascii only title", "html")
        self.assertEqual(filename, entry_id + ".html")
        self.assertEqual(fallback, entry_id + ".html")


class TestHtmlExport(ExportCase):
    def test_html_has_structure_and_escapes_script(self):
        status, payload = api.entry_export(self.root, self.entry_id, "html")
        self.assertEqual(status, 200)
        page = payload["data"].decode("utf-8")
        self.assertIn("<h2>", page)
        self.assertIn("<table>", page)
        self.assertIn("<pre><code", page)
        self.assertIn("<ul>", page)
        self.assertNotIn("<script>alert(1)</script>", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertIn("<style>", page)
        self.assertNotIn("<link", page)

    def test_render_escapes_inline_html(self):
        rendered = export.render_markdown("正文 <b>粗</b> 与 <img src=x onerror=alert(1)>")
        self.assertNotIn("<b>", rendered)
        self.assertIn("&lt;b&gt;", rendered)
        self.assertIn("&lt;img", rendered)

    def test_javascript_link_is_neutralised(self):
        rendered = export.render_markdown("[点我](javascript:alert(1))")
        self.assertIn('href="#"', rendered)
        self.assertNotIn("javascript:", rendered)

    def test_code_fence_keeps_language(self):
        entry_id = self.create("代码块", FENCE + "python\nprint(1)\n" + FENCE + "\n")
        page = export.render_entry_page(*store.read_entry(store.find_path(self.root, entry_id)))
        self.assertIn('<code class="language-python">', page)
        self.assertIn("print(1)", page)


class TestArchive(ExportCase):
    def test_zip_contains_md_and_attachments_but_not_private_dirs(self):
        attach = os.path.join(self.root, "99-attachments", "2026", "11")
        os.makedirs(attach, exist_ok=True)
        with open(os.path.join(attach, "abc.png"), "wb") as handle:
            handle.write(b"PNGDATA")
        derived = os.path.join(self.root, "_derived", "digest")
        os.makedirs(derived, exist_ok=True)
        with open(os.path.join(derived, "x.md"), "w", encoding="utf-8") as handle:
            handle.write("---\nid: x\n---\n摘要\n")
        trashed = self.delete_entry()
        status, payload = api.export_archive(self.root)
        self.assertEqual(status, 200)
        names = zipfile.ZipFile(io.BytesIO(payload["data"])).namelist()
        self.assertTrue(any(name.endswith(".md") for name in names), names)
        self.assertIn("99-attachments/2026/11/abc.png", names)
        self.assertFalse(any(name.startswith("_derived/") for name in names), names)
        self.assertFalse(any(name.startswith("_trash/") for name in names), names)
        self.assertFalse(any(name.startswith("_templates/") for name in names), names)
        self.assertTrue(trashed.startswith("_trash/"))

    def test_archive_filename_shape(self):
        name = export.archive_name()
        self.assertTrue(name.startswith("kb-"))
        self.assertTrue(name.endswith(".zip"))
        self.assertEqual(len(name), len("kb-20260101-0000.zip"))

    def delete_entry(self):
        entry_id = self.create("待删条目")
        status, payload = api.delete_entry(self.root, entry_id)
        self.assertEqual(status, 200)
        return payload["trashed"]


if __name__ == "__main__":
    unittest.main()
