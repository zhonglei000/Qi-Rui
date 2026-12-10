"""转录 -> session.json（契约 §5）。

流水线：清洗（ANSI/回车进度条/分页符/行尾空白）-> 边界遮罩（heredoc/续行）
-> 提示符统计学习 -> 事件切分 -> 主机栈（ssh/exit/su/docker exec）-> 打码。

无时间戳时 ts 一律为 None，绝不编造时间。
"""

import hashlib
import re
from datetime import date

from . import prompt as _prompt

__all__ = ["parse_transcript", "clean_line", "redact", "boundary_mask", "REDACTED"]

REDACTED = "<REDACTED>"
LONG_OUTPUT_LINES = 100
EXCERPT = 300

_RE_ANSI = re.compile(
    r"\x1b\[[0-9;?]*[A-Za-z]"
    r"|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"
    r"|\x1b[()][A-Za-z0-9]"
    r"|\x1b[@-Z\\^_]"
)
_RE_PAGER = re.compile(r"(?:--More--(?:\(\d+%\))?|--\(more \d+%\)--|\(END\))", re.IGNORECASE)
_RE_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_RE_TS_DATE = re.compile(r"^\s*\[?(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2}:\d{2})\]?\s*")
_RE_TS_TIME = re.compile(r"^\s*\[(\d{1,2}:\d{2}:\d{2})\]\s*")
_RE_ERROR_HINT = re.compile(
    r"(?i)\b(?:error|errors|failed|failure|fatal|cannot|can't|unable|denied|refused"
    r"|not found|no such file|timed out|timeout|traceback|exception|no space left)\b"
)
_RE_HEREDOC = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")

_RE_PW_PROMPT = re.compile(r"(?i)(?:password|passphrase|passwd|口令|密码)[^:：\n]{0,40}[:：]\s*$")
_RE_PW_LONG = re.compile(r"(?i)(--password(?:=|\s+))(\S+)")
_RE_PW_SHORT = re.compile(r"(?i)(\s-p)('[^']*'|\"[^\"]*\"|[^\s'\"]+)")
_RE_SECRET = re.compile(
    r"(?i)\b([A-Za-z0-9_.\-]*(?:token|secret|passwd|password|api[_-]?key|credential)[A-Za-z0-9_.\-]*)"
    r"(\s*[=:]\s*)(\S+)"
)

_CONT_TAILS = ("\\", "|", "&&", "||")
_RE_DOCKER_EXEC = re.compile(r"^\s*docker\s+exec\b")
_RE_KUBECTL_EXEC = re.compile(r"^\s*kubectl\s+exec\b")
_SSH_VALUE_FLAGS = frozenset(["-p", "-i", "-o", "-l", "-F", "-c", "-L", "-R", "-D",
                              "-J", "-b", "-m", "-e", "-P", "-W", "-S"])
_EXEC_VALUE_FLAGS = frozenset(["-u", "--user", "-e", "--env", "-w", "--workdir", "-c",
                               "--context", "-n", "--namespace", "-p", "--pod", "--name",
                               "-f", "--file"])
_SU_VALUE_FLAGS = frozenset(["-c", "--command", "-s", "--shell", "-g", "--group"])
_SU_DROP = frozenset(["-", "-l", "--login", "-p", "--preserve-environment", "-m"])
_FOLD_PREFIXES = ("sudo ", "env ", "time ", "nohup ")


def clean_line(raw):
    """清洗一行：ANSI、回车进度条（保留最后一次）、分页符、控制字符、行尾空白。"""
    line = _RE_ANSI.sub("", raw)
    if "\r" in line:
        chunks = line.split("\r")
        keep = chunks[-1]
        if not keep.strip():
            keep = ""
            for chunk in reversed(chunks):
                if chunk.strip():
                    keep = chunk
                    break
        line = keep
    line = _RE_PAGER.sub("", line)
    line = _RE_CTRL.sub("", line)
    return line.rstrip()


def _pw_short(match):
    value = match.group(2)
    if value.isdigit() and len(value) <= 5:
        return match.group(0)
    return match.group(1) + REDACTED


