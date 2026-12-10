"""提示符统计学习：从转录里自己发现提示符模板，而不是硬编码单一正则。

流程
1. 候选：短前缀（<= 48 字符）+ 提示符字符（$ # % > 或 U+276F）+ 其后仍有内容；
2. 模板化：user@host -> <user>@<host>，路径 -> <path>，保留括号与提示符字符；
3. 打分：出现次数 + 分布（覆盖的行区间数）+ 占位符个数；
4. 主模板取分数最高者；其余模板出现次数达到主模板一定比例时一并接受
   （su -、mysql>、127.0.0.1:6379> 这类会话内层级提示符）。
"""

import re

__all__ = ["MARKERS", "PromptMatch", "PromptModel", "analyse", "learn_prompt"]

MARKERS = ("$", "#", "%", ">", "\u276f")
_MARKER_SET = frozenset(MARKERS)
MAX_PREFIX = 48
MAX_LINE = 512
# 前缀以这些字符结尾的多半是输出（重定向、赋值、比较运算），不是提示符
_BAD_PREFIX_TAIL = frozenset("!+=-*<>|&;:,.")

_RE_ANY_MARKER = re.compile("[$#%>\u276f]")
_RE_ALNUM = re.compile(r"[A-Za-z0-9]")
_RE_USER_HOST = re.compile(r"([A-Za-z0-9_.\-]{1,32})@([A-Za-z0-9_.\-]{1,64})")
_RE_COLON_PATH = re.compile(r":(~|/[^\s:]*)")
_RE_WIN_PATH = re.compile(r"[A-Za-z]:\\[^\s>]*")
_RE_BARE_PATH = re.compile(r"(?<![\w<])(~|/)[^\s\]:>]*")


class PromptMatch(object):
    """一行提示符的识别结果。"""

    __slots__ = ("template", "prompt", "cmd", "pos", "user", "host", "path")

    def __init__(self, template, prompt, cmd, pos, user=None, host=None, path=None):
        self.template = template
        self.prompt = prompt
        self.cmd = cmd
        self.pos = pos
        self.user = user
        self.host = host
        self.path = path

    def __repr__(self):
        return "PromptMatch(template=%r, cmd=%r)" % (self.template, self.cmd)


class PromptModel(object):
    """学习结果：主模板 + 被接受的模板集合（同族层级提示符）。"""

    __slots__ = ("template", "accepted", "counts")

    def __init__(self, template, accepted, counts):
        self.template = template
        self.accepted = accepted
        self.counts = counts

    def match(self, line):
        m = analyse(line)
        if m is not None and m.template in self.accepted:
            return m
        return None

    def is_prompt(self, line):
        return self.match(line) is not None

    def __repr__(self):
        return "PromptModel(template=%r, accepted=%d)" % (self.template, len(self.accepted))


def _generalize(prompt_text, caps):
    """把一段提示符文本模板化，并把 user/host/path 收进 caps。"""
    t = prompt_text
    m = _RE_USER_HOST.search(t)
    if m:
        caps["user"] = m.group(1)
        caps["host"] = m.group(2)
        t = t[:m.start()] + "<user>@<host>" + t[m.end():]
    m = _RE_COLON_PATH.search(t)
    if m:
        caps.setdefault("path", m.group(1))
        t = t[:m.start()] + ":<path>" + t[m.end():]
    m = _RE_WIN_PATH.search(t)
    if m:
        caps.setdefault("path", m.group(0))
        t = t[:m.start()] + "<path>" + t[m.end():]
    m = _RE_BARE_PATH.search(t)
    if m:
        caps.setdefault("path", m.group(0))
        t = t[:m.start()] + "<path>" + t[m.end():]
    return t


def analyse(line):
    """把一行解析成候选提示符；不像提示符则返回 None。"""
    if not line:
        return None
    n = len(line)
    if n > MAX_LINE or not _RE_ANY_MARKER.search(line):
        return None
    limit = MAX_PREFIX if n > MAX_PREFIX else n
    for i in range(limit):
        ch = line[i]
        if ch not in _MARKER_SET:
            continue
        prefix = line[:i]
        rest = line[i + 1:]
        if not rest.strip():
            continue
        if prefix:
            if not _RE_ALNUM.search(prefix):
                continue
            if prefix[-1] in _BAD_PREFIX_TAIL:
                continue
            if "  " in prefix or "\t" in prefix:
                continue
        if rest[0] not in " \t":
            # 无空格分隔：只接受 mysql>command 这类「标识符 > 命令」
            if ch != ">" or not prefix or not (prefix[-1].isalpha() or prefix[-1] == "_"):
                continue
        caps = {}
        tmpl = _generalize(prefix + ch, caps)
        if len(tmpl) > MAX_PREFIX + 8:
            continue
        return PromptMatch(tmpl, prefix + ch, rest.strip(), i,
                           caps.get("user"), caps.get("host"), caps.get("path"))
    return None


def _rank_key(item):
    template, idxs = item
    count = len(idxs)
    spread = len({i // 100 for i in idxs})
    holders = template.count("<")
    score = count + 0.25 * spread + 0.05 * holders
    return (-score, -count, template)


def learn_prompt(lines, blocked=None):
    """统计学习主提示符模板。blocked[i] 为真表示该行属于 heredoc/续行体内。"""
    buckets = {}
    for i, line in enumerate(lines):
        if blocked is not None and i < len(blocked) and blocked[i]:
            continue
        m = analyse(line)
        if m is None:
            continue
        buckets.setdefault(m.template, []).append(i)
    if not buckets:
        return PromptModel(None, frozenset(), {})
    ranked = sorted(buckets.items(), key=_rank_key)
    main = ranked[0][0]
    main_count = len(ranked[0][1])
    accepted = {main}
    for template, idxs in ranked[1:]:
        bare = len(template) <= 2 and "<" not in template
        need = max(3.0, 0.5 * main_count) if bare else max(2.0, 0.2 * main_count)
        if len(idxs) >= need:
            accepted.add(template)
    return PromptModel(main, frozenset(accepted), {t: len(v) for t, v in ranked})
