"""粘贴转换（契约 §4.7）：HTML 复用 wechat.h2md，纯文本只加结构标记。"""

from . import text2md

MAX_BYTES = text2md.MAX_BYTES
convert = text2md.convert
handle = text2md.handle
infer_text = text2md.infer_text
stats_of = text2md.stats_of
looks_like_markdown = text2md.looks_like_markdown
check_markdown = text2md.check_markdown

__all__ = ["text2md", "MAX_BYTES", "convert", "handle", "infer_text",
           "stats_of", "looks_like_markdown", "check_markdown"]
