"""已有笔记的「重新排版」：把粘贴时没识别出来的结构补上（CONTRACT §4.8）。

只做结构归一化，不改写任何文字：
  - 列对齐块（用 2+ 空格或 Tab 分列，连续 >=3 行且列数一致）→ GFM 表格
  - ○ / ◯ / ● 等符号项目 → 无序列表
  - 第X部分 / 第X章 / 短冒号行 → 二级标题（并在前面补空行）
  - 标题前缺空行 → 补空行
"""
import re

PART_RE = re.compile(r"^(第[一二三四五六七八九十百]+[部分章节篇]|附[录件])")
NUMBERED_RE = re.compile(r"^\d+(\.\d+){1,3}\s+\S")
BULLET_RE = re.compile(r"^(\s*)[-*•·○◯●◦‣▪▫◆■□※]\s*(.+)$")
SPLIT_RE = re.compile(r"\s{2,}|\t+")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
FENCE = "`"


def _split_row(line):
    return [p.strip() for p in SPLIT_RE.split(line.strip()) if p.strip()]


def _as_table(rows):
    width = max(len(r) for r in rows)
    norm = [r + [""] * (width - len(r)) for r in rows]
    head = norm[0]
    out = ["| " + " | ".join(head) + " |", "| " + " | ".join(["---"] * width) + " |"]
    for row in norm[1:]:
        out.append("| " + " | ".join(cell.replace("|", "\\|") for cell in row) + " |")
    return out



CMD_RE = re.compile(r"^\s*(\$|sudo |[a-zA-Z][a-zA-Z0-9_.-]{1,20}( |$)|-{1,2}[a-zA-Z])")


def _next_nonblank(lines, i):
    for j in range(i + 1, min(len(lines), i + 4)):
        if lines[j].strip():
            return lines[j].strip()
    return ""


def _looks_like_command(line):
    return bool(CMD_RE.match(line or "")) or "://" in (line or "")

def repair_headings(body, aggressive=True):
    """清理假标题，只动结构不动文字。

    1. 反复出现（>=3 次）的 "# xxx" 行、或以 【】[]（） 开头的 "# " 行、或含制表符的行，
       都是脚本里的说明注释被 markdown 当成了 H1：转义成 "反斜杠 + # xxx"，显示不变但不再是标题。
    2. 文档里若有 >=3 个以冒号结尾的 "## 标题"，判定为旧规则误提升，全部降级回普通行。
    """
    lines = (body or "").split(chr(10))
    stats = {"shell_comment": 0, "demoted_colon": 0, "table_hash": 0}
    FENCE = chr(96) * 3
    ESC = chr(92)

    counts = {}
    in_fence = False
    for line in lines:
        if line.strip().startswith(FENCE):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        if line.startswith("# ") and not line.startswith("##"):
            key = line.strip()
            counts[key] = counts.get(key, 0) + 1

    colon_headings = sum(1 for line in lines
                         if line.startswith("## ") and line.rstrip().endswith(("：", ":")))
    demote_colon = aggressive and colon_headings >= 3

    dense_h1 = 0
    in_fence = False
    for i, line in enumerate(lines):
        if line.strip().startswith(FENCE):
            in_fence = not in_fence
            continue
        if in_fence or not line.startswith("#") or line.startswith("##"):
            continue
        nxt = lines[i + 1].strip() if (i + 1) < len(lines) else ""
        if nxt and not PART_RE.match(line.lstrip("#").strip()):
            dense_h1 += 1
    dense_h1 = dense_h1 >= 3

    out = []
    in_fence = False
    for i, line in enumerate(lines):
        if line.strip().startswith(FENCE):
            in_fence = not in_fence
            out.append(line)
            continue
        if in_fence:
            out.append(line)
            continue
        stripped = line.strip()
        if line.startswith("#") and not line.startswith("##"):
            text = line.lstrip("#").strip()
            repeated = counts.get(stripped, 0) >= 3
            marker = text[:1] in ["【", "[", "（", "("]
            shebang = text.startswith("!")
            tabbed = line[1:2] == chr(9) or chr(9) in line
            nxt = lines[i + 1].strip() if (i + 1) < len(lines) else ""
            glued = bool(nxt) and not PART_RE.match(text or "")
            if tabbed:
                out.append(line.replace("#", ESC + "#", 1))
                stats["table_hash"] += 1
                continue
            nxt_nonblank = _next_nonblank(lines, i)
            cmdish = _looks_like_command(nxt_nonblank)
            if shebang or repeated or marker or cmdish or (glued and dense_h1):
                out.append(ESC + line)
                stats["shell_comment"] += 1
                continue
        if demote_colon and line.startswith("## ") and line.rstrip().endswith(("：", ":")):
            out.append(line[3:])
            stats["demoted_colon"] += 1
            continue
        out.append(line)
    return (chr(10)).join(out), stats