def _scrub(line):
    line = _RE_PW_LONG.sub(lambda m: m.group(1) + REDACTED, line)
    line = _RE_PW_SHORT.sub(_pw_short, line)
    return _RE_SECRET.sub(lambda m: m.group(1) + m.group(2) + REDACTED, line)


def _tight_token(line):
    """整行就是单个无空格 token，且不像提示符行（口令回显的典型形态）。"""
    body = line.strip()
    if not body or len(body.split()) != 1:
        return False
    return _prompt.analyse(body) is None


def redact(text):
    """打码：提示行之后的行、提示行紧邻的上一行、-p明文、--password=、token/secret 值。

    口令既可能回显在 Password: 之后，也可能因为粘贴顺序错乱出现在提示行之前，
    所以两侧都要处理。
    """
    if not text:
        return text
    lines = text.split("\n")
    total = len(lines)
    masked = [False] * total
    prompts = [bool(_RE_PW_PROMPT.search(line)) for line in lines]
    for i, line in enumerate(lines):
        if i and prompts[i - 1] and line.strip():
            masked[i] = True
        elif i + 1 < total and prompts[i + 1] and _tight_token(line):
            masked[i] = True
    out = []
    for i, line in enumerate(lines):
        out.append(REDACTED if masked[i] else _scrub(line))
    return "\n".join(out)


def _unclosed_quote(line):
    for quote in ("'", '"'):
        total = 0
        for i, ch in enumerate(line):
            if ch == quote and (i == 0 or line[i - 1] != "\\"):
                total += 1
        if total % 2:
            return True
    return False


def _open_cont(line):
    body = line.rstrip()
    if not body:
        return False
    for tail in _CONT_TAILS:
        if body.endswith(tail):
            return True
    return _unclosed_quote(body)


def boundary_mask(lines, model=None):
    """0=普通行, 1=heredoc 体内, 2=续行体内。二者都归属于所属命令。

    model 为 None 时只识别 heredoc（提示符学习阶段用，避免把输出行的引号、
    竖线误判成续行）；给了 model 才追加续行识别，且只从提示符行起算。
    """
    n = len(lines)
    mask = [0] * n
    i = 0
    while i < n:
        m = _RE_HEREDOC.search(lines[i])
        if m:
            delim = m.group(2)
            j = i + 1
            while j < n:
                body = lines[j].strip()
                mask[j] = 1
                if body == delim or body.rstrip(";") == delim:
                    break
                j += 1
            i = j + 1
            continue
        if model is not None and model.template:
            if model.match(_split_ts(lines[i])[1]) is not None:
                j = i + 1
                while j < n and _open_cont(lines[j - 1]):
                    mask[j] = 2
                    j += 1
                i = j
                continue
        i += 1
    return mask


def _split_ts(line):
    m = _RE_TS_DATE.match(line)
    if m:
        return m.group(1) + "T" + m.group(2), line[m.end():]
    m = _RE_TS_TIME.match(line)
    if m:
        return m.group(1), line[m.end():]
    return None, line


def _first_positional(tokens, value_flags):
    i = 0
    n = len(tokens)
    while i < n:
        tok = tokens[i]
        if tok == "--":
            i += 1
            continue
        if tok in value_flags:
            i += 2
            continue
        if tok.startswith("-") and tok != "-":
            i += 1
            continue
        return tok
    return None


def _ssh_target(cmd):
    target = _first_positional(cmd.split()[1:], _SSH_VALUE_FLAGS)
    if not target:
        return None
    return target.split("@")[-1] or None


def _su_target(cmd):
    tokens = [t for t in cmd.split()[1:] if t not in _SU_DROP]
    return _first_positional(tokens, _SU_VALUE_FLAGS) or "root"


def _nested(stack, base, label):
    parent = stack[-1] if stack else base
    return "%s>%s" % (parent, label) if parent else label


