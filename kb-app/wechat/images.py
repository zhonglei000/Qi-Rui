"""图片本地化：白名单下载 + 内容寻址落盘 + 限额（契约 §4.2）。

落 <vault>/99-attachments/<YYYY>/<MM>/<sha256 前 32>.<ext>，返回仓库相对路径。
限额：单篇 <= 40 张、单张 <= 5MB、单篇合计 <= 60MB；超限只警告不阻断。
"""

import hashlib
import os
import tempfile
import time
import urllib.parse

from . import extract

ATTACH_DIR = "99-attachments"  # 与 server/store.py 的 ATTACH_DIR 保持一致
MAX_IMAGES = 40
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_TOTAL_BYTES = 60 * 1024 * 1024
IMAGE_HOST = "mmbiz.qpic.cn"

SIGNATURES = (
    (b"\x89PNG\r\n\x1a\n", "png"),
    (b"\xff\xd8\xff", "jpg"),
    (b"GIF87a", "gif"),
    (b"GIF89a", "gif"),
    (b"BM", "bmp"),
)


def is_localizable(url):
    if not isinstance(url, str) or not url.strip():
        return False
    if url.strip().lower().startswith("data:"):
        return False
    parsed = urllib.parse.urlsplit(url.strip())
    if parsed.scheme not in ("http", "https"):
        return False
    return (parsed.hostname or "").lower() == IMAGE_HOST


def image_ext(data, url=""):
    for signature, extension in SIGNATURES:
        if data.startswith(signature):
            return extension
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    suffix = os.path.splitext(urllib.parse.urlsplit(url or "").path)[1].lower()
    if suffix in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"):
        return "jpg" if suffix == ".jpeg" else suffix[1:]
    return "jpg"


def _write_bytes(path, data):
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    handle_fd, tmp = tempfile.mkstemp(dir=directory, prefix=".tmp-", suffix=".swp")
    try:
        with os.fdopen(handle_fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return path


def write_image(vault_root, data, url="", day=None):
    """内容寻址落盘，返回仓库相对路径（如 99-attachments/2026/11/<sha32>.png）。"""
    digest = hashlib.sha256(data).hexdigest()[:32]
    day = day or time.strftime("%Y-%m")
    year, _, month = day.partition("-")
    relative = "%s/%s/%s/%s.%s" % (ATTACH_DIR, year, month or "01", digest, image_ext(data, url))
    target = os.path.join(vault_root, *relative.split("/"))
    if not os.path.isfile(target):
        _write_bytes(target, data)
    return relative


def default_fetcher(url):
    data, _final_url, _ctype = extract.fetch_bytes(
        url, max_bytes=MAX_IMAGE_BYTES, referer=extract.REFERER
    )
    return data


def localize_all(urls, vault_root, fetcher=None, day=None):
    """返回 (mapping: url -> 相对路径, warnings: [str])。"""
    fetcher = fetcher or default_fetcher
    mapping = {}
    warnings = []
    unique = []
    seen = set()
    for url in urls or []:
        if not isinstance(url, str):
            continue
        key = url.strip()
        if not key or key in seen:
            continue
        seen.add(key)
        unique.append(key)

    attempted = 0
    total_bytes = 0
    for url in unique:
        if not is_localizable(url):
            if url.lower().startswith("data:"):
                warnings.append("图片是 data: 内联占位符，未本地化")
            else:
                warnings.append("图片域名不在白名单（只本地化 %s），保留原地址: %s" % (IMAGE_HOST, url))
            continue
        if attempted >= MAX_IMAGES:
            warnings.append("超过单篇 %d 张图片上限，未本地化: %s" % (MAX_IMAGES, url))
            continue
        attempted += 1
        try:
            data = fetcher(url)
        except extract.FetchError as exc:
            warnings.append("图片下载失败: %s（%s）" % (url, exc.detail or exc.message))
            continue
        except Exception as exc:  # 网络异常不得冒泡成 500
            warnings.append("图片下载失败: %s（%s: %s）" % (url, type(exc).__name__, exc))
            continue
        if len(data) > MAX_IMAGE_BYTES:
            warnings.append("图片超过 %dMB 上限，未本地化: %s" % (MAX_IMAGE_BYTES // (1024 * 1024), url))
            continue
        if total_bytes + len(data) > MAX_TOTAL_BYTES:
            warnings.append("超过单篇合计 %dMB 上限，未本地化: %s" % (MAX_TOTAL_BYTES // (1024 * 1024), url))
            continue
        try:
            mapping[url] = write_image(vault_root, data, url, day=day)
        except OSError as exc:
            warnings.append("图片落盘失败: %s（%s）" % (url, exc))
            continue
        total_bytes += len(data)
    return mapping, warnings