CMD_RE = re.compile(
    r"^\s*(\$ |\s*sudo |cat >|sysctl |dnf |yum |systemctl |su -|obd |mysql |rpm |curl |tar |"
    r"mkdir |chmod |chown |ssh |export |echo |grep |awk |sed |find |ls |cd |source |"
    r"if |then |fi |for |do |done |EOF|kubectl |docker |apt |pip )"
)
KV_RE = re.compile(r"^\s*[A-Za-z_][\w.\-]*\s*[=:]\s*\S+$")
CJK_RE = re.compile("[\u4e00-\u9fff]")
COMMENT_RE = re.compile(r"^\s*\\?#")
FENCE_RE = re.compile("^\s*```")


INI_SEC_RE = re.compile(r"^\s*\[[^\]]{1,40}\]\s*$")
KV_ANY_RE = re.compile(r"^\s*[A-Za-z_][\w.\-]*\s*=")
LIMITS_RE = re.compile(r"^\s*[#]?\s*(\*|@)?\s*(soft|hard)\s+[a-z]+\s+\S+")


CMD2_RE = re.compile(r"^\s*(basename|cat|cut|df|dirname|dmesg|du|file|free|getenforce|git|head|id|iostat|journalctl|lsblk|lscpu|mount|netstat|node|nproc|openssl|patch|ps|pwd|python3|realpath|sort|ss|stat|swapon|sysctl|tail|tcpdump|tee|timedatectl|top|tr|umount|uniq|unzip|vmstat|wc|wget|whoami|xargs)(\s|$)")


CMD_SHAPE_RE = re.compile(r"^[a-z][a-z0-9._-]*(?:\s+(?:-{1,2}[a-z0-9_-]+|/[a-z0-9./_-]+))(?!\w)")


SQL_START_RE = re.compile(
    r"^\s*(?:[a-zA-Z_$][a-zA-Z0-9_$]*\s+)?[\"'']?(?:SELECT|INSERT|UPDATE|DELETE|SHOW|DESC|DESCRIBE|CREATE|ALTER|DROP|WITH)\b",
    re.IGNORECASE,
)
SQL_CONT_RE = re.compile(
    r"^\s*(?:FROM|WHERE|AND|OR|GROUP|ORDER|LIMIT|JOIN|LEFT|RIGHT|INNER|OUTER|ON|SET|VALUES|UNION|HAVING|AS|ROUND|COUNT|SUM|MAX|MIN|CASE|WHEN|END|LOG_|MEM_|CPU_|DATA_|SVR_|TENANT_|ZONE)\b",
    re.IGNORECASE,
)
SQL_KEYWORDS = "SELECT|INSERT|UPDATE|DELETE|SHOW|DESC|DESCRIBE|CREATE|ALTER|DROP|WITH"

OUTPUT_LINE_RE = re.compile(r"^[ -~]{3,140}$")
OUTPUT_OK_RE = re.compile(r"(?i)(ok|done|complete|completed|running|deployed|installed|success|successful|failed|active|passed|ready|started|stopped)\s*$")
OUTPUT_TABLE_RE = re.compile(r"^\s*\|.*\|\s*$")


