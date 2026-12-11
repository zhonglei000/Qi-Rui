"""S6 测试：一键入库 /api/wechat/ingest 与书签信息接口（契约 §4.4）。"""

import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import api, store  # noqa: E402
from wechat import ingest  # noqa: E402

TOKEN = "s3cr3t-token-for-tests"
ENVELOPE = (
    '<h1 id="activity-name">书签入库标题</h1>'
    '<div id="js_name">运维笔记本</div>'
    '<div id="kb_source">https://mp.weixin.qq.com/s/ingest-test</div>'
    '<script>var ct = "1698696000";</script>'
    '<div id="js_content"><h2>现象</h2><p>正文内容.</p></div>'
)
NO_BODY_HTML = "<html><head><style>.a{color:red}</style></head><body>   </body></html>"


class IngestCase(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="kbv-ingest-")
        store.ensure_vault(self.root)
        self.token_file = os.path.join(self.root, "ingest.token")
        with open(self.token_file, "w", encoding="utf-8") as handle:
            handle.write(TOKEN + "\n")
        self.env = mock.patch.dict(os.environ, {
            ingest.TOKEN_ENV: TOKEN,
            ingest.TOKEN_FILE_ENV: self.token_file,
        })
        self.env.start()

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(self.root, ignore_errors=True)

    def post(self, payload, token=TOKEN, ctype="application/json"):
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {"X-KB-Token": token} if token else {}
        return ingest.handle(self.root, raw, ctype, headers)


class TestToken(IngestCase):
    def test_missing_token_is_401(self):
        status, body = self.post({"html": ENVELOPE}, token=None)
        self.assertEqual(status, 401)
        self.assertEqual(body["error"], "token 无效")

    def test_wrong_token_is_401(self):
        status, body = self.post({"html": ENVELOPE}, token="wrong-token")
        self.assertEqual(status, 401)
        self.assertEqual(body["error"], "token 无效")
        self.assertNotIn("wrong-token", json.dumps(body, ensure_ascii=False))
        self.assertNotIn(TOKEN, json.dumps(body, ensure_ascii=False))

    def test_unconfigured_token_is_503(self):
        with mock.patch.dict(os.environ, {ingest.TOKEN_ENV: "",
                                          ingest.TOKEN_FILE_ENV: "/tmp/kb-no-such-token-file"}):
            self.assertEqual(ingest.configured_token(), "")
            status, body = self.post({"html": ENVELOPE})
        self.assertEqual(status, 503)
        self.assertEqual(body["error"], "未配置 ingest token")
        self.assertNotIn(TOKEN, json.dumps(body, ensure_ascii=False))

    def test_token_read_from_file(self):
        with mock.patch.dict(os.environ, {ingest.TOKEN_ENV: ""}):
            self.assertEqual(ingest.configured_token(), TOKEN)
            status, body = self.post({"html": ENVELOPE})
        self.assertEqual(status, 201, body)

    def test_env_token_wins_over_file(self):
        with open(self.token_file, "w", encoding="utf-8") as handle:
            handle.write("from-file\n")
        with mock.patch.dict(os.environ, {ingest.TOKEN_ENV: "from-env"}):
            self.assertEqual(ingest.configured_token(), "from-env")
            self.assertEqual(self.post({"html": ENVELOPE}, token="from-env")[0], 201)
            self.assertEqual(self.post({"html": ENVELOPE}, token="from-file")[0], 401)


