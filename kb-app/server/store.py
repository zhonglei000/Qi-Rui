"""vault 读写门面（契约 §2 §3）：front-matter、原子写、路径与 id、列表检索。

其余职责已拆到同目录模块，这里重新导出，调用方只用 server.store 即可：
  store_history / store_trash / store_templates / store_links / store_todos / store_audit
"""

import errno
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import unicodedata
from functools import wraps
DEFAULT_VAULT = "/srv/kb-vault"
ATTACH_DIR = "99-attachments"
TRASH_DIR = "_trash"
DERIVED_DIR = "_derived"  # AI 产物目录（契约 §4.6），永远不算 vault 条目
TEMPLATES_DIR = "_templates"  # 模板目录（契约 §4.12），同样不算条目
TOP_LEVEL_EXCLUDED = (ATTACH_DIR, TRASH_DIR, DERIVED_DIR, TEMPLATES_DIR)

# 契约 §2 的目录布局（system 无固定编号，归入 90-systems）
TYPE_DIRS = {
    "scratch": "00-inbox",
    "incident": "10-incidents",
    "problem": "20-problems",
    "change": "30-changes",
    "runbook": "40-runbooks",
    "guide": "50-guides",
    "command": "60-commands",
    "system": "90-systems",
}
DATED_TYPES = ("incident", "change")

KNOWN_ORDER = (
    "id", "type", "title", "date", "updated", "status",
    "impact", "systems", "tags", "folder", "related",
    "risk", "readonly", "env", "expires", "severity", "signature",
    "command", "component", "review_log",
    "relations", "verify_at", "verify_body_hash", "verify_env", "verify_version",
    "verify_evidence",
)
REQUIRED_FIELDS = ("id", "type", "title", "date", "updated")
LIST_FIELDS = ("systems", "tags", "related", "relations")

ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,120}$")

# 列表分页只读 front-matter：头部扫描上限（契约 §4.21）
META_READ_LIMIT = 64 * 1024

# 虚拟文件夹（docs/folders-spec.md §1）：只存在于 front-matter，不移动文件。
FOLDER_SEGMENT_MAX = 40
FOLDER_MAX = 200
FOLDER_SEGMENT_CHARS = "-_."
FOLDER_BAD_SEGMENTS = (".", "..")


class StoreError(Exception):
    """front-matter / vault 层面的可读错误。"""


class InvalidFolder(StoreError):
    """folder 规范化失败；API 层映射成 400 文件夹名非法。"""


# ---------------------------------------------------------------- vault 根目录

def vault_root(root=None):
    """vault 路径只从 KB_VAULT 读（契约 §9），缺省 /srv/kb-vault。"""
    if root:
        return os.path.abspath(root)
    return os.path.abspath(os.environ.get("KB_VAULT") or DEFAULT_VAULT)


def ensure_vault(root):
    for rel in TYPE_DIRS.values():
        os.makedirs(os.path.join(root, rel), exist_ok=True)
    os.makedirs(os.path.join(root, ATTACH_DIR), exist_ok=True)
    os.makedirs(os.path.join(root, DERIVED_DIR), exist_ok=True)
    return root



# ------------------------------------------------------- front-matter 解析

def _strip_comment(line):
    out = []
    quote = None
    for i, ch in enumerate(line):
        if quote:
            out.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in "'\"":
            quote = ch
            out.append(ch)
            continue
        if ch == "#" and i > 0 and line[i - 1] in " \t":
            break
        out.append(ch)
    return "".join(out).strip()


def _parse_scalar(raw):
    s = _strip_comment(raw)
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "'\"":
        inner = s[1:-1]
        if s[0] == '"':
            return inner.replace('\\"', '"').replace("\\\\", "\\")
        return inner.replace("''", "'")
    if s in ("null", "~", "Null", "NULL"):
        return ""
    return s


def _split_commas(inner):
    parts, buf, quote = [], [], None
    for ch in inner:
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in "'\"":
            quote = ch
            buf.append(ch)
            continue
        if ch == ",":
            parts.append("".join(buf))
            buf = []
            continue
        buf.append(ch)
    parts.append("".join(buf))
    return [p.strip() for p in parts]


def _parse_list_value(raw):
    s = _strip_comment(raw)
    if not (s.startswith("[") and s.endswith("]")):
        raise StoreError("数组字段必须是 [a, b] 形式: %r" % s)
    inner = s[1:-1].strip()
    if not inner:
        return []
    return [p for p in (_parse_scalar(x) for x in _split_commas(inner)) if p != ""]