YAML_KEY_RE = re.compile(r"^\s{0,10}[A-Za-z_][A-Za-z0-9_.-]*\s*:(\s|$)")
YAML_ITEM_RE = re.compile(r"^\s{2,}-\s+\S")

def _is_code_line(text):
    """判断一行是否像终端命令 / 配置项（中文只允许出现在行尾注释里）。"""
    stripped = (text or "").strip()
    if not stripped:
        return False
    head = text.split("#", 1)[0]
    has_cjk = bool(CJK_RE.search(head))
    if (CMD_RE.match(text) or CMD2_RE.match(text)) and not has_cjk:
        return True
    if CMD_SHAPE_RE.match(text.split("#", 1)[0].rstrip()) and not has_cjk:
        return True
    if INI_SEC_RE.match(text):
        return True
    if LIMITS_RE.match(text):
        return True
    if (KV_RE.match(text) or KV_ANY_RE.match(text)) and not has_cjk:
        return True
    if OUTPUT_TABLE_RE.match(text) and not CJK_RE.search(text):
        return True
    if OUTPUT_LINE_RE.match(text) and OUTPUT_OK_RE.search(text):
        return True
    yaml_head = text.split("#", 1)[0]
    if YAML_KEY_RE.match(yaml_head) and not CJK_RE.search(yaml_head):
        return True
    if YAML_ITEM_RE.match(yaml_head) and not CJK_RE.search(yaml_head):
        return True
    sql_head = text.split("--", 1)[0]
    if SQL_START_RE.match(sql_head) and not CJK_RE.search(sql_head):
        return True
    if SQL_CONT_RE.match(sql_head) and not CJK_RE.search(sql_head) and ("," in sql_head or "(" in sql_head):
        return True
    if COMMENT_RE.match(text) and not CJK_RE.search(text.split("#", 1)[-1]):
        return True
    return False


FENCE_START_RE = re.compile(chr(96) * 3)
SHDEF_COMMENT_RE = re.compile(r'^#{1,4}' + chr(92) + 's+' + chr(92) + 'S')
SHELL_MARKERS = ('&&', '||', ' | ', '$', 'su -', 'rpm ', 'systemctl', 'dnf ', 'yum ', 'do ', 'done', 'for ', 'fi', 'then', 'fi;', '$(', ' > ', '<<')


def _block_is_command(block):
    first = next((item for item in block if item.strip()), '')
    first = first.lstrip('#').strip()
    head = first.split('#', 1)[0].rstrip()
    if CMD_RE.match(first) or CMD2_RE.match(first):
        return True
    if CMD_SHAPE_RE.match(head):
        return True
    if SQL_START_RE.match(first):
        return True
    return False


def _looks_shell(text):
    return any(marker in text for marker in SHELL_MARKERS)