def _apply_host_ops(cmd, stack, base):
    """ssh 入栈 / exit 出栈 / su 与容器 exec 记一层嵌套。"""
    c = cmd.strip()
    for pre in _FOLD_PREFIXES:
        while c.startswith(pre):
            c = c[len(pre):].strip()
    if c in ("exit", "logout") or c.endswith("@logout") or c.endswith(" exit"):
        if stack:
            stack.pop()
        return
    if c == "ssh" or c.startswith("ssh "):
        target = _ssh_target(c)
        if target:
            stack.append(target)
        return
    if c == "su" or c.startswith("su ") or c.startswith("su\t"):
        stack.append(_nested(stack, base, "su:" + _su_target(c)))
        return
    if _RE_DOCKER_EXEC.match(c):
        name = _first_positional(c.split()[2:], _EXEC_VALUE_FLAGS)
        if name:
            stack.append(_nested(stack, base, "docker:" + name))
        return
    if _RE_KUBECTL_EXEC.match(c):
        name = _first_positional(c.split()[2:], _EXEC_VALUE_FLAGS)
        if name:
            stack.append(_nested(stack, base, "kubectl:" + name))


def _new_id(text, started):
    digest = hashlib.sha1(text.encode("utf-8", "replace")).hexdigest()[:4]
    day = started[:10] if started and re.match(r"\d{4}-\d{2}-\d{2}", started[:10]) else None
    return "%s-%s" % (day or date.today().isoformat(), digest)


def parse_transcript(text):
    """转录文本 -> 契约 §5 的 session 对象。"""
    if not isinstance(text, str):
        text = "" if text is None else str(text)
    raw = text.replace("\r\n", "\n").split("\n")
    lines = [clean_line(item) for item in raw]
    bodies = [_split_ts(line)[1] for line in lines]
    model = _prompt.learn_prompt(bodies, boundary_mask(lines))
    mask = boundary_mask(lines, model)

    events = []
    gaps = []
    stack = []
    state = {"base": None, "seq": 0, "cur": None, "out_ts": None}
    out_buf = []
    gap_buf = []

    def host_now():
        if stack:
            return stack[-1]
        return state["base"] or "local"

    def flush_gap():
        if gap_buf:
            body = "\n".join(gap_buf).strip()
            if body:
                gaps.append({"text": redact(body)[:EXCERPT], "reason": "no_prompt"})
            del gap_buf[:]

    def flush_out():
        cur = state["cur"]
        body = "\n".join(out_buf).strip("\n")
        del out_buf[:]
        if cur is None or not body.strip():
            return
        total = body.count("\n") + 1
        flags = []
        if total >= LONG_OUTPUT_LINES:
            flags.append("long")
        if _RE_ERROR_HINT.search(body):
            flags.append("error_hint")
        state["seq"] += 1
        events.append({"seq": state["seq"], "host": cur["host"], "kind": "out",
                       "ref": cur["seq"], "text": redact(body), "ts": state["out_ts"],
                       "lines": total, "flags": flags})
        state["out_ts"] = None

    for idx, line in enumerate(lines):
        ts, body = _split_ts(line)
        if mask[idx] == 1 or mask[idx] == 2:
            if state["cur"] is not None:
                state["cur"]["text"] += "\n" + body
            else:
                gap_buf.append(body)
            continue
        if not body.strip():
            if state["cur"] is not None:
                out_buf.append("")
            continue
        match = model.match(body) if model.template else None
        if match is not None:
            flush_gap()
            flush_out()
            if state["base"] is None and match.host:
                state["base"] = match.host
            host = host_now()
            state["seq"] += 1
            cur = {"seq": state["seq"], "host": host, "kind": "cmd",
                   "text": match.cmd, "ts": ts, "flags": []}
            events.append(cur)
            state["cur"] = cur
            _apply_host_ops(match.cmd, stack, state["base"] or "local")
            continue
        if state["cur"] is None:
            gap_buf.append(body)
            continue
        out_buf.append(body)
        if state["out_ts"] is None and ts:
            state["out_ts"] = ts

    flush_out()
    flush_gap()

    referenced = {e["ref"] for e in events if e["kind"] == "out"}
    for event in events:
        if event["kind"] == "cmd":
            event["text"] = redact(event["text"])
            if event["seq"] not in referenced:
                event["flags"].append("empty")

    hosts = []
    for event in events:
        if event["host"] not in hosts:
            hosts.append(event["host"])
    started = None
    for event in events:
        if event.get("ts"):
            started = event["ts"]
            break

    return {
        "session": {
            "id": _new_id(text, started),
            "source": "paste",
            "started": started,
            "hosts": hosts,
        },
        "prompt_template": model.template or "",
        "events": events,
        "gaps": gaps,
    }
