"""查询：bigram 优先 / 逐字回退 / bm25 + 标题加权 + 时间衰减 / 转义 snippet。"""

import html
import math
import os
import re
import time

from server import store

from . import index

SNIPPET_LIMIT = 120
TITLE_BONUS = 2.0
SIGNATURE_BONUS = 4.0  # 报错签名命中：比标题加权（2.0）高一档
FRESHNESS_BONUS = 0.6
FRESHNESS_DAYS = 30.0
MAX_LIMIT = 100


def parse_terms(q):
    """返回 (bigram 词列表, 逐字/词列表)。"""
    grams, chars = [], []
    for match in index.TOKEN_RE.finditer(q or ""):
        token = match.group(0)
        if index.CJK_RE.match(token[0]):
            chars.extend(token)
            if len(token) > 1:
                grams.extend("".join(pair) for pair in zip(token, token[1:]))
            else:
                grams.append(token)
        else:
            word = token.lower()
            chars.append(word)
            grams.append(word)
    return grams, chars


def match_expr(terms, columns):
    if not terms:
        return ""
    inner = " AND ".join('"%s"' % term.replace('"', '""') for term in terms)
    return "{%s} : (%s)" % (" ".join(columns), inner)


def match_expr_or(terms, columns):
    """宽匹配：任一词命中即可，命中多少由 _hit_ratio 事后筛。"""
    if not terms:
        return ""
    inner = " OR ".join('"%s"' % term.replace('"', '""') for term in terms)
    return "{%s} : (%s)" % (" ".join(columns), inner)


_BI_COLUMNS = ("title_bi", "body_bi", "tags", "systems")
_CJK_COLUMNS = ("title_cjk", "body_cjk", "tags", "systems", "type")
# 兜底档：候选必须命中权重最高的 ANCHOR_COUNT 个词之一（锚词），
# 再按「命中的 df>0 词权重之和」与第一名比较，低于 RELATIVE_MASS_RATIO 的丢掉。
# 以第一名为基准而不是以全句总权重为基准：长问句里通用 bigram 太多，
# 总权重被稀释后真正那篇文档永远够不到阈值。
ANCHOR_COUNT = 2
RELATIVE_MASS_RATIO = 0.6
BROAD_SCORE_RATIO = 0.5
# 实词判据：df>0（库里存在）且 df<=N/2（不是每篇都有）。
SOLID_DF_RATIO = 0.5

# 自然语言问句里的虚词：逐字宽匹配时剔除，避免"该/怎/么/操"这类字把检索拉偏。
STOP_CJK = frozenset("的了和与及或在是就都也还很更最吗呢啊吧呀我你他她它这那有个为以对从"
                     "而中如想要会该怎何什请帮下把被到给让一二三四五六七八九十些位"
                     "么果候己其此才又再已着过得地时要可能需先则并且但如若")
BROAD_MIN_HIT = 3
BROAD_MIN_RATIO = 0.5


def broad_terms(q):
    """问句宽匹配词：CJK 逐字（去虚词）+ 英文/数字整词。"""
    terms = []
    for match in index.TOKEN_RE.finditer(q or ""):
        token = match.group(0)
        if index.CJK_RE.match(token[0]):
            for ch in token:
                if ch not in STOP_CJK and ch not in terms:
                    terms.append(ch)
        else:
            word = token.lower()
            if word not in terms:
                terms.append(word)
    return terms


def _values(raw):
    """逗号分隔多值 / 列表 → 小写去空值（risk / env 的 ANY 过滤）。"""
    if isinstance(raw, (list, tuple)):
        parts = raw
    else:
        parts = str(raw or "").split(",")
    return [str(part).strip().lower() for part in parts if str(part).strip()]


def _signature_hit(meta, terms):
    """查询词（含 bigram）出现在 signature 任一项里记 1，否则 0。"""
    signatures = [str(value).strip().lower()
                  for value in store.as_list((meta or {}).get("signature"))
                  if str(value).strip()]
    if not signatures:
        return 0.0
    for term in terms or []:
        needle = str(term).strip().lower()
        if needle and any(needle in signature for signature in signatures):
            return 1.0
    return 0.0