def fence_code_blocks(body, min_lines=2):
    """把命令、配置、shell 注释、续行整段包进围栏。"""
    src = (body or '').split(chr(10))
    n = len(src)
    in_fence = []
    state = False
    for line in src:
        if FENCE_START_RE.match(line):
            state = not state
            in_fence.append(True)
            continue
        in_fence.append(state)

    def codeish(idx):
        line = src[idx]
        if in_fence[idx]:
            return False
        if _is_code_line(line):
            return True
        if idx > 0 and not in_fence[idx - 1] and src[idx - 1].rstrip().endswith(chr(92)):
            return True
        return False

    is_code = [codeish(i) for i in range(n)]

    def next_code_candidate(idx):
        j = idx + 1
        while j < n and not src[j].strip():
            j += 1
        return j < n and (is_code[j] or SHDEF_COMMENT_RE.match(src[j]) or False)

    for _ in range(6):
        changed = False
        for i in range(1, n):
            if is_code[i] or in_fence[i]:
                continue
            prev, cur = src[i - 1], src[i]
            if not is_code[i - 1] or not cur.strip():
                continue
            cont = (prev.rstrip().endswith(chr(92)) or prev.rstrip().endswith('|')
                    or cur.startswith('  ') or cur.startswith(chr(9))
                    or cur.lstrip().startswith('/') or cur.lstrip().startswith('-f ')
                    or cur.lstrip().startswith('[')
                    or (prev.count(chr(34)) % 2 == 1)
                    or (SQL_CONT_RE.match(cur.strip()) and not prev.rstrip().endswith(';'))
                    or (OUTPUT_LINE_RE.match(cur.strip() or 'x')
                        and any(OUTPUT_OK_RE.search(src[k]) for k in range(i, min(n, i + 5)) if src[k].strip())))
            if cont:
                is_code[i] = True
                changed = True
        if not changed:
            break

    for i in range(n):
        if in_fence[i] or is_code[i] or not SHDEF_COMMENT_RE.match(src[i]):
            continue
        if next_code_candidate(i):
            is_code[i] = True

    out, block = [], []
    stats = {'blocks': 0, 'lines': 0}
    esc_hash = chr(92) + '#'

    def flush():
        nonlocal block
        if not block:
            return
        if len(block) < min_lines and not _block_is_command(block):
            out.extend(block)
            block = []
            return
        joined = chr(10).join(block)
        nonempty = [item for item in block if item.strip()]
        is_output = (bool(nonempty) and not _block_is_command(block)
                     and all(OUTPUT_LINE_RE.match(item.strip()) for item in nonempty)
                     and any(OUTPUT_OK_RE.search(item) or item.strip().startswith('|') for item in nonempty))
        yaml_lines = [l for l in block if l.strip() and YAML_KEY_RE.match(l.split('#', 1)[0])]
        if is_output:
            lang = 'text'
        elif len(yaml_lines) >= 3 and not _block_is_command(block):
            lang = 'yaml'
        elif 'SELECT' in joined.upper():
            lang = 'sql'
        elif _block_is_command(block) or _looks_shell(joined):
            lang = 'bash'
        else:
            lang = 'conf'
        out.append(chr(96) * 3 + lang)
        for item in block:
            out.append(item[1:] if item.startswith(esc_hash) else item)
        out.append(chr(96) * 3)
        stats['blocks'] += 1
        stats['lines'] += len(block)
        block = []

    for i in range(n):
        line = src[i]
        if in_fence[i]:
            flush()
            out.append(line)
            continue
        if is_code[i]:
            block.append(line)
            continue
        if block and not line.strip():
            block.append('')
            continue
        flush()
        out.append(line)
    flush()
    return chr(10).join(out), stats


def demote_list_like_headings(body):
    """把被误提升成标题的单层编号行（1. xxx）退回普通行——那是文档自己的目录项。"""
    out, demoted = [], 0
    for line in (body or "").split(chr(10)):
        if DEMOTE_SINGLE_RE.match(line):
            out.append(line[4:])
            demoted += 1
        else:
            out.append(line)
    return chr(10).join(out), {"demoted_headings": demoted}


BT = chr(96)
INLINE_PATH_RE = re.compile(r"(?<![" + BT + r"\w])(/(?:[\w.@+-]+/)*[\w.@+-]{2,})(?![\w" + BT + r"])")
INLINE_FLAG_RE = re.compile(r"(?<![" + BT + r"\w-])(--[a-z][\w-]{1,20})(?![\w-])")
INLINE_CMD_RE = re.compile(
    r"(?<![" + BT + r"\w])"
    r"((?:df|du|free|top|ps|ss|ls|cat|grep|awk|sed|systemctl|journalctl|sysctl|curl|tar|"
    r"chmod|chown|ssh|scp|kubectl|docker|obd|mysql|rpm|dnf|yum)"
    r"(?:\s+(?:-{1,2}[\w-]+|[a-z][\w./@-]*)){1,3})"
)