def split_front_matter(text):
    """返回 (header_text, body)；body 与原文逐字节一致。"""
    if text.startswith("\ufeff"):
        text = text[1:]
    if not (text.startswith("---\n") or text.startswith("---\r\n") or text == "---"):
        raise StoreError("文件不以 front-matter 开头")
    pos = text.find("\n") + 1
    if pos <= 0:
        raise StoreError("front-matter 未闭合")
    header = []
    while pos <= len(text):
        nl = text.find("\n", pos)
        if nl < 0:
            line, nxt = text[pos:], len(text)
        else:
            line, nxt = text[pos:nl], nl + 1
        if line.strip() == "---":
            return "".join(header), text[nxt:]
        if nxt == pos:  # 已到文件尾仍未见闭合分隔符
            break
        header.append(line.rstrip("\r") + "\n")
        pos = nxt
    raise StoreError("front-matter 未闭合")


def parse_header(header_text):
    """最小 YAML 子集：标量 + 字符串数组（内联或 block）。未知键保留。"""
    meta = {}
    lines = header_text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line[0] in " \t":
            raise StoreError("front-matter 缩进不支持: %r" % line)
        if ":" not in line:
            raise StoreError("front-matter 行缺少冒号: %r" % line)
        key, _, raw = line.partition(":")
        key = key.strip()
        if not key:
            raise StoreError("front-matter 空键: %r" % line)
        raw = raw.strip()
        if raw == "":
            items = []
            while i < len(lines) and lines[i].lstrip().startswith("- "):
                items.append(_parse_scalar(lines[i].lstrip()[2:]))
                i += 1
            meta[key] = items if items else ([] if key in LIST_FIELDS else "")
        elif raw.startswith("[") and raw.endswith("]"):
            meta[key] = _parse_list_value(raw)
        else:
            meta[key] = _parse_scalar(raw)
    if not meta:
        raise StoreError("front-matter 为空")
    return meta



# ----------------------------------------------------- front-matter 序列化

def _needs_quote(s):
    if s != s.strip() or s == "":
        return True
    return any(ch in s for ch in ':#[]{},"\'\n\t') or s.startswith("- ")


def _fmt_scalar(value):
    s = "" if value is None else str(value)
    if s == "":
        return ""
    if _needs_quote(s):
        return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return s


def _fmt_item(value):
    s = "" if value is None else str(value)
    if s in ("", "null", "Null", "NULL", "~") or _needs_quote(s) or "," in s:
        return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return s


def serialize_header(meta):
    keys = [k for k in KNOWN_ORDER if k in meta]
    keys += [k for k in meta if k not in KNOWN_ORDER]
    out = []
    for k in keys:
        v = meta[k]
        if isinstance(v, (list, tuple)):
            out.append("%s: [%s]" % (k, ", ".join(_fmt_item(x) for x in v)))
        else:
            out.append("%s: %s" % (k, _fmt_scalar(v)))
    return "".join(line + "\n" for line in out)


def render_document(meta, body):
    """front-matter + 正文；正文原样拼接，保证读回逐字节一致。"""
    return "---\n" + serialize_header(meta) + "---\n" + (body or "")


def body_hash(body):
    """正文字节指纹（契约 §4.19）：sha256(原始字节) 前 16 位 hex。"""
    return hashlib.sha256((body or "").encode("utf-8")).hexdigest()[:16]



# ------------------------------------------------------------ 原子落盘

def _fsync_dir(directory):
    try:
        dfd = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except OSError:
        pass


def atomic_write(path, text):
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".tmp-", suffix=".swp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    _fsync_dir(directory)
    return path



def read_entry(path):
    with open(path, "r", encoding="utf-8", newline="") as handle:
        return parse_entry(handle.read())


def parse_entry(text):
    header, body = split_front_matter(text)
    meta = parse_header(header)
    for field in LIST_FIELDS:
        value = meta.get(field, [])
        if not isinstance(value, list):
            raise StoreError("字段 %s 必须是字符串数组" % field)
    return meta, body


def split_header_bytes(data):
    """二进制切分 front-matter：返回 (header_bytes, body_bytes)。

    body_bytes 是原文件里第二个 --- 行之后的原始字节，不做任何换行转换；
    头部只扫到闭合分隔符，因此大文件不会为了读 meta 而读正文。
    """
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    if data.startswith(b"---\r\n"):
        first = 5
    elif data.startswith(b"---\n"):
        first = 4
    elif data == b"---":
        raise StoreError("front-matter 未闭合")
    else:
        raise StoreError("文件不以 front-matter 开头")
    pos = first
    while pos <= len(data):
        nl = data.find(b"\n", pos)
        if nl < 0:
            line, nxt = data[pos:], len(data)
        else:
            line, nxt = data[pos:nl], nl + 1
        if line.strip() == b"---":
            return data[first:pos], data[nxt:]
        if nxt == pos:
            break
        pos = nxt
    raise StoreError("front-matter 未闭合")