class TestIngest(IngestCase):
    def test_body_over_2mb_is_413(self):
        status, body = ingest.handle(self.root, b"{}", "application/json",
                                     {"X-KB-Token": TOKEN},
                                     raw_size=ingest.MAX_BODY_BYTES + 1)
        self.assertEqual(status, 413)
        self.assertEqual(body["error"], "请求体过大")
        self.assertIn("2MB", body["detail"])

    def test_envelope_saved_as_guide(self):
        status, body = self.post({"html": ENVELOPE})
        self.assertEqual(status, 201, body)
        self.assertTrue(body["ok"])
        self.assertEqual(body["title"], "书签入库标题")
        self.assertIn("images_localized", body)
        entry_id = body["id"]
        day = time.strftime("%Y-%m-%d")
        path = os.path.join(self.root, "50-guides", day[:4], day[5:7], entry_id + ".md")
        self.assertTrue(os.path.isfile(path), path)
        meta, markdown = store.read_entry(path)
        self.assertEqual(meta["type"], "guide")
        self.assertEqual(meta["status"], "active")
        self.assertEqual(meta["source"], "https://mp.weixin.qq.com/s/ingest-test")
        self.assertEqual(meta["origin"], "wechat:运维笔记本")
        self.assertIn("正文内容", markdown)
        self.assertEqual(api.get_entry(self.root, entry_id)[0], 200)
        self.assertEqual([e["id"] for e in api.entries(self.root, {"type": "guide"})[1]["entries"]],
                         [entry_id])

    def test_html_content_type_body(self):
        status, body = ingest.handle(self.root, ENVELOPE.encode("utf-8"), "text/html; charset=utf-8",
                                     {"X-KB-Token": TOKEN})
        self.assertEqual(status, 201, body)

    def test_unsupported_content_type_is_415(self):
        status, body = ingest.handle(self.root, b"{}", "text/plain", {"X-KB-Token": TOKEN})
        self.assertEqual(status, 415)
        self.assertEqual(body["error"], "不支持的 Content-Type")

    def test_bad_json_is_400(self):
        status, body = ingest.handle(self.root, b"{not json", "application/json",
                                     {"X-KB-Token": TOKEN})
        self.assertEqual(status, 400)
        self.assertEqual(body["error"], "请求体不是合法 JSON")

    def test_missing_params_is_400(self):
        status, body = self.post({"title": "只有标题"})
        self.assertEqual(status, 400)
        self.assertEqual(body["error"], "缺少参数")

    def test_extract_failure_passes_through_422(self):
        status, body = self.post({"html": NO_BODY_HTML})
        self.assertEqual(status, 422)
        self.assertIn("hint", body)
        self.assertNotIn("token", json.dumps(body, ensure_ascii=False).lower())

    def test_title_fallback_when_no_title(self):
        envelope = ('<div id="js_content"><p>只有正文，没有标题</p></div>')
        status, body = self.post({"html": envelope})
        self.assertEqual(status, 201, body)
        self.assertEqual(body["title"], ingest.DEFAULT_TITLE)


class TestCors(IngestCase):
    def test_cors_headers_constant(self):
        self.assertEqual(api.INGEST_CORS_ORIGIN, "https://mp.weixin.qq.com")
        self.assertEqual(api.INGEST_CORS_ORIGIN, ingest.ALLOWED_ORIGIN)
        headers = dict(api.INGEST_CORS_HEADERS)
        self.assertEqual(headers["Access-Control-Allow-Origin"], "https://mp.weixin.qq.com")
        self.assertEqual(headers["Vary"], "Origin")


class TestBookmarkletInfo(IngestCase):
    def test_via_proxy_returns_base_url_and_token(self):
        status, body = ingest.bookmarklet_info({
            "Host": "47.108.171.0:8443", "X-Forwarded-Proto": "https",
        })
        self.assertEqual(status, 200)
        self.assertEqual(body["base_url"], "https://47.108.171.0:8443")
        self.assertEqual(body["token"], TOKEN)

    def test_self_authenticated_by_token(self):
        status, body = ingest.bookmarklet_info({"Host": "kb.local", "X-KB-Token": TOKEN})
        self.assertEqual(status, 200)
        self.assertEqual(body["base_url"], "https://kb.local")

    def test_http_proto_passthrough(self):
        status, body = ingest.bookmarklet_info({"Host": "kb.local", "X-Forwarded-Proto": "http"})
        self.assertEqual(body["base_url"], "http://kb.local")

    def test_without_proxy_or_token_is_401(self):
        status, body = ingest.bookmarklet_info({"Host": "kb.local"})
        self.assertEqual(status, 401)
        self.assertNotIn(TOKEN, json.dumps(body, ensure_ascii=False))

    def test_unconfigured_is_200_and_not_configured(self):
        """U-27：未配置 token 不再是 503（页面每次加载都调，红条噪音）。"""
        with mock.patch.dict(os.environ, {ingest.TOKEN_ENV: "",
                                          ingest.TOKEN_FILE_ENV: "/tmp/kb-no-such-token-file"}):
            status, body = ingest.bookmarklet_info({"Host": "kb.local", "X-Forwarded-Proto": "https"})
        self.assertEqual(status, 200, body)
        self.assertIs(body["configured"], False)
        self.assertEqual(body["reason"], "未配置 ingest token")
        self.assertTrue(body["hint"])


if __name__ == "__main__":
    unittest.main()