def _wrap_outside_code(line, regex):
    parts = line.split(BT)
    for idx in range(0, len(parts), 2):
        parts[idx] = regex.sub(lambda m: BT + m.group(0).rstrip() + BT, parts[idx])
    return BT.join(parts)


def mark_inline_code(line):
    """句子里的命令/路径/参数标成行内代码（只做三类，普通英文单词不动）。"""
    if not line.strip() or line.lstrip().startswith(("#", "|", ">")):
        return line
    if line.count(BT) % 2 or "](" in line:
        return line
    """整行就是命令的，留给代码块，不要切成行内代码。"""
    head = line.split("#", 1)[0].rstrip()
    if CMD_SHAPE_RE.match(head) or CMD_RE.match(line) or CMD2_RE.match(line):
        return line
    out = _wrap_outside_code(line, INLINE_CMD_RE)
    out = _wrap_outside_code(out, INLINE_PATH_RE)
    out = _wrap_outside_code(out, INLINE_FLAG_RE)
    return out


def mark_inline_code_body(body):
    lines = (body or "").split(chr(10))
    out, in_fence, changed = [], False, 0
    for line in lines:
        if line.strip().startswith(BT * 3):
            in_fence = not in_fence
            out.append(line)
            continue
        if in_fence:
            out.append(line)
            continue
        marked = mark_inline_code(line)
        if marked != line:
            changed += 1
        out.append(marked)
    return chr(10).join(out), {"inline_lines": changed}


def reformat(body):
    lines = (body or "").split("\n")
    body, _early_fence = fence_code_blocks(body)
    stats_code_blocks = _early_fence["blocks"]
    stats_code_lines = _early_fence["lines"]
    lines = body.split(chr(10))
    stats = {"tables": 0, "bullets": 0, "headings": 0, "blank_before_heading": 0}
    out = []
    i = 0
    in_fence = False
    while i < len(lines):
        line = lines[i]
        if line.strip().startswith(FENCE):
            in_fence = not in_fence
            out.append(line)
            i += 1
            continue
        if in_fence:
            out.append(line)
            i += 1
            continue

        block, j = [], i
        while j < len(lines):
            cand = _split_row(lines[j])
            if len(cand) >= 2 and lines[j].strip() and not lines[j].lstrip().startswith(("#", "|", ">")):
                block.append(lines[j])
                j += 1
            else:
                break
        if len(block) >= 3:
            rows = [_split_row(b) for b in block]
            widths = {len(r) for r in rows}
            if len(widths) == 1 and widths.pop() >= 2:
                out.extend(_as_table(rows))
                out.append("")
                stats["tables"] += 1
                i = j
                continue

        m_bullet = BULLET_RE.match(line)
        if m_bullet:
            indent = "  " * (len(m_bullet.group(1)) // 2)
            out.append(indent + "- " + m_bullet.group(2).strip())
            stats["bullets"] += 1
            i += 1
            continue

        text = line.strip()
        is_part = bool(PART_RE.match(text))
        is_numbered = bool(NUMBERED_RE.match(text)) and len(text) <= 60
        if (is_part or is_numbered) and not text.startswith("#"):
            if out and out[-1].strip():
                out.append("")
                stats["blank_before_heading"] += 1
            out.append("## " + text)
            stats["headings"] += 1
            out.append("")
            i += 1
            continue

        if HEADING_RE.match(line) and out and out[-1].strip():
            out.append("")
            stats["blank_before_heading"] += 1
        out.append(line)
        i += 1

    text = "\n".join(out)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text, fence_stats = fence_code_blocks(text)
    stats["code_blocks"] = fence_stats["blocks"] + stats_code_blocks
    stats["code_lines"] = fence_stats["lines"]
    text, inline_stats = mark_inline_code_body(text)
    stats["inline_lines"] = inline_stats["inline_lines"]
    return text.strip() + "\n", stats
