"""S4 测试：公众号提取 / HTML→Markdown / 图片本地化 / preview+save 接口。"""

import os
import re
import shutil
import sys
import tempfile
import time
import unittest
import urllib.request
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import wechat  # noqa: E402
from server import api, store  # noqa: E402
from wechat import extract, h2md, images  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "wechat")
TICK = chr(96)
FENCE = TICK * 3
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64
TAG_RE = re.compile(r"</?[a-zA-Z][^>]*>")
IMG_SRC = "https://mmbiz.qpic.cn/mmbiz_png/aaaabbbb/640?wx_fmt=png"


def fixture(name):
    with open(os.path.join(FIXTURES, name), "r", encoding="utf-8") as handle:
        return handle.read()


class VaultCase(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="kbv-wechat-")
        store.ensure_vault(self.root)
        # 重试逻辑里的 1.5s 休眠在单测里没有意义，统一打桩（真实间隔由常量保证）
        self._sleep = mock.patch("time.sleep", lambda *args: None)
        self._sleep.start()

    def tearDown(self):
        self._sleep.stop()
        shutil.rmtree(self.root, ignore_errors=True)

    def preview(self, payload, fetcher=None):
        fetcher = fetcher or (lambda url: PNG)
        with mock.patch("wechat.images.default_fetcher", fetcher):
            return wechat.preview(self.root, payload)


