"""S4 附件只读路由（契约 §4.3）测试：GET /a/99-attachments/..."""

import os
import shutil
import sys
import tempfile
import unittest
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import api, store  # noqa: E402

JPEG = b"\xff\xd8\xff\xe0" + b"JFIF" + bytes(range(64)) + b"\xff\xd9"


def resolve(root, raw_path):
    """模拟 Handler：先 URL 解码（与 main.py 的 _route 一致），再解析。"""
    return api.resolve_asset(root, urllib.parse.unquote(raw_path))


class AssetCase(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="kbv-assets-")
        store.ensure_vault(self.root)
        self.attach = os.path.join(self.root, "99-attachments", "2026", "11")
        os.makedirs(self.attach, exist_ok=True)
        self.jpg = os.path.join(self.attach, "0123456789abcdef0123456789abcdef.jpg")
        with open(self.jpg, "wb") as handle:
            handle.write(JPEG)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)


class TestAssetServe(AssetCase):
    def test_serves_jpeg(self):
        status, payload = resolve(self.root, "/a/99-attachments/2026/11/0123456789abcdef0123456789abcdef.jpg")
        self.assertEqual(status, 200)
        self.assertEqual(payload["content_type"], "image/jpeg")
        self.assertEqual(payload["size"], len(JPEG))
        self.assertEqual(os.path.realpath(payload["path"]), os.path.realpath(self.jpg))
        with open(payload["path"], "rb") as handle:
            self.assertEqual(handle.read(), JPEG)

    def test_all_whitelisted_extensions(self):
        for ext, ctype in (("png", "image/png"), ("jpeg", "image/jpeg"),
                           ("webp", "image/webp"), ("gif", "image/gif")):
            name = "abc.%s" % ext
            with open(os.path.join(self.attach, name), "wb") as handle:
                handle.write(b"x" * 8)
            status, payload = resolve(self.root, "/a/99-attachments/2026/11/" + name)
            self.assertEqual(status, 200, name)
            self.assertEqual(payload["content_type"], ctype, name)

    def test_traversal_dotdot_is_403(self):
        for raw in ("/a/99-attachments/../../etc/passwd",
                    "/a/99-attachments/../../../etc/passwd",
                    "/a/../server/main.py"):
            status, payload = resolve(self.root, raw)
            self.assertEqual(status, 403, raw)
            self.assertEqual(payload["error"], "路径不被允许")

    def test_url_encoded_traversal_is_403(self):
        for raw in ("/a/..%2f..%2fetc%2fpasswd",
                    "/a/%2e%2e/%2e%2e/etc/passwd",
                    "/a/99-attachments/%2e%2e%2f%2e%2e%2fetc%2fpasswd.png"):
            status, payload = resolve(self.root, raw)
            self.assertEqual(status, 403, raw)
            self.assertEqual(payload["error"], "路径不被允许")

    def test_outside_attachment_subtree_is_403(self):
        store.write_entry(self.root, "2026-11-04-x",
                          {"id": "2026-11-04-x", "type": "incident", "title": "t",
                           "date": "2026-11-04", "updated": "2026-11-04"}, "body")
        for raw in ("/a/10-incidents/2026/11/2026-11-04-x.md",
                    "/a/99-attachments/../../CONTRACT.md",
                    "/a//etc/passwd",
                    "/a/99-attachments",
                    "/a/"):
            status, payload = resolve(self.root, raw)
            self.assertEqual(status, 403, raw)

    def test_extension_whitelist_rejects_html(self):
        evil = os.path.join(self.attach, "evil.html")
        with open(evil, "w", encoding="utf-8") as handle:
            handle.write("<script>alert(1)</script>")
        status, payload = resolve(self.root, "/a/99-attachments/2026/11/evil.html")
        self.assertEqual(status, 403)
        self.assertIn("扩展名不在白名单", payload["detail"])

    def test_missing_file_is_404(self):
        status, payload = resolve(self.root, "/a/99-attachments/2026/11/nope.png")
        self.assertEqual(status, 404)
        self.assertEqual(payload["error"], "附件不存在")

    def test_symlink_escape_is_403(self):
        secret = os.path.join(self.root, "secret.png")
        with open(secret, "wb") as handle:
            handle.write(b"secret")
        link = os.path.join(self.attach, "link.png")
        if not hasattr(os, "symlink"):
            self.skipTest("平台不支持符号链接")
        try:
            os.symlink(secret, link)
        except (OSError, NotImplementedError):
            self.skipTest("无法创建符号链接")
        status, payload = resolve(self.root, "/a/99-attachments/2026/11/link.png")
        self.assertEqual(status, 403)

    def test_non_asset_prefix_is_403(self):
        status, payload = api.resolve_asset(self.root, "/99-attachments/2026/11/x.jpg")
        self.assertEqual(status, 403)
        self.assertEqual(payload["error"], "路径不被允许")

    def test_nul_byte_rejected(self):
        status, payload = api.resolve_asset(self.root, "/a/99-attachments/2026/11/a\x00.jpg")
        self.assertEqual(status, 403)


if __name__ == "__main__":
    unittest.main()
