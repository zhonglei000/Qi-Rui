"""FTS5 索引：建表 / 增量更新 / 全量重建。索引可随时删除重建，永不作为事实来源。

中文用「逐字 + bigram」两列并存：查询先 bigram 精确匹配，无结果回退逐字 AND。
"""

import os
import re
import sqlite3
import sys
import threading
import time

from server import store

INDEX_ENV = "KB_INDEX_PATH"
DEFAULT_INDEX = "/var/lib/kb/index.db"
WRITE_LOCK = threading.Lock()

CJK = "\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3040-\u30ff\uac00-\ud7af"
TOKEN_RE = re.compile(r"[%s]+|[0-9A-Za-z_][0-9A-Za-z_.\-]*" % CJK)
CJK_RE = re.compile(r"[%s]" % CJK)

SCHEMA = """
CREATE TABLE IF NOT EXISTS docs (
    id TEXT PRIMARY KEY, type TEXT, title TEXT, date TEXT,
    tags TEXT, systems TEXT, folder TEXT, body TEXT, mtime REAL
);
CREATE VIRTUAL TABLE IF NOT EXISTS docs_fts USING fts5(
    id UNINDEXED, type, title_cjk, title_bi, body_cjk, body_bi, tags, systems,
    tokenize = 'unicode61 remove_diacritics 2'
);
"""
FTS_COLUMNS = 8  # bm25 的列权重个数（id UNINDEXED 也算一列）
# 列权重：id, type, title_cjk, title_bi, body_cjk, body_bi, tags, systems
BM25_WEIGHTS = (0.0, 0.0, 8.0, 6.0, 1.0, 1.0, 3.0, 3.0)


def log_error(message):
    sys.stderr.write("ERROR index: %s\n" % message)
    sys.stderr.flush()


def index_path(path=None):
    return os.path.abspath(path or os.environ.get(INDEX_ENV) or DEFAULT_INDEX)


def tokenize(text):
    """返回 (逐字列, bigram 列)；CJK 逐字切分并生成 bigram，ASCII 按词小写。"""
    if not text:
        return "", ""
    chars = []
    grams = []
    for match in TOKEN_RE.finditer(text):
        token = match.group(0)
        if token[0] < "\u0080":  # ASCII 快路径（不需正则判 CJK）
            word = token.lower()
            chars.append(word)
            grams.append(word)
        else:
            chars.extend(token)
            grams.extend([token[i:i + 2] for i in range(len(token) - 1)])
    return " ".join(chars), " ".join(grams)


def _ensure_folder_column(conn):
    """旧库平滑升级（folders-spec §2）：docs 无 folder 列就 ALTER 并清空索引。

    清空而不是回填：索引永远不是事实来源，清空后 ensure_index 的「空索引」
    分支自然会触发一次 rebuild，把 folder 从 front-matter 重新读进来。
    """
    columns = [row[1] for row in conn.execute("PRAGMA table_info(docs)")]
    if "folder" in columns:
        return False
    conn.execute("ALTER TABLE docs ADD COLUMN folder TEXT")
    conn.execute("DELETE FROM docs_fts")
    conn.execute("DELETE FROM docs")
    conn.commit()
    log_error("docs 缺 folder 列：已 ALTER，索引清空等待重建")
    return True


def open_index(path=None):
    path = index_path(path)
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10.0)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.executescript(SCHEMA)
    conn.commit()
    try:
        _ensure_folder_column(conn)
    except sqlite3.DatabaseError as exc:  # 升级失败不能让索引彻底不可用
        log_error("ALTER docs.folder failed: %s" % exc)
    return conn


def doc_from_entry(entry_id, meta, body, mtime):
    return {
        "id": entry_id,
        "type": str(meta.get("type") or ""),
        "title": str(meta.get("title") or ""),
        "date": str(meta.get("date") or ""),
        "tags": store.as_list(meta.get("tags")),
        "systems": store.as_list(meta.get("systems")),
        "folder": store.read_folder(meta),
        "body": body or "",
        "mtime": float(mtime or 0.0),
    }