class TestExtract(unittest.TestCase):
    def test_full_page_fields(self):
        info = extract.extract(fixture("full.html"))
        self.assertEqual(info["title"], "ETCD 慢 fsync 排查手记")
        self.assertEqual(info["author"], "运维笔记本")
        self.assertEqual(info["published_at"], "2025-11-04")
        self.assertEqual(info["source"], "https://mp.weixin.qq.com/s/AbCdEfGhIjKlMn")
        self.assertIn("凌晨 03:12", info["content_html"])
        self.assertNotIn("var nickname", info["content_html"])
        self.assertEqual(info["warnings"], [])

    def test_fragment_has_no_title_or_time(self):
        warnings = []
        info = extract.extract(fixture("fragment.html"), warnings=warnings)
        self.assertEqual(info["title"], "")
        self.assertEqual(info["published_at"], "")
        self.assertTrue(any("标题" in w for w in warnings))
        self.assertTrue(any("发布时间" in w for w in warnings))

    def test_no_ct_time_warns(self):
        warnings = []
        info = extract.extract("<div id='js_content'><h1>只有标题</h1><p>正文若干</p></div>",
                               warnings=warnings)
        self.assertEqual(info["published_at"], "")
        self.assertEqual(info["title"], "只有标题")
        self.assertTrue(any("发布时间" in w for w in warnings))

    def test_no_content_raises(self):
        with self.assertRaises(extract.NoContent):
            extract.extract(fixture("nocontent.html"))

    def test_ct_uses_beijing_date(self):
        html = "<body><p>正文内容足够多</p></body><script>var ct = \"1762243200\";</script>"
        self.assertEqual(extract.extract(html)["published_at"], "2025-11-04")

    def test_check_url_whitelist(self):
        self.assertEqual(extract.check_url("https://mp.weixin.qq.com/s/abc"), "https://mp.weixin.qq.com/s/abc")
        for bad in ("http://127.0.0.1:8481/api/health", "http://localhost/x",
                    "ftp://mp.weixin.qq.com/x", "https://evil.example.com/x",
                    "https://mp.weixin.qq.com:8080/x", ""):
            with self.assertRaises(extract.FetchError):
                extract.check_url(bad)

    def test_kb_source_envelope(self):
        html = (
            '<h1 id="activity-name">书签标题</h1>'
            '<div id="js_name">运维笔记本</div>'
            '<div id="kb_source">  https://mp.weixin.qq.com/s/abc123xyz  </div>'
            '<script>var ct = "1698696000";</script>'
            '<div id="js_content"><p>正文若干，够长即可。</p></div>'
        )
        info = extract.extract(html)
        self.assertEqual(info["source"], "https://mp.weixin.qq.com/s/abc123xyz")
        self.assertEqual(info["title"], "书签标题")
        self.assertEqual(info["author"], "运维笔记本")
        self.assertEqual(len(info["published_at"]), 10)

    def test_kb_source_rejects_non_http(self):
        evil = (
            '<div id="kb_source">javascript:alert(1)</div>'
            '<div id="js_content"><p>正文若干，够长即可。</p></div>'
        )
        self.assertEqual(extract.extract(evil)["source"], "")
        evil_canonical = (
            '<link rel="canonical" href="javascript:alert(1)" />'
            '<div id="js_content"><p>正文若干，够长即可。</p></div>'
        )
        self.assertEqual(extract.extract(evil_canonical)["source"], "")
        # #kb_source 非法时回落到合法 canonical
        mixed = (
            '<div id="kb_source">data:text/html,<b>x</b></div>'
            '<link rel="canonical" href="https://mp.weixin.qq.com/s/ok" />'
            '<div id="js_content"><p>正文若干，够长即可。</p></div>'
        )
        self.assertEqual(extract.extract(mixed)["source"], "https://mp.weixin.qq.com/s/ok")

    def test_classify_page(self):
        ok = "<div id='js_content'>正文</div>"
        self.assertEqual(extract.classify_page(ok)[0], extract.PAGE_OK)
        self.assertEqual(extract.classify_page(ok)[1], "")

        kind, detail = extract.classify_page("<html><body>参数错误</body></html>", "", 200, 31768)
        self.assertEqual(kind, extract.PAGE_NOT_FOUND)
        self.assertIn("参数错误", detail)
        self.assertIn("31768", detail)

        kind, detail = extract.classify_page("<html>环境异常</html>", "", 200, 123)
        self.assertEqual(kind, extract.PAGE_CAPTCHA)
        self.assertIn("环境异常", detail)

        kind, _ = extract.classify_page("", "https://mp.weixin.qq.com/mp/wappoc_appmsgcaptcha?a=1")
        self.assertEqual(kind, extract.PAGE_CAPTCHA)

        kind, detail = extract.classify_page("<html><body>无关页面</body></html>", "", 200, 99)
        self.assertEqual(kind, extract.PAGE_OTHER)
        self.assertIn("HTTP 200", detail)
        self.assertIn("99", detail)
        self.assertIn("activity-name=0", detail)

    def test_looks_blocked(self):
        self.assertTrue(extract.looks_blocked("<html>环境异常，完成验证后即可继续访问</html>"))
        self.assertTrue(extract.looks_blocked("", "https://mp.weixin.qq.com/mp/wappoc_appmsgcaptcha?x=1"))
        self.assertFalse(extract.looks_blocked("<div id='js_content'>正常正文</div>"))