def read_meta(path, limit=META_READ_LIMIT):
    """只读 front-matter（最多 limit 字节），供列表先筛选再读正文（契约 §4.21）。

    头部未在 limit 内闭合按解析失败处理；正文一字不读。
    """
    with open(path, "rb") as handle:
        data = handle.read(limit)
    header, _body = split_header_bytes(data)
    try:
        text = header.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise StoreError("front-matter 不是合法 UTF-8: %s" % exc)
    meta = parse_header(text)
    for field in LIST_FIELDS:
        value = meta.get(field, [])
        if not isinstance(value, list):
            raise StoreError("字段 %s 必须是字符串数组" % field)
    return meta


def write_meta_only(path, meta, root=None, entry_id=None):
    """只重写 front-matter：正文原始字节原样写回（含 CRLF，契约 §4.21）。

    头部复用 serialize_header；正文不经文本换行转换，因此 md5 与 \r\n 计数不变。
    root/entry_id 给定时与 write_entry 一致：覆盖前先做历史快照（契约 §4.11）。
    """
    with open(path, "rb") as handle:
        data = handle.read()
    _header, body = split_header_bytes(data)
    if root is not None and entry_id:
        snapshot_history(root, entry_id, path)
    head = ("---\n" + serialize_header(meta) + "---\n").encode("utf-8")
    atomic_write_bytes(path, head + body)
    return path


# ---------------------------------------------------- 虚拟文件夹（folder）

def normalize_folder(value):
    """folder 的唯一规范化入口（folders-spec §1）：store / API / 搜索都走这里。

    strip → 连续 "/" 折叠 → 去掉首尾 "/" → 丢弃空白段；每段 ≤ 40、总长 ≤ 200。
    段内允许中文/字母/数字/"-"/"_"/"."/空格；拒绝 "."、".."、以 "." 开头、
    控制字符与其他标点。返回 "" 表示未分类（调用方据此不写 folder 键）。
    """
    if value is None:
        return ""
    if not isinstance(value, str):
        raise InvalidFolder("文件夹名非法")
    segments = []
    for raw in value.split("/"):
        segment = raw.strip()
        if not segment:  # 首尾 "/"、空段、纯空白段：折叠掉
            continue
        if segment in FOLDER_BAD_SEGMENTS or segment.startswith("."):
            raise InvalidFolder("文件夹名非法")
        if len(segment) > FOLDER_SEGMENT_MAX:
            raise InvalidFolder("文件夹名非法")
        for char in segment:
            # C* 类（Cc 控制字符 / Cf 格式字符 / Cs 代理 / Co / Cn）一律拒绝：
            # str.isspace() 对 \x1c-\x1f 也为真，不能只靠 isspace 判空白。
            if unicodedata.category(char).startswith("C"):
                raise InvalidFolder("文件夹名非法")
            if char.isspace() or char.isalnum() or char in FOLDER_SEGMENT_CHARS:
                continue
            raise InvalidFolder("文件夹名非法")  # 其余标点同样拒绝
        segments.append(segment)
    path = "/".join(segments)
    if len(path) > FOLDER_MAX:
        raise InvalidFolder("文件夹名非法")
    return path


def read_folder(meta):
    """读路径的宽松版本：手写/存量文件里不规范的 folder 不抛错，只是尽量归一。

    「未分类」= 缺键或空串（folders-spec §0），因此缺失一律返回 ""。
    """
    raw = (meta or {}).get("folder")
    if raw is None or isinstance(raw, (list, tuple)):
        return ""
    try:
        return normalize_folder(raw)
    except InvalidFolder:
        return str(raw).strip()


_ENTRY_WRITES = threading.RLock()


def serialize_entry_write(operation):
    """Serialize read/check/write operations within the single service process."""
    @wraps(operation)
    def run(*args, **kwargs):
        with _ENTRY_WRITES:
            return operation(*args, **kwargs)
    return run