def upsert(conn, doc):
    title_cjk, title_bi = tokenize(doc.get("title"))
    body_cjk, body_bi = tokenize(doc.get("body"))
    tags = " ".join(str(tag).lower() for tag in doc.get("tags") or [])
    systems = " ".join(str(system).lower() for system in doc.get("systems") or [])
    folder = doc.get("folder") or ""
    row = conn.execute("SELECT rowid FROM docs WHERE id = ?", (doc["id"],)).fetchone()
    if row:
        rowid = row[0]
        conn.execute(
            "UPDATE docs SET type=?, title=?, date=?, tags=?, systems=?, folder=?,"
            " body=?, mtime=? WHERE rowid=?",
            (doc["type"], doc["title"], doc["date"], tags, systems, folder,
             doc["body"], doc["mtime"], rowid),
        )
        conn.execute("DELETE FROM docs_fts WHERE rowid = ?", (rowid,))
    else:
        cursor = conn.execute(
            "INSERT INTO docs(id, type, title, date, tags, systems, folder, body, mtime)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (doc["id"], doc["type"], doc["title"], doc["date"], tags, systems,
             folder, doc["body"], doc["mtime"]),
        )
        rowid = cursor.lastrowid
    conn.execute(
        "INSERT INTO docs_fts(rowid, id, type, title_cjk, title_bi, body_cjk,"
        " body_bi, tags, systems) VALUES (?,?,?,?,?,?,?,?,?)",
        (rowid, doc["id"], doc["type"], title_cjk, title_bi, body_cjk, body_bi,
         tags, systems),
    )
    return rowid


def remove(conn, entry_id):
    row = conn.execute("SELECT rowid FROM docs WHERE id = ?", (entry_id,)).fetchone()
    if not row:
        return False
    conn.execute("DELETE FROM docs_fts WHERE rowid = ?", (row[0],))
    conn.execute("DELETE FROM docs WHERE rowid = ?", (row[0],))
    return True


def rebuild(root, path=None):
    """全量重建，返回 (docs, ms, path)。"""
    path = index_path(path)
    started = time.perf_counter()
    with WRITE_LOCK:
        conn = open_index(path)
        try:
            # 索引本身可随时重建，重建期间关掉 WAL/fsync 换取吞吐
            conn.execute("PRAGMA journal_mode=OFF")
            conn.execute("PRAGMA synchronous=OFF")
            conn.execute("DELETE FROM docs_fts")
            conn.execute("DELETE FROM docs")
            docs = 0
            for file_path in store.iter_md_files(root):
                try:
                    meta, body = store.read_entry(file_path)
                except Exception:
                    continue
                entry_id = os.path.basename(file_path)[:-3]
                upsert(conn, doc_from_entry(entry_id, meta, body,
                                            os.path.getmtime(file_path)))
                docs += 1
            conn.commit()
        finally:
            conn.close()
    return docs, round((time.perf_counter() - started) * 1000, 1), path


def index_entry(root, entry_id):
    """条目保存后的增量更新；失败只记日志，不影响写盘。"""
    try:
        file_path = store.find_path(root, entry_id)
        if not file_path:
            return False
        meta, body = store.read_entry(file_path)
        with WRITE_LOCK:
            conn = open_index()
            try:
                upsert(conn, doc_from_entry(entry_id, meta, body,
                                            os.path.getmtime(file_path)))
                conn.commit()
            finally:
                conn.close()
        return True
    except Exception as exc:  # noqa: BLE001 - 索引失败绝不能影响写盘
        log_error("update %s failed: %s: %s" % (entry_id, type(exc).__name__, exc))
        return False


def unindex_entry(entry_id):
    try:
        with WRITE_LOCK:
            conn = open_index()
            try:
                removed = remove(conn, entry_id)
                conn.commit()
            finally:
                conn.close()
        return removed
    except Exception as exc:  # noqa: BLE001
        log_error("remove %s failed: %s: %s" % (entry_id, type(exc).__name__, exc))
        return False


def _cleanup_sidecars(path):
    for suffix in ("-wal", "-shm"):
        try:
            os.unlink(path + suffix)
        except OSError:
            pass


def ensure_index(root, path=None):
    """返回 (conn, degraded)；索引缺失/损坏/为空时自动重建一次，仍失败则 degraded。"""
    path = index_path(path)
    if not os.path.exists(path):
        _cleanup_sidecars(path)
        try:
            rebuild(root, path)
        except Exception as exc:  # noqa: BLE001 - 建不起来就退化
            log_error("rebuild failed, degrade to scan: %s" % exc)
            return None, True
    conn = None
    try:
        conn = open_index(path)
        if conn.execute("SELECT count(*) FROM docs").fetchone()[0]:
            return conn, False
        conn.close()
        conn = None
        rebuild(root, path)
        return open_index(path), False
    except (sqlite3.DatabaseError, OSError) as exc:
        log_error("open %s failed (%s), rebuilding once" % (path, exc))
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass
        _cleanup_sidecars(path)
        try:
            os.unlink(path)
        except OSError:
            pass
        try:
            rebuild(root, path)
            return open_index(path), False
        except Exception as exc2:  # noqa: BLE001
            log_error("rebuild failed, degrade to scan: %s" % exc2)
            return None, True