class TestH2md(unittest.TestCase):
    def test_full_page_markdown(self):
        info = extract.extract(fixture("full.html"))
        markdown, parts = h2md.html_to_markdown(info["content_html"])
        self.assertEqual(len(parts), 1)
        self.assertEqual(parts[0]["src"], IMG_SRC)  # data-src 优先，不是 data: 占位符
        self.assertIsNone(TAG_RE.search(markdown), markdown[:200])
        self.assertIn("## 现象", markdown)
        self.assertIn("### 证据", markdown)
        self.assertIn("**5xx 突增**", markdown)
        self.assertIn("*etcd*", markdown)
        self.assertIn(TICK + "etcdctl endpoint status" + TICK, markdown)
        self.assertIn(FENCE, markdown)
        self.assertIn("- fsync 99 分位 1.8s", markdown)
        self.assertIn("- 磁盘 util 100%", markdown)
        self.assertIn("  - 单盘 vda", markdown)
        self.assertIn("1. 确认 etcd 版本", markdown)
        self.assertIn("2. 执行 defrag", markdown)
        self.assertIn("> 结论：", markdown)
        self.assertIn("[etcd 官方文档](https://etcd.io/docs/)", markdown)
        self.assertIn("---", markdown)
        self.assertIn("![etcd 延迟图](IMGREF0)", markdown)
        self.assertIn("排查顺序如下：\n先看 etcd 指标", markdown)
        self.assertNotIn("style=", markdown)
        self.assertNotIn("class=", markdown)
        self.assertNotIn("&nbsp;", markdown)
        self.assertNotIn("\u00a0", markdown)
        self.assertIn("&amp;", markdown)  # 只解码一次
        self.assertIn("<3", markdown)
        self.assertNotIn("\n\n\n", markdown)

    def test_fragment_markdown(self):
        info = extract.extract(fixture("fragment.html"))
        markdown, parts = h2md.html_to_markdown(info["content_html"])
        self.assertEqual(parts, [])
        self.assertIsNone(TAG_RE.search(markdown), markdown)
        self.assertIn("### 磁盘告警处理", markdown)
        self.assertIn("先看 df -h**确认根因**，再*清理日志*。", markdown)
        self.assertIn("第一行\n第二行", markdown)

    def test_blank_lines_collapsed(self):
        markdown, _ = h2md.html_to_markdown("<p>a</p><div></div><section> </section><p>b</p>")
        self.assertEqual(markdown, "a\n\nb")


CAPTCHA_PAGE = "<html><body>环境异常，完成验证后即可继续访问</body></html>"
NOT_FOUND_PAGE = "<html><body><div class='weui-msg'>参数错误</div></body></html>"


