"""session.json -> 规则版复盘草稿（契约 §6，纯规则、无 AI）。"""

import re

from .transcript import redact

__all__ = ["build_review", "classify_cmd"]

# (正则, 优先级, 证据族, 说明) —— 每行只取第一条命中的规则
_EVIDENCE_RULES = (
    (re.compile(r"(?i)no space left on device"), 10, "disk_full", "证明写入失败：磁盘/分区空间耗尽"),
    (re.compile(r"(?i)(?:out of memory|oom[-_ ]?kill|killed process)"), 10, "oom", "证明内存耗尽并触发 OOM killer"),
    (re.compile(r"(?i)\binode\b.*?\b(?:9\d|100)%"), 9, "inode", "证明 inode 耗尽，新文件无法创建"),
    (re.compile(r"(?i)address already in use"), 9, "port_busy", "证明端口已被其它进程占用"),
    (re.compile(r"(?i)nginx: \[emerg\]"), 9, "nginx_conf", "证明 nginx 配置语法错误"),
    (re.compile(r"(?i)(?:502 bad gateway|504 gateway time-?out)"), 8, "upstream", "证明上游服务不可用或超时"),
    (re.compile(r"(?i)(?:failed to start|job for .+ failed|active:\s+failed)"), 8, "svc_failed", "证明服务启动失败"),
    (re.compile(r"^\s*\S+\s+\S+\s+\S+\s+\S+\s+100\s*%\s+\S"), 8, "disk_pct_full",
     "证明某个挂载点使用率已达 100%"),
    (re.compile(r"(?i)connection refused"), 8, "refused", "证明目标端口未监听或连接被拒"),
    (re.compile(r"^\s*\S+\s+\S+\s+\S+\s+\S+\s+9\d\s*%\s+\S"), 7, "disk_pct_high",
     "证明某个挂载点使用率接近上限（>=90%）"),
    (re.compile(r"(?i)(?:timed out|timeout)"), 6, "timeout", "证明请求或命令超时"),
    (re.compile(r"(?i)(?:permission denied|access is denied)"), 6, "denied", "证明权限不足"),
    (re.compile(r"(?i)no such file or directory"), 6, "enoent", "证明路径或文件不存在"),
    (re.compile(r"(?i)load average"), 5, "load", "记录负载水位"),
    (re.compile(r"(?i)\bLISTEN\b"), 4, "listen", "证明端口处于监听状态"),
    (re.compile(r"(?i)\b(?:error|fatal|refused)\b"), 3, "error", "错误输出，需人工复核"),
)

_TITLES = {
    "disk_full": "疑似：磁盘空间耗尽",
    "inode": "疑似：磁盘 inode 被打满",
    "oom": "疑似：内存耗尽（OOM Killer）",
    "port_busy": "疑似：端口被占用导致服务起不来",
    "nginx_conf": "疑似：nginx 配置错误",
    "upstream": "疑似：上游服务返回 5xx",
    "svc_failed": "疑似：服务启动失败",
    "refused": "疑似：目标端口不可达（Connection refused）",
    "disk_pct_full": "疑似：磁盘空间耗尽",
    "disk_pct_high": "疑似：磁盘使用率接近打满",
    "timeout": "疑似：请求超时",
    "denied": "疑似：权限不足",
    "enoent": "疑似：文件或路径不存在",
    "load": "疑似：系统负载异常偏高",
    "listen": "待确认：只见端口监听状态，未见故障证据",
    "error": "疑似：命令输出报错（根因待确认）",
}

_CHANGE_HEADS = frozenset([
    "rm", "mv", "cp", "chmod", "chown", "chattr", "mkdir", "rmdir", "touch", "tee",
    "truncate", "ln", "kill", "pkill", "killall", "reboot", "shutdown", "halt",
    "poweroff", "useradd", "usermod", "userdel", "groupadd", "groupdel", "passwd",
    "iptables", "ip6tables", "firewall-cmd", "ufw", "mount", "umount", "mkfs",
    "fdisk", "parted", "swapon", "swapoff", "dd", "sed", "vi", "vim", "nano",
    "emacs", "crontab", "sysctl", "setenforce", "setsebool",
])
_READ_HEADS = frozenset(["cat", "echo", "printf", "grep", "egrep", "less", "more",
                         "tail", "head", "awk", "sort", "find", "wc"])
_CHANGE_PAT = {
    "systemctl": r"\b(?:restart|start|stop|reload|enable|disable|mask|unmask|daemon-reload|reset-failed)\b",
    "service": r"\b(?:restart|start|stop|reload|enable|disable)\b",
    "docker": r"\b(?:restart|stop|rm|rmi|run|kill|prune|start|update|volume|network)\b",
    "kubectl": r"\b(?:apply|delete|edit|scale|patch|drain|cordon|set|rollout)\b",
    "nginx": r"(?:-s\s+(?:reload|stop|quit)|restart|reload)",
    "iptables": r"(?:-A|-I|-D|-F|-P|--add-|--remove-|--reload|--permanent)",
    "firewall-cmd": r"(?:--add-|--remove-|--reload|--permanent)",
    "yum": r"\b(?:install|remove|erase|update|upgrade|autoremove)\b",
    "dnf": r"\b(?:install|remove|erase|update|upgrade|autoremove)\b",
    "pip": r"\b(?:install|uninstall)\b",
    "rpm": r"\s(?:-i|-U|-e|--install|--upgrade|--erase)\b",
    "sed": r"\s-i",
}
_DEFAULT_CHANGE = re.compile(r"\b(?:restart|start|stop|reload|install|remove|delete|drop)\b")


