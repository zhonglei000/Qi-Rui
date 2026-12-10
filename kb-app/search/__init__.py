"""全文检索（契约 §4.5）：FTS5 索引 + 查询 + 增量更新钩子。

索引文件只作加速，可随时删除重建；任何索引故障都不得影响写盘或搜索可用性。
"""

from . import index, query

search = query.search
rebuild = index.rebuild
index_entry = index.index_entry
unindex_entry = index.unindex_entry
ensure_index = index.ensure_index
index_path = index.index_path
snippet = query.snippet
parse_terms = query.parse_terms
tokenize = index.tokenize

__all__ = [
    "search", "rebuild", "index_entry", "unindex_entry",
    "ensure_index", "index_path", "snippet", "parse_terms", "tokenize",
]