class TestRetryAndProxy(VaultCase):
    """裁决 2/3：只有「验证码」「网络错误」重试 3 次；not_found 不重试；支持代理。"""

    def fake_sequence(self, pages):
        state = {"n": 0}

        def fake(url, max_bytes=None, referer=None, timeout=None):
            state["n"] += 1
            page = pages[min(state["n"], len(pages)) - 1]
            return (page.encode("utf-8"), "https://mp.weixin.qq.com/s/t",
                    "text/html; charset=utf-8")

        return fake, state

    def test_captcha_retries_three_times(self):
        fake, state = self.fake_sequence([CAPTCHA_PAGE])
        sleeps = []
        with mock.patch.object(extract, "fetch_bytes", side_effect=fake), \
                mock.patch("time.sleep", lambda delay: sleeps.append(delay)):
            status, body = wechat.preview(self.root, {"url": "https://mp.weixin.qq.com/s/t"})
        self.assertEqual(status, 422)
        self.assertEqual(body["error"], "抓取被微信拦截")
        self.assertEqual(state["n"], 3)
        self.assertEqual(sleeps, [1.5, 1.5])
        self.assertIn("共尝试 3 次", body["detail"])

    def test_not_found_is_not_retried(self):
        fake, state = self.fake_sequence([NOT_FOUND_PAGE])
        with mock.patch.object(extract, "fetch_bytes", side_effect=fake):
            status, body = wechat.preview(self.root, {"url": "https://mp.weixin.qq.com/s/t"})
        self.assertEqual(status, 422)
        self.assertEqual(body["error"], "文章不存在")
        self.assertEqual(state["n"], 1)  # 文章真没了，只尝试一次
        self.assertIn("共尝试 1 次", body["detail"])

    def test_captcha_then_success(self):
        article = '<div id="js_content"><h1>第二次就拿到了</h1><p>正文</p></div>'
        fake, state = self.fake_sequence([CAPTCHA_PAGE, article])
        with mock.patch.object(extract, "fetch_bytes", side_effect=fake):
            status, body = wechat.preview(self.root, {"url": "https://mp.weixin.qq.com/s/t"})
        self.assertEqual(status, 200, body)
        self.assertEqual(state["n"], 2)
        self.assertEqual(body["title"], "第二次就拿到了")

    def test_network_error_retries_three_times(self):
        calls = {"n": 0}

        def boom(*args, **kwargs):
            calls["n"] += 1
            raise extract.FetchError("抓取失败", "HTTP 503", extract.HINT)

        with mock.patch.object(extract, "fetch_bytes", side_effect=boom):
            status, body = wechat.preview(self.root, {"url": "https://mp.weixin.qq.com/s/t"})
        self.assertEqual(status, 422)
        self.assertEqual(calls["n"], 3)
        self.assertIn("503", body["detail"])
        self.assertIn("共尝试 3 次", body["detail"])

    def test_non_network_error_not_retried(self):
        calls = {"n": 0}

        def boom(*args, **kwargs):
            calls["n"] += 1
            raise extract.FetchError("域名不在白名单", "x", "y")

        with mock.patch.object(extract, "fetch_bytes", side_effect=boom):
            status, body = wechat.preview(self.root, {"url": "https://mp.weixin.qq.com/s/t"})
        self.assertEqual(status, 422)
        self.assertEqual(body["error"], "域名不在白名单")
        self.assertEqual(calls["n"], 1)

    def test_proxy_env_wiring(self):
        with mock.patch.dict("os.environ", {extract.PROXY_ENV: "http://127.0.0.1:17999"}):
            self.assertEqual(extract.proxy_url(), "http://127.0.0.1:17999")
            handlers = extract.build_opener().handlers
            proxies = [h for h in handlers if isinstance(h, urllib.request.ProxyHandler)
                       and getattr(h, "proxies", None)]
            self.assertTrue(proxies, handlers)
        with mock.patch.dict("os.environ", {extract.PROXY_ENV: ""}):
            self.assertEqual(extract.proxy_url(), "")
            handlers = extract.build_opener().handlers
            proxies = [h for h in handlers if isinstance(h, urllib.request.ProxyHandler)
                       and getattr(h, "proxies", None)]
            self.assertFalse(proxies)

    def test_display_proxy_hides_credentials(self):
        with mock.patch.dict("os.environ", {extract.PROXY_ENV: "http://user:pass@10.0.0.1:8080"}):
            shown = extract.display_proxy()
        self.assertEqual(shown, "http://10.0.0.1:8080")
        self.assertNotIn("user", shown)
        self.assertNotIn("pass", shown)

    def test_bad_proxy_gives_422_with_proxy_detail(self):
        with mock.patch.dict("os.environ", {extract.PROXY_ENV: "http://127.0.0.1:1"}):
            status, body = wechat.preview(self.root, {"url": "https://mp.weixin.qq.com/s/t"})
        self.assertEqual(status, 422)
        self.assertEqual(body["error"], "代理连接失败")
        self.assertIn("代理", body["detail"])
        self.assertIn("KB_WECHAT_PROXY", body["hint"])


