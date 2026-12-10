"""公众号文章导入：preview（解析预览）/ save（存为 guide）。契约 §4.2。"""

import os
import re
import time

from . import extract, h2md, images

NOT_FOUND_HINT = (
    "换一篇，或确认链接是否完整（微信提示「参数错误」通常是文章已删除或链接失效）；"
    "这条不是反爬拦截，与验证码无关。"
)
OVERSIZE_HINT = (
    "这篇文章超过抓取上限（默认 8MB）：在浏览器打开 → 复制正文 → 粘贴到 html 字段；"
    "或调大环境变量 KB_WECHAT_MAX_HTML_BYTES 后重启服务。"
)
ATTEMPTS = 3          # 验证码/网络错误最多 3 次
RETRY_DELAY = 1.5     # 每次间隔 1.5s
RETRYABLE_ERRORS = ("抓取失败", "代理连接失败")
CAPTCHA_HINT = (
    "微信正文有验证码拦截：在浏览器打开文章 → 全选复制正文 → 粘贴到 html 字段再解析。"
    "（服务端直连实测 302 → /mp/wappoc_appmsgcaptcha）"
)


def err(status, message, detail="", hint="", field=None):
    payload = {"error": message, "detail": detail}
    if hint:
        payload["hint"] = hint
    if field:
        payload["field"] = field
    return status, payload


def _clean_markdown(markdown):
    markdown = re.sub(r"!\[[^\]]*\]\(\s*\)", "", markdown or "")
    markdown = re.sub(r"\n{3,}", "\n\n", markdown)
    return markdown.strip()


def fetch_article(url, limit=None, attempts=ATTEMPTS, delay=RETRY_DELAY, sleep=None, timeout=None):
    """抓一次定性；验证码拦截与网络错误最多重试 3 次，not_found 不重试。

    返回 {status, attempts, ...}：
      status == "error"      -> error 是 FetchError
      status == PAGE_*       -> page/final_url/detail/size
    """
    limit = limit or extract.max_html_bytes()
    sleep = sleep or time.sleep
    outcome = None
    for attempt in range(1, attempts + 1):
        try:
            raw, final_url, content_type = extract.fetch_bytes(
                url, max_bytes=limit, referer=extract.REFERER, timeout=timeout or extract.DEFAULT_TIMEOUT
            )
        except extract.FetchError as exc:
            outcome = {"status": "error", "error": exc, "attempts": attempt,
                       "detail": exc.detail}
            if exc.message not in RETRYABLE_ERRORS or attempt >= attempts:
                return outcome
        else:
            page = extract.decode_bytes(raw, content_type)
            kind, detail = extract.classify_page(page, final_url, 200, len(raw))
            outcome = {"status": kind, "page": page, "final_url": final_url,
                       "detail": detail, "attempts": attempt, "size": len(raw)}
            # 只有验证码类值得重试；not_found（参数错误）是文章真没了，重试纯浪费
            if kind != extract.PAGE_CAPTCHA or attempt >= attempts:
                return outcome
        sleep(delay)
    return outcome


def _int_or(value, default):
    try:
        out = int(value)
    except (TypeError, ValueError):
        return default
    return out if out > 0 else default