def _doc_count(conn):
    try:
        return conn.execute("SELECT count(*) FROM docs").fetchone()[0]
    except Exception:
        return 0


def _folder_sql(folder, subtree):
    """folder 过滤 SQL（folders-spec §2）："" = 未分类（含 NULL），subtree 用前缀。

    前缀比较用 substr 而不是 LIKE：folder 里允许 "_" 和空格，LIKE 的通配符会误伤。
    """
    if folder is None:
        return "", []
    if not folder:
        return " AND IFNULL(d.folder, '') = ''", []
    if not subtree:
        return " AND IFNULL(d.folder, '') = ?", [folder]
    prefix = folder + "/"
    return (" AND (IFNULL(d.folder, '') = ?"
            " OR substr(IFNULL(d.folder, ''), 1, ?) = ?)",
            [folder, len(prefix), prefix])


def _idf_mass_fallback(conn, grams, type_, limit, folder=None, subtree=False):
    """整句提问的兜底：按 idf 加权的"信息量覆盖"排序，而不是数命中了几个词。

    "nginx 502 怎么定位" 里 怎么/定位 几乎每篇都有，只有 502/nginx 有区分度；
    数命中个数会让通用词把无关条目顶上来，按 idf 质量加权才分得开。
    row 列序见 _run_match：(id,type,title,date,tags,systems,body,mtime,rank)。
    """
    terms = [term for term in dict.fromkeys(grams or []) if term]
    total_docs = _doc_count(conn)
    # df==0 的词（长问句里跨词切出来的垃圾 bigram，例如「中租」「令是」）在库里
    # 根本不存在：它们既没有区分度，也不可能被任何候选命中。若按 idf 公式给它们
    # 记最高权重，锚词会被它们占满，"候选必须命中锚词之一"就永远不成立，整档
    # 必然返回空，最终把宽匹配档的错条目捞上来。所以只对 df>0 的词建权重。
    weights = {}
    for term in terms:
        df = _count(conn, match_expr([term], _BI_COLUMNS), type_)
        if df > 0:
            weights[term] = math.log(1.0 + total_docs / float(1 + df))
    # 只有一个词在库里出现过时，"按信息量覆盖"就退化成了命不命中这一个词，
    # 交给宽匹配那一档更诚实（例如问 promql 直方图，库里只有"怎么"这个词）。
    if len(weights) < 2:
        return [], 0
    anchors = [term for _w, term in sorted(
        ((-weight, term) for term, weight in weights.items()))[:ANCHOR_COUNT]]
    expression = match_expr_or(list(weights), _BI_COLUMNS)
    scored = []
    for row in _run_match(conn, expression, type_, max(limit * 10, 100),
                           folder, subtree):
        haystack = " ".join([str(row[2] or ""), str(row[6] or ""),
                             str(row[4] or ""), str(row[5] or "")]).lower()
        matched = [term for term in weights if term in haystack]
        if not matched:
            continue
        # 必须命中锚词之一，否则这条只是被通用词捎带上的。
        if not any(term in matched for term in anchors):
            continue
        scored.append((sum(weights[term] for term in matched), row))
    if not scored:
        return [], 0
    best_mass = max(mass for mass, _row in scored)
    kept = [row for mass, row in scored
            if mass >= best_mass * RELATIVE_MASS_RATIO]
    return kept, len(kept)


def _solid_terms(conn, terms, columns, type_, total_docs):
    """实词 = df>0（库里存在）且 df<=N/2（不是每篇都有），宽匹配只认它。"""
    solid = []
    for term in terms:
        df = _count(conn, match_expr([term], columns), type_)
        if 0 < df <= total_docs * SOLID_DF_RATIO:
            solid.append(term)
    return solid


def _escape(text):
    return html.escape(text or "", quote=False)