def entry_revision(meta, body):
    snapshot = json.dumps([meta, body], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(snapshot.encode("utf-8")).hexdigest()


@serialize_entry_write
def write_entry(root, entry_id, meta, body, path=None):
    """path 显式传入时原地覆盖（PUT 不得因 type/date 变化把文件搬走）。

    覆盖已有文件前，先把旧文件字节级快照进 _derived/history/<id>/（契约 §4.11）。
    """
    if path is None:
        path = path_for(root, entry_id, meta.get("type") or "incident", meta.get("date") or "")
    if os.path.isfile(path):
        snapshot_history(root, entry_id, path)
    atomic_write(path, render_document(meta, body))
    return path



def log_error(message):
    sys.stderr.write("ERROR store: %s\n" % message)
    sys.stderr.flush()



# ------------------------------------------------------------ 路径与 id

def path_for(root, entry_id, type_="incident", date_str=""):
    rel = TYPE_DIRS.get(type_ or "incident", TYPE_DIRS["incident"])
    parts = [root, rel]
    if (type_ or "incident") in DATED_TYPES:
        year = (date_str or time.strftime("%Y-%m-%d"))[0:4]
        month = (date_str or time.strftime("%Y-%m-%d"))[5:7]
        parts += [year, month]
    parts.append("%s.md" % entry_id)
    return os.path.join(*parts)


def iter_md_files(root):
    """递归列出 vault 里的 .md。

    跳过隐藏目录，以及 vault 根下的 99-attachments / _trash / _derived —— 排除
    按「路径首段」判断（<vault>/_derived/...），不做名称包含匹配，避免误伤
    名字里带 _derived 的普通目录。
    """
    if not os.path.isdir(root):
        return
    root = os.path.abspath(root)
    excluded_roots = set(os.path.join(root, name) for name in TOP_LEVEL_EXCLUDED)
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            d for d in dirnames
            if not d.startswith(".")
            and os.path.join(os.path.abspath(dirpath), d) not in excluded_roots
        )
        for name in sorted(filenames):
            if name.startswith(".") or not name.endswith(".md"):
                continue
            yield os.path.join(dirpath, name)


def iter_ids(root):
    for path in iter_md_files(root):
        yield os.path.basename(path)[:-3], path


def count_entries(root):
    return sum(1 for _ in iter_md_files(root))


def find_path(root, entry_id):
    if not entry_id or not ID_RE.match(entry_id):
        return None
    for name, path in iter_ids(root):
        if name == entry_id:
            return path
    return None


def slugify(text, limit=40):
    ascii_text = unicodedata.normalize("NFKD", str(text or ""))
    buf = []
    for ch in ascii_text.lower():
        if ch.isalnum() and ord(ch) < 128:
            buf.append(ch)
        elif ch in " -_/":
            buf.append("-")
    slug = re.sub(r"-+", "-", "".join(buf)).strip("-")
    if not slug:
        slug = "entry-" + hashlib.sha1(str(text or "").encode("utf-8")).hexdigest()[:6]
    return slug[:limit].strip("-") or "entry"


def truthy(value):
    """front-matter 里的布尔（YAML 子集只存字符串）：true/1/yes/on 都算真。"""
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in ("true", "1", "yes", "on", "是")


def pinned_value(value):
    """pinned 写回时统一存成小写字符串，读的时候用 truthy 归一。"""
    return "true" if truthy(value) else "false"


def make_id(root, date_str, title, type_="incident"):
    base = "%s-%s" % (date_str, slugify(title))
    if find_path(root, base) is None:
        return base
    for n in range(2, 200):
        candidate = "%s-%d" % (base, n)
        if find_path(root, candidate) is None:
            return candidate
    return "%s-%s" % (base, hashlib.sha1(("%f" % time.time()).encode()).hexdigest()[:8])



from .store_audit import AUDIT_LIMIT, STALE_DAYS, audit, normalize_title
from .store_history import (HISTORY_KEEP, HISTORY_TS, atomic_write_bytes, history_dir,
                            history_path, list_history, snapshot_history)
from .store_links import (BACKLINK_LIMIT, CODE_SPAN_RE, FENCE_RE, SHELL_CHARS, WIKI_RE,
                          _entry_index, _strip_code, backlinks, link_targets, outgoing_links,
                          resolve_link)
from .store_listing import (as_list, body_chars, excerpt, folder_matches, list_entries,
                            list_entries_page, summarize, verify_reason)
from .store_templates import (BUILTIN_TEMPLATES, TEMPLATE_NAME_RE, ensure_templates,
                              list_templates, read_template, templates_dir, valid_template_name)
from .store_todos import (CODE_FENCE_RE, TODO_LIMIT, TODO_RE, _todo_lines, extract_todos)
from .store_trash import list_trash, resolve_trash_path, restore_from_trash, trash_entry