def preview(root, payload):
    if not isinstance(payload, dict):
        return err(400, "请求体必须是 JSON 对象", "", "传 {html} 或 {url}")
    html = payload.get("html")
    url = payload.get("url")
    warnings = []
    source = ""

    if isinstance(html, str) and html.strip():
        page = html
        source = str(payload.get("source") or "").strip()
    elif isinstance(url, str) and url.strip():
        try:
            extract.check_url(url)
        except extract.FetchError as exc:
            return err(422, exc.message, exc.detail, exc.hint or extract.HINT)

        outcome = fetch_article(url, attempts=_int_or(payload.get("attempts"), ATTEMPTS), timeout=_int_or(payload.get("timeout"), None))
        tries = outcome["attempts"]
        if outcome["status"] == "error":
            exc = outcome["error"]
            landed = getattr(exc, "final_url", "") or ""
            if "wappoc_appmsgcaptcha" in landed:
                return err(
                    422, "抓取被微信拦截",
                    "落地页是验证码页: %s（HTTP %s, 已读 %s 字节, 共尝试 %d 次）"
                    % (landed, getattr(exc, "status", 0) or "?",
                       getattr(exc, "size", 0) or 0, tries),
                    CAPTCHA_HINT,
                )
            if exc.message == "响应过大":
                return err(422, "响应过大", exc.detail, OVERSIZE_HINT)
            return err(422, exc.message, "%s（共尝试 %d 次）" % (exc.detail, tries),
                       exc.hint or extract.HINT)

        features = outcome["detail"]
        kind = outcome["status"]
        if kind == extract.PAGE_NOT_FOUND:
            return err(
                422, "文章不存在",
                "这篇文章打不开（可能已删除或链接失效）：%s（共尝试 %d 次）" % (features, tries),
                NOT_FOUND_HINT,
            )
        if kind == extract.PAGE_CAPTCHA:
            return err(
                422, "抓取被微信拦截",
                "%s（共尝试 %d 次）" % (features, tries),
                CAPTCHA_HINT,
            )
        if kind == extract.PAGE_OTHER:
            return err(422, "抓取不到正文", features, extract.HINT)
        page = outcome["page"]
        source = url.strip()
    else:
        return err(400, "缺少参数", "需要 html 或 url 之一",
                   "浏览器打开文章 → 全选复制正文 → 粘贴到 html 字段")

    try:
        info = extract.extract(page, source=source, warnings=warnings)
    except extract.NoContent as exc:
        return err(422, exc.message, exc.detail, exc.hint or extract.HINT)

    markdown, parts = h2md.html_to_markdown(info["content_html"])
    mapping, image_warnings = images.localize_all([part["src"] for part in parts], root)
    warnings.extend(image_warnings)
    for index, part in enumerate(parts):
        final = mapping.get(part["src"])
        if final is None:
            src = part.get("src") or ""
            final = "" if src.lower().startswith("data:") else src
        markdown = markdown.replace("IMGREF%d" % index, final)
    markdown = _clean_markdown(markdown)
    # 正文首行 H1 与 title 重复时删掉，前端不再把标题显示两遍
    markdown = h2md.strip_duplicate_title(markdown, info["title"])

    return 200, {
        "title": info["title"],
        "author": info["author"],
        "published_at": info["published_at"],
        "source": info["source"],
        "markdown": markdown,
        "images_total": len(parts),
        "images_localized": len(mapping),
        "warnings": warnings,
    }


def save(root, payload):
    from server import store

    if not isinstance(payload, dict):
        return err(400, "请求体必须是 JSON 对象", "", "传 {title, markdown}")
    title = payload.get("title")
    markdown = payload.get("markdown")
    if not isinstance(title, str) or not title.strip():
        return err(400, "缺少必填字段 title", "", "title", field="title")
    if not isinstance(markdown, str) or not markdown.strip():
        return err(400, "缺少必填字段 markdown", "", "markdown", field="markdown")

    author = str(payload.get("author") or "").strip()
    published = str(payload.get("published_at") or "").strip()
    source = str(payload.get("source") or "").strip()
    origin = str(payload.get("origin") or "").strip()
    date = time.strftime("%Y-%m-%d")

    try:
        store.ensure_vault(root)
        entry_id = store.make_id(root, date, title.strip(), "guide")
        meta = {
            "id": entry_id,
            "type": "guide",
            "title": title.strip(),
            "date": date,
            "updated": date,
            "status": "active",
            "systems": [],
            "tags": [],
            "related": [],
            "source": source,
            "origin": origin or ("wechat:" + (author or "unknown")),
        }
        if author:
            meta["author"] = author
        if published:
            meta["published_at"] = published
        markdown = h2md.strip_duplicate_title(markdown, title)
        body = markdown if markdown.endswith("\n") else markdown + "\n"
        # 契约 §4.2：落 50-guides/<YYYY>/<MM>/<id>.md
        path = os.path.join(
            root, store.TYPE_DIRS["guide"], date[0:4], date[5:7], entry_id + ".md"
        )
        store.atomic_write(path, store.render_document(meta, body))
    except OSError as exc:
        return err(500, "保存失败", "%s: %s" % (type(exc).__name__, exc), "检查 vault 目录权限")
    return 201, {"id": entry_id}