class TestPreview(VaultCase):
    def test_preview_full_page(self):
        status, body = self.preview({"html": fixture("full.html")})
        self.assertEqual(status, 200)
        self.assertEqual(body["title"], "ETCD 慢 fsync 排查手记")
        self.assertEqual(body["author"], "运维笔记本")
        self.assertEqual(body["published_at"], "2025-11-04")
        self.assertIsNone(TAG_RE.search(body["markdown"]))
        self.assertEqual(body["images_total"], 1)
        self.assertEqual(body["images_localized"], 1)
        match = re.search(r"!\[etcd 延迟图\]\(([^)]+)\)", body["markdown"])
        self.assertIsNotNone(match)
        relative = match.group(1)
        self.assertTrue(relative.startswith("99-attachments/"), relative)
        self.assertTrue(os.path.isfile(os.path.join(self.root, *relative.split("/"))))
        self.assertNotIn("data:image", body["markdown"])
        self.assertNotIn("IMGREF", body["markdown"])
        self.assertEqual(body["warnings"], [])

    def test_preview_fragment_warns(self):
        status, body = self.preview({"html": fixture("fragment.html")})
        self.assertEqual(status, 200)
        self.assertEqual(body["title"], "")
        self.assertTrue(any("标题" in w for w in body["warnings"]))
        self.assertEqual(body["images_total"], 0)

    def test_preview_missing_body(self):
        status, body = self.preview({"html": fixture("nocontent.html")})
        self.assertEqual(status, 422)
        self.assertIn("hint", body)
        self.assertIn("detail", body)

    def test_preview_requires_input(self):
        status, body = self.preview({})
        self.assertEqual(status, 400)
        self.assertIn("hint", body)

    def test_preview_blocks_ssrf(self):
        status, body = wechat.preview(self.root, {"url": "http://127.0.0.1:8481/api/health"})
        self.assertEqual(status, 422)
        self.assertEqual(body["error"], "域名不在白名单")
        self.assertIn("hint", body)

    # ---- url 抓取失败的三类判定（全部离线 fixture，不碰外网）----

    def fake_fetch(self, page, final_url, ctype="text/html; charset=utf-8"):
        return (page.encode("utf-8"), final_url, ctype)

    def test_preview_url_article_not_found(self):
        fake = self.fake_fetch(
            "<html><body><div class='weui-msg'>参数错误</div></body></html>",
            "https://mp.weixin.qq.com/s/2cxkWrijN0l9w_zZJW3xCO",
        )
        with mock.patch.object(extract, "fetch_bytes", return_value=fake):
            status, body = wechat.preview(
                self.root, {"url": "https://mp.weixin.qq.com/s/2cxkWrijN0l9w_zZJW3xCO"})
        self.assertEqual(status, 422)
        self.assertEqual(body["error"], "文章不存在")
        self.assertIn("这篇文章打不开（可能已删除或链接失效）", body["detail"])
        self.assertIn("参数错误", body["detail"])
        self.assertIn("不是反爬拦截", body["hint"])

    def test_preview_url_captcha_blocked(self):
        fake = self.fake_fetch(
            "<html><body>环境异常，完成验证后即可继续访问</body></html>",
            "https://mp.weixin.qq.com/mp/wappoc_appmsgcaptcha?x=1",
        )
        with mock.patch.object(extract, "fetch_bytes", return_value=fake):
            status, body = wechat.preview(self.root, {"url": "https://mp.weixin.qq.com/s/abc"})
        self.assertEqual(status, 422)
        self.assertEqual(body["error"], "抓取被微信拦截")
        self.assertIn("复制正文", body["hint"])
        self.assertIn("wappoc_appmsgcaptcha", body["detail"])

    def test_preview_url_other_failure(self):
        fake = self.fake_fetch("<html><body>随便一个不是文章的页面</body></html>",
                               "https://mp.weixin.qq.com/s/abc")
        with mock.patch.object(extract, "fetch_bytes", return_value=fake):
            status, body = wechat.preview(self.root, {"url": "https://mp.weixin.qq.com/s/abc"})
        self.assertEqual(status, 422)
        self.assertEqual(body["error"], "抓取不到正文")
        self.assertIn("HTTP 200", body["detail"])
        self.assertIn("字节", body["detail"])
        self.assertIn("粘贴", body["hint"])

    def test_preview_url_oversize_article(self):
        error = extract.FetchError(
            "响应过大",
            "https://mp.weixin.qq.com/s/big 超过 3145728 字节上限（已读 3537448 字节，HTTP 200）",
            extract.HINT, final_url="https://mp.weixin.qq.com/s/big", status=200, size=3537448)
        with mock.patch.object(extract, "fetch_bytes", side_effect=error):
            status, body = wechat.preview(self.root, {"url": "https://mp.weixin.qq.com/s/big"})
        self.assertEqual(status, 422)
        self.assertEqual(body["error"], "响应过大")
        self.assertIn("3537448", body["detail"])
        self.assertIn("KB_WECHAT_MAX_HTML_BYTES", body["hint"])

    def test_preview_url_captcha_after_oversize_redirect(self):
        error = extract.FetchError(
            "响应过大", "已读 4000000 字节", extract.HINT,
            final_url="https://mp.weixin.qq.com/mp/wappoc_appmsgcaptcha?a=1",
            status=200, size=4000000)
        with mock.patch.object(extract, "fetch_bytes", side_effect=error):
            status, body = wechat.preview(self.root, {"url": "https://mp.weixin.qq.com/s/x"})
        self.assertEqual(status, 422)
        self.assertEqual(body["error"], "抓取被微信拦截")
        self.assertIn("wappoc_appmsgcaptcha", body["detail"])
        self.assertIn("复制正文", body["hint"])

    def test_max_html_bytes_env(self):
        self.assertEqual(extract.MAX_HTML_BYTES, 8 * 1024 * 1024)  # 裁决：默认 8MB
        self.assertEqual(extract.max_html_bytes(), extract.MAX_HTML_BYTES)
        with mock.patch.dict("os.environ", {extract.MAX_HTML_BYTES_ENV: "16777216"}):
            self.assertEqual(extract.max_html_bytes(), 16777216)
        with mock.patch.dict("os.environ", {extract.MAX_HTML_BYTES_ENV: "not-a-number"}):
            self.assertEqual(extract.max_html_bytes(), extract.MAX_HTML_BYTES)
        with mock.patch.dict("os.environ", {extract.MAX_HTML_BYTES_ENV: "-1"}):
            self.assertEqual(extract.max_html_bytes(), extract.MAX_HTML_BYTES)

    def test_preview_url_network_error_keeps_status(self):
        error = extract.FetchError("抓取失败", "HTTP 403", extract.HINT)
        with mock.patch.object(extract, "fetch_bytes", side_effect=error):
            status, body = wechat.preview(self.root, {"url": "https://mp.weixin.qq.com/s/abc"})
        self.assertEqual(status, 422)
        self.assertIn("403", body["detail"])
        self.assertIn("粘贴", body["hint"])

    def test_preview_image_download_failure_only_warns(self):
        def boom(url):
            raise extract.FetchError("抓取失败", "HTTP 403", "x")

        status, body = self.preview({"html": fixture("full.html")}, fetcher=boom)
        self.assertEqual(status, 200)
        self.assertEqual(body["images_localized"], 0)
        self.assertTrue(any("下载失败" in w for w in body["warnings"]))
        self.assertIn(IMG_SRC, body["markdown"])

    def test_preview_image_over_count_limit(self):
        images_html = "".join(
            "<p><img data-src='https://mmbiz.qpic.cn/mmbiz_png/i%d/640' /></p>" % index
            for index in range(41)
        )
        html = "<div id='js_content'><h2>多图</h2>%s</div>" % images_html
        status, body = self.preview({"html": html})
        self.assertEqual(status, 200)
        self.assertEqual(body["images_total"], 41)
        self.assertEqual(body["images_localized"], images.MAX_IMAGES)
        self.assertTrue(any("40 张图片上限" in w for w in body["warnings"]))

    def test_preview_image_total_bytes_limit(self):
        images_html = "".join(
            "<p><img data-src='https://mmbiz.qpic.cn/mmbiz_png/b%d/640' /></p>" % index
            for index in range(3)
        )
        html = "<div id='js_content'><p>x</p>%s</div>" % images_html
        big = b"\x89PNG\r\n\x1a\n" + b"0" * 200
        with mock.patch.object(images, "MAX_TOTAL_BYTES", 300):
            status, body = self.preview({"html": html}, fetcher=lambda url: big)
        self.assertEqual(status, 200)
        self.assertTrue(any("合计" in w for w in body["warnings"]))

    def test_preview_data_uri_image_warns(self):
        html = "<div id='js_content'><p>图</p><p><img src='data:image/svg+xml,abc' /></p></div>"
        status, body = self.preview({"html": html})
        self.assertEqual(status, 200)
        self.assertTrue(any("data:" in w for w in body["warnings"]))
        self.assertNotIn("data:image", body["markdown"])


