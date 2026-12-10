"""PDF 原版页面：pdftoppm 逐页渲染成 PNG 存进附件目录，附在原 Markdown 末尾。

文字重建无法等同原版排版，所以把每页位图一起带上：便于对照、检索仍走正文。
软失败：渲染任何一步出问题都只返回一条 warning，绝不阻断导入。
"""

import os
import re
import shutil
import subprocess
import tempfile

from wechat.images import write_image

DPI = 100
LOW_DPI = 72
MAX_PAGES = 200
MAX_BYTES = 64 * 1024 * 1024
SECTION_TIP = "> 上方正文为文字重建版，便于搜索与 AI 引用；每页原版排版见下列图片。"


class _RenderError(Exception):
    """可预期的渲染失败：文案直接进 warning。"""


def _page_count(raw):
    """从页面树 /Count 取总页数；取不到返回 0（调用方按上限渲染）。"""
    total = 0
    for match in re.finditer(rb"/Type\s*/Pages\b", raw):
        found = re.search(rb"/Count\s+(\d+)", raw[match.end():match.end() + 512])
        if found:
            total = max(total, int(found.group(1)))
    if total:
        return total
    return len(re.findall(rb"/Type\s*/Page\b", raw))


def _rendered(outdir):
    """按页码排序的 PNG 路径；poppler 的补零宽度随总页数变化（-1 与 -01 都见过）。"""
    pages = []
    for name in os.listdir(outdir):
        match = re.match(r"page-(\d+)\.png$", name)
        if match:
            pages.append((int(match.group(1)), os.path.join(outdir, name)))
    pages.sort()
    return [path for _number, path in pages]


def _total_bytes(paths):
    return sum(os.path.getsize(path) for path in paths)


def _render_once(binary, raw, limit, dpi, timeout):
    """一次 pdftoppm 渲染全部页，返回 (输出目录, PNG 路径列表)。"""
    outdir = tempfile.mkdtemp(prefix="kb-pdfpages-")
    # poppler 要求输入可 seek，管道 stdin 会失败；memfd 不落盘（同 pdflayout）。
    fd = os.memfd_create("kb-pdf")
    try:
        view = memoryview(raw)
        while view:
            view = view[os.write(fd, view):]
        os.lseek(fd, 0, os.SEEK_SET)
        cmd = [binary, "-png", "-r", str(dpi), "-f", "1", "-l", str(limit),
               "/proc/self/fd/%d" % fd, os.path.join(outdir, "page")]
        try:
            proc = subprocess.run(cmd, pass_fds=(fd,), stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, timeout=timeout)
        except subprocess.TimeoutExpired:
            raise _RenderError("pdftoppm 调用超时（%s 秒）" % timeout)
        if proc.returncode != 0:
            detail = (proc.stderr or b"").decode("utf-8", "replace").strip()
            raise _RenderError(detail[:200] or "pdftoppm 返回码 %d" % proc.returncode)
        files = _rendered(outdir)
        if not files:
            raise _RenderError("pdftoppm 未产出页面图片")
    except BaseException:
        shutil.rmtree(outdir, ignore_errors=True)
        raise
    finally:
        os.close(fd)
    return outdir, files


def append_original_pages(root, raw, markdown, *, dpi=DPI, max_pages=MAX_PAGES,
                          timeout=300):
    """把每页渲染图追加到 markdown 末尾，返回 (markdown, warnings)。"""
    try:
        return _append(root, raw, markdown, dpi, max_pages, timeout)
    except Exception as exc:  # noqa: BLE001
        detail = str(exc).strip() or type(exc).__name__
        return markdown, ["原版页面未生成：%s" % detail]


def _append(root, raw, markdown, dpi, max_pages, timeout):
    binary = shutil.which("pdftoppm")
    if not binary:
        raise _RenderError("未找到 pdftoppm")
    if not hasattr(os, "memfd_create"):
        raise _RenderError("当前平台不支持内存文件输入")
    total = _page_count(raw)
    limit = min(total, max_pages) if total else max_pages

    outdir, files = _render_once(binary, raw, limit, dpi, timeout)
    try:
        warnings = []
        if dpi > LOW_DPI and _total_bytes(files) > MAX_BYTES:
            shutil.rmtree(outdir, ignore_errors=True)
            outdir, files = _render_once(binary, raw, limit, LOW_DPI, timeout)
            warnings.append("原版页面体积较大，已按 %d dpi 渲染" % LOW_DPI)
        size = _total_bytes(files)
        if size > MAX_BYTES:
            warnings.append("原版页面体积较大（%.1f MB）" % (size / (1024.0 * 1024.0)))
        lines = []
        for index, path in enumerate(files, 1):
            with open(path, "rb") as handle:
                data = handle.read()
            lines.append("![第 %d 页](%s)" % (index, write_image(root, data, url="")))
    finally:
        shutil.rmtree(outdir, ignore_errors=True)

    extra = []
    if total > max_pages:
        extra.append("PDF 共 %d 页，原版页面只保留前 %d 页" % (total, max_pages))
    elif not total and len(files) >= max_pages:
        # 页面树解析不到（如压缩对象流），渲染满额即视为可能被截断。
        extra.append("无法确定总页数，原版页面只保留了前 %d 页" % max_pages)
    title = "## 原版页面（PDF 逐页，共 %d 页）" % len(files)
    section = "%s\n\n%s\n\n%s" % (title, SECTION_TIP, "\n\n".join(lines))
    return markdown + "\n\n" + section, ["原版页面：共 %d 页" % len(files)] + extra + warnings