def snippet(body, terms, limit=SNIPPET_LIMIT):
    """命中的词用 <mark> 包裹，其余内容一律 HTML 转义（前端直接插入）。"""
    text = re.sub(r"\s+", " ", body or "").strip()
    if not text:
        return ""
    cleaned = [term for term in terms if term]
    position = -1
    lowered = text.lower()
    for term in sorted(cleaned, key=len, reverse=True):
        found = lowered.find(term.lower())
        if found >= 0 and (position < 0 or found < position):
            position = found
    start = 0 if position < 0 else max(0, position - limit // 3)
    window = text[start:start + limit]
    if not cleaned:
        return (_escape(window) + ("…" if start + limit < len(text) else ""))
    pattern = "(%s)" % "|".join(re.escape(term) for term in
                                sorted(cleaned, key=len, reverse=True))
    pieces = re.split(pattern, window, flags=re.I)
    out = []
    for index_, piece in enumerate(pieces):
        if index_ % 2:
            out.append("<mark>%s</mark>" % _escape(piece))
        else:
            out.append(_escape(piece))
    result = "".join(out)
    if start > 0:
        result = "…" + result
    if start + limit < len(text):
        result = result + "…"
    return result


def _days_old(date_str, mtime):
    now = time.time()
    if mtime:
        delta = now - mtime
    else:
        delta = 0.0
    try:
        stamp = time.mktime(time.strptime(date_str, "%Y-%m-%d"))
        delta = max(delta, now - stamp)
    except (ValueError, TypeError):
        pass
    return max(0.0, delta) / 86400.0


def _score(rank, title, terms, date_str, mtime, signature_hit=0.0):
    """score = -bm25 + 标题命中加权 + 签名命中加权 + 时间衰减。"""
    base = -float(rank)
    lowered = (title or "").lower()
    title_hit = 1.0 if any(term.lower() in lowered for term in terms) else 0.0
    freshness = 1.0 / (1.0 + _days_old(date_str, mtime) / FRESHNESS_DAYS)
    return round(base + TITLE_BONUS * title_hit + SIGNATURE_BONUS * signature_hit
                 + FRESHNESS_BONUS * freshness, 6)


def _run_match(conn, expression, type_, limit, folder=None, subtree=False):
    sql = ("SELECT d.id, d.type, d.title, d.date, d.tags, d.systems, d.body, d.mtime,"
           " bm25(docs_fts, %s) AS rank, d.folder"
           " FROM docs_fts JOIN docs d ON d.rowid = docs_fts.rowid"
           " WHERE docs_fts MATCH ?" % ", ".join("%.1f" % weight for weight in index.BM25_WEIGHTS))
    params = [expression]
    if type_:
        sql += " AND d.type = ?"
        params.append(type_)
    clause, clause_params = _folder_sql(folder, subtree)
    sql += clause
    params += clause_params
    sql += " ORDER BY rank LIMIT ?"
    params.append(limit)
    return conn.execute(sql, params).fetchall()


def _count(conn, expression, type_, folder=None, subtree=False):
    sql = ("SELECT count(*) FROM docs_fts JOIN docs d ON d.rowid = docs_fts.rowid"
           " WHERE docs_fts MATCH ?")
    params = [expression]
    if type_:
        sql += " AND d.type = ?"
        params.append(type_)
    clause, clause_params = _folder_sql(folder, subtree)
    sql += clause
    params += clause_params
    return conn.execute(sql, params).fetchone()[0]


def _rows_to_results(rows, terms, limit, signature_terms=None, meta_lookup=None):
    results = []
    for row in rows:
        entry_id, type_, title, date_str, tags, systems, body, mtime, rank = row[:9]
        meta = meta_lookup(entry_id) if meta_lookup is not None else None
        signature_hit = _signature_hit(meta, signature_terms or terms)
        results.append({
            "id": entry_id, "type": type_ or "", "title": title or "",
            "folder": (row[9] if len(row) > 9 else "") or "",
            "date": date_str or "",
            "score": _score(rank, title, terms, date_str, mtime, signature_hit),
            "snippet": snippet(body, terms),
            "tags": (tags or "").split(),
            "systems": (systems or "").split(),
        })
    results.sort(key=lambda item: item["score"], reverse=True)
    return results[:limit]


def _degraded_search(root, q, type_, limit, folder=None, subtree=False,
                     system=None, risk=None):
    """索引不可用时的兜底：全量扫目录，标 degraded。"""
    lowered = q.lower()
    system_name = str(system or "").strip().lower()
    risk_values = set(_values(risk))
    _grams, _chars = parse_terms(q)
    signature_terms = _grams or _chars
    hits = []
    for path in store.iter_md_files(root):
        try:
            meta, body = store.read_entry(path)
        except Exception:
            continue
        if type_ and str(meta.get("type") or "") != type_:
            continue
        if not store.folder_matches(store.read_folder(meta), folder, subtree):
            continue
        names = [str(name).strip().lower()
                 for name in store.as_list(meta.get("systems"))]
        if system_name and system_name not in names:
            continue
        if risk_values and str(meta.get("risk") or "").strip().lower() not in risk_values:
            continue
        signature_text = " ".join(store.as_list(meta.get("signature")))
        haystack = " ".join([str(meta.get("title") or ""), body,
                             " ".join(store.as_list(meta.get("tags"))),
                             " ".join(store.as_list(meta.get("systems"))),
                             signature_text]).lower()
        if lowered not in haystack:
            continue
        hits.append({
            "id": os.path.basename(path)[:-3],
            "type": str(meta.get("type") or ""),
            "folder": store.read_folder(meta),
            "title": str(meta.get("title") or ""),
            "date": str(meta.get("date") or ""),
            "score": (float(haystack.count(lowered))
                      + SIGNATURE_BONUS * _signature_hit(meta, signature_terms)),
            "snippet": snippet(body, [q.strip()]),
            "tags": store.as_list(meta.get("tags")),
            "systems": store.as_list(meta.get("systems")),
        })
    hits.sort(key=lambda item: item["score"], reverse=True)
    return hits[:limit]


def _signature_rows(root, terms, type_, folder, subtree, known):
    """signature 只在 front-matter 里，索引命中不了时按 id 补候选（不建迁移）。"""
    needles = [str(term).strip().lower() for term in terms if str(term).strip()]
    if not needles:
        return []
    rows = []
    for path in store.iter_md_files(root):
        try:
            meta, body = store.read_entry(path)
        except (store.StoreError, UnicodeDecodeError, OSError):
            continue
        entry_id = str(meta.get("id") or os.path.basename(path)[:-3])
        if entry_id in known or not _signature_hit(meta, needles):
            continue
        if type_ and str(meta.get("type") or "") != type_:
            continue
        if not store.folder_matches(store.read_folder(meta), folder, subtree):
            continue
        rows.append((entry_id, str(meta.get("type") or ""),
                     str(meta.get("title") or ""), str(meta.get("date") or ""),
                     " ".join(store.as_list(meta.get("tags"))),
                     " ".join(store.as_list(meta.get("systems"))),
                     body or "", os.path.getmtime(path), 0.0,
                     store.read_folder(meta)))
    return rows


def search(root, q, type_=None, limit=20, folder=None, subtree=False,
           system=None, risk=None):
    """返回 (status, payload)，payload 结构见契约 §4.5；folder 见 folders-spec §2。"""
    query = (q or "").strip()
    if not query:
        return 400, {"error": "缺少查询词", "detail": "q 不能为空"}
    try:
        limit = max(1, min(MAX_LIMIT, int(limit)))
    except (TypeError, ValueError):
        limit = 20
    system_name = str(system or "").strip().lower()
    risk_values = set(_values(risk))
    filtered = bool(system_name or risk_values)
    started = time.perf_counter()

    conn, degraded = index.ensure_index(root)
    if degraded:
        results = _degraded_search(root, query, type_, limit, folder, subtree,
                                   system, risk)
        return 200, {"q": query, "degraded": True,
                     "took_ms": round((time.perf_counter() - started) * 1000, 1),
                     "total": len(results), "results": results}
    try:
        meta_cache = {}

        def entry_meta(entry_id):
            if entry_id not in meta_cache:
                meta = None
                path = store.find_path(root, entry_id)
                if path:
                    try:
                        meta, _entry_body = store.read_entry(path)
                    except (store.StoreError, UnicodeDecodeError, OSError):
                        meta = None
                meta_cache[entry_id] = meta
            return meta_cache[entry_id]

        def keep_entry(entry_id):
            if not filtered:
                return True
            meta = entry_meta(entry_id) or {}
            if system_name:
                names = [str(name).strip().lower()
                         for name in store.as_list(meta.get("systems"))]
                if system_name not in names:
                    return False
            if risk_values:
                if str(meta.get("risk") or "").strip().lower() not in risk_values:
                    return False
            return True

        # 带过滤时扩大候选池：过滤发生在 SQL 之后，候选不够会漏结果。
        pool = max(limit * 20, 200) if filtered else max(limit * 5, 50)
        grams, chars = parse_terms(query)
        rows = []
        total = 0
        attempts = [(grams, _BI_COLUMNS)]
        # 逐字 AND 只对短词有用（"磁盘"/"告警处理"）；整句提问走它只会捡回一堆通用字。
        cjk_chars = sum(1 for ch in chars if index.CJK_RE.match(ch))
        if cjk_chars <= 6:
            attempts.append((chars, _CJK_COLUMNS))
        empty_due_to_folder = False
        for terms, columns in attempts:
            expression = match_expr(terms, columns)
            if not expression:
                continue
            rows = _run_match(conn, expression, type_, pool, folder, subtree)
            if rows:
                total = _count(conn, expression, type_, folder, subtree)
                break
            # 这一档在全集里有命中、只是不在当前文件夹里：不能降级到更宽的一档，
            # 否则会捞回与查询无关的条目，也会破坏「过滤结果是子集」。
            if folder is not None and _count(conn, expression, type_):
                empty_due_to_folder = True
                break
        # AND 命中数量不足时，再补一轮按 idf 质量过滤的候选，一起交给 _score 排序：
        # 整句提问（"OceanBase 中如果我想创建租户该怎么做"）在 AND 下 0 命中，全靠这一轮。
        if len(rows) < limit and not empty_due_to_folder and len(grams or []) >= 2:
            extra, _extra_total = _idf_mass_fallback(conn, grams, type_, pool,
                                                     folder, subtree)
            known = set(row[0] for row in rows)
            for row in extra:
                if row[0] not in known:
                    rows.append(row)
            if rows:
                total = max(total, len(rows))
        if not rows and not empty_due_to_folder:
            wide = broad_terms(query)
            # 宽匹配只认实词：候选至少要命中一个 df>0 且 df<=N/2 的 gram。
            # 一个实词都没有时宁可空手（例如整句都是库里没出现过的字），
            # 也不要把"运气好撞上虚词"的无关条目端给用户。
            solid = _solid_terms(conn, wide, _CJK_COLUMNS, type_, _doc_count(conn))
            if len(wide) >= 2 and solid:
                expression = match_expr_or(wide, _CJK_COLUMNS)
                scored_rows = [(_score(row[8], row[2], wide, row[3], row[7]), row)
                               for row in _run_match(conn, expression, type_,
                                                     pool * 2, folder, subtree)
                               if any(term in " ".join(
                                   [str(row[2] or ""), str(row[6] or ""),
                                    str(row[4] or ""), str(row[5] or "")]).lower()
                                      for term in solid)]
                best = max([score for score, _row in scored_rows] or [0.0])
                kept = [row for score, row in scored_rows
                        if best > 0 and score >= best * BROAD_SCORE_RATIO]
                if kept:
                    rows = kept
                    total = len(kept)
        rows = [row for row in rows if keep_entry(row[0])]
        known = set(row[0] for row in rows)
        signature_added = False
        if len(rows) < limit and (grams or chars):
            extra_rows = _signature_rows(root, grams or chars, type_, folder,
                                         subtree, known)
            if extra_rows:
                rows.extend(extra_rows)
                signature_added = True
        results = _rows_to_results(rows, grams or chars, limit,
                                   grams or chars, entry_meta)
        if filtered:
            total = len(results)
        elif signature_added:
            total = max(total, len(results))
        return 200, {"q": query, "degraded": False,
                     "took_ms": round((time.perf_counter() - started) * 1000, 1),
                     "total": total, "results": results}
    finally:
        try:
            conn.close()
        except Exception:
            pass