def _fold(cmd):
    body = cmd.strip()
    for pre in ("sudo ", "env ", "time ", "nohup "):
        while body.startswith(pre):
            body = body[len(pre):].strip()
    return body


def _head(cmd):
    tokens = cmd.split()
    return tokens[0].lower() if tokens else ""


def classify_cmd(cmd):
    """把一条命令归为 inspect（只读检查）或 change（变更）。"""
    body = _fold(cmd if isinstance(cmd, str) else "")
    head = _head(body)
    if not head:
        return "inspect"
    low = body.lower()
    if head in _CHANGE_PAT:
        if head == "sed":
            return "change" if re.search(r"\s-i", low) else "inspect"
        return "change" if re.search(_CHANGE_PAT[head], low) else "inspect"
    if head in _READ_HEADS:
        if head == "find" and re.search(r"-delete|-exec\s+rm", low):
            return "change"
        if ">" in low and not re.search(r">\s*/dev/null", low):
            return "change"
        return "inspect"
    if head in _CHANGE_HEADS:
        return "change"
    if _DEFAULT_CHANGE.search(low) and head not in ("journalctl", "grep", "cat"):
        return "change"
    return "inspect"


_HEADER_RE = re.compile(
    r"(?i)^(?:Filesystem|Use%|total\b|Active:|PID\b|USER\b|Status\b|Command\b"
    r"|-{3,}|\+[-+]+\+|={3,})"
)


def _brief(text, limit=60):
    """取输出的第一行有效内容，跳过表头与分隔线。"""
    if not text:
        return ""
    fallback = ""
    for line in text.split("\n"):
        flat = " ".join(line.split())
        if not flat:
            continue
        if not fallback:
            fallback = flat
        if _HEADER_RE.search(flat) or set(flat) <= set("-+ |"):
            continue
        return flat[:limit]
    return fallback[:limit]


def build_review(session):
    """session 对象 -> 契约 §6 的 review 对象（永不抛异常）。"""
    if not isinstance(session, dict):
        session = {}
    meta = session.get("session") or {}
    events = session.get("events") or []
    gaps = session.get("gaps") or []

    cmds = []
    outs = []
    for event in events:
        if not isinstance(event, dict):
            continue
        if event.get("kind") == "cmd":
            cmds.append(event)
        elif event.get("kind") == "out":
            outs.append(event)
    out_by_ref = {}
    for event in outs:
        ref = event.get("ref")
        if ref is not None and ref not in out_by_ref:
            out_by_ref[ref] = event
    by_seq = {}
    for event in cmds:
        by_seq[event.get("seq")] = event

    timeline = []
    for cmd in cmds:
        out = out_by_ref.get(cmd.get("seq"))
        brief = _brief(out.get("text") if out else "")
        text = cmd.get("text") or ""
        timeline.append({"seq": cmd.get("seq"), "host": cmd.get("host"),
                         "text": (text + " -> " + brief) if brief else text})

    phases = []
    for cmd in cmds:
        kind = classify_cmd(cmd.get("text") or "")
        if phases and phases[-1]["kind"] == kind:
            phases[-1]["seqs"].append(cmd.get("seq"))
        else:
            phases.append({"kind": kind, "seqs": [cmd.get("seq")], "label": ""})
    for phase in phases:
        heads = []
        for seq in phase["seqs"]:
            head = _head(cmd_text(by_seq.get(seq)))
            if head and head not in heads:
                heads.append(head)
        phase["label"] = ("检查" if phase["kind"] == "inspect" else "变更")
        if heads:
            phase["label"] += "（%s）" % "/".join(heads[:3])

    picked = []
    for event in outs:
        text = event.get("text") or ""
        for line in text.split("\n"):
            stripped = line.strip()
            if not stripped:
                continue
            for pattern, prio, family, why in _EVIDENCE_RULES:
                if pattern.search(stripped):
                    picked.append((prio, event.get("seq") or 0, stripped, why, family))
                    break
    picked.sort(key=lambda item: (-item[0], item[1]))
    evidence = []
    families = []
    for _prio, seq, line, why, family in picked:
        if family in families:
            continue
        families.append(family)
        evidence.append({"seq": seq, "excerpt": redact(line)[:300], "why": why})
        if len(evidence) >= 5:
            break

    changes = []
    for cmd in cmds:
        text = cmd.get("text") or ""
        if classify_cmd(text) == "change":
            changes.append({"seq": cmd.get("seq"), "cmd": text})

    unknowns = []
    if not any(event.get("ts") for event in events):
        unknowns.append("时间未知，按命令顺序还原")
    if gaps:
        unknowns.append("%d 段文本无提示符，无法归属到具体命令（见 gaps）" % len(gaps))
    hosts = meta.get("hosts") or []
    if len(hosts) > 1:
        unknowns.append("跨 %d 个主机/层级，主机之间的因果关系未自动验证" % len(hosts))
    if not changes:
        unknowns.append("未识别到明确的变更命令")
    if any("long" in (event.get("flags") or []) for event in outs):
        unknowns.append("存在超长输出，已按原样保留但未逐行复核")
    if not evidence:
        unknowns.append("输出中未见明确故障特征，标题为占位待确认")

    if families and families[0] in _TITLES:
        title = _TITLES[families[0]]
    elif not outs:
        title = "待确认：转录中没有命令输出"
    else:
        title = "待确认：转录中未见明确故障证据"

    return {
        "title": title,
        "timeline": timeline,
        "phases": phases,
        "evidence": evidence,
        "changes": changes,
        "unknowns": unknowns,
        "stats": {
            "cmds": len(cmds),
            "outputs": len(outs),
            "hosts": len(hosts),
            "gaps": len(gaps),
        },
    }


def cmd_text(event):
    return (event or {}).get("text") or ""
