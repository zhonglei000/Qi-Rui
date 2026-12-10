"""ops-kb 解析包（契约 §5 / §6 / §5.1）。

对外只暴露两个函数（S1 在 /api/parse 里调用，任何异常由调用方转成 501）：

    parse_transcript(text) -> session 对象（契约 §5）
    build_review(session)  -> review 草稿（契约 §6）
"""

from .review import build_review
from .transcript import parse_transcript

__all__ = ["parse_transcript", "build_review"]
__version__ = "0.1"