class TestSave(VaultCase):
    def test_preview_and_save_strip_duplicate_title_h1(self):
        title = "JDK 21 容器 JVM GC 最佳实践"
        html = ("<h1 id='activity-name'>" + title + "</h1>"
                "<div id='js_name'>云原生实践录</div>"
                "<div id='js_content'><h1>" + title + "</h1>"
                "<p>正文第一段。</p></div>")
        status, body = self.preview({"html": html})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["title"], title)
        self.assertNotIn("# " + title, body["markdown"])
        self.assertTrue(body["markdown"].startswith("正文第一段"))

        status, saved = wechat.save(self.root, {"title": title,
                                                "markdown": body["markdown"]})
        self.assertEqual(status, 201)
        _, stored = store.read_entry(store.find_path(self.root, saved["id"]))
        self.assertNotIn("# " + title, stored)
        self.assertTrue(stored.startswith("正文第一段"))

    ARTICLE = {"title": "公众号文章：etcd 排查", "author": "运维笔记本",
               "published_at": "2025-11-04", "source": "https://mp.weixin.qq.com/s/AbC"}

    def test_save_and_read_back(self):
        status, body = wechat.save(self.root, dict(
            self.ARTICLE, markdown="# 标题\n\n正文 ![x](99-attachments/2026/11/a.png)\n"))
        self.assertEqual(status, 201)
        entry_id = body["id"]
        day = time.strftime("%Y-%m-%d")
        path = os.path.join(self.root, "50-guides", day[:4], day[5:7], entry_id + ".md")
        self.assertTrue(os.path.isfile(path), path)

        meta, markdown = store.read_entry(path)
        self.assertEqual(meta["id"], entry_id)
        self.assertEqual(meta["type"], "guide")
        self.assertEqual(meta["status"], "active")
        self.assertEqual(meta["source"], "https://mp.weixin.qq.com/s/AbC")
        self.assertEqual(meta["origin"], "wechat:运维笔记本")
        self.assertEqual(meta["systems"], [])
        self.assertEqual(meta["tags"], [])
        self.assertEqual(meta["published_at"], "2025-11-04")
        self.assertIn("正文", markdown)

        self.assertEqual(api.get_entry(self.root, entry_id)[0], 200)
        listing = api.entries(self.root, {"type": "guide"})[1]["entries"]
        self.assertEqual([entry["id"] for entry in listing], [entry_id])

    def test_save_without_author_uses_unknown_origin(self):
        status, body = wechat.save(self.root, {"title": "无作者", "markdown": "正文"})
        self.assertEqual(status, 201)
        meta, _ = store.read_entry(store.find_path(self.root, body["id"]))
        self.assertEqual(meta["origin"], "wechat:unknown")
        self.assertEqual(meta["source"], "")

    def test_save_missing_fields(self):
        status, body = wechat.save(self.root, {"markdown": "x"})
        self.assertEqual(status, 400)
        self.assertEqual(body["field"], "title")
        status, body = wechat.save(self.root, {"title": "t"})
        self.assertEqual(status, 400)
        self.assertEqual(body["field"], "markdown")

    def test_preview_then_save_end_to_end(self):
        status, preview = self.preview({"html": fixture("full.html")})
        self.assertEqual(status, 200)
        status, saved = wechat.save(self.root, {
            "title": preview["title"], "author": preview["author"],
            "published_at": preview["published_at"], "source": preview["source"],
            "markdown": preview["markdown"],
        })
        self.assertEqual(status, 201)
        status, got = api.get_entry(self.root, saved["id"])
        self.assertEqual(status, 200)
        self.assertEqual(got["meta"]["title"], "ETCD 慢 fsync 排查手记")
        self.assertIn("凌晨 03:12", got["body"])
        self.assertIn("99-attachments/", got["body"])
        self.assertEqual(got["meta"]["origin"], "wechat:运维笔记本")


if __name__ == "__main__":
    unittest.main()
