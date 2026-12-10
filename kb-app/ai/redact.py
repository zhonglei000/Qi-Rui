"""发送前脱敏：内网 IP / 域名 / 口令串 / 手机号 / 工单号 -> 占位符。

扩面：云 AccessKey、私钥块、JWT、认证头（Authorization/Cookie/Bearer）、
键值口令、邮箱、身份证、银行卡、24 位以上十六进制串、URL query 值（只保留键名）。
占位符统一 <KIND-n>（沿用既有 mapping 机制），同一原文复用一个占位符，保证唯一。

外发总开关：KB_AI_DISABLED 为真值，或 /var/lib/kb/ai.disabled 存在（KB_AI_DISABLED_FILE 可改路径）。

映射写 _derived/redact.map.json（600）；日志与响应里只出现占位符。
"""

import json
import os
import re

from . import client

DISABLED_ENV = "KB_AI_DISABLED"
DISABLED_FILE_ENV = "KB_AI_DISABLED_FILE"
DISABLED_FILE = "/var/lib/kb/ai.disabled"
DISABLED_TRUTHY = ("1", "true", "yes", "on", "disabled")

PLACEHOLDER = re.compile(r"<[A-Z]+-\d+>")

# 私钥块最先吃掉：块内的 base64 会命中长串/十六进制规则，先整体替换
PRIVATE_KEY = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----")
ACCESS_KEY = re.compile(r"\b(?:AKIA[0-9A-Z]{16}|LTAI[0-9A-Za-z]{12,20})\b")
JWT = re.compile(r"\beyJ[A-Za-z0-9_\-]{5,}\.[A-Za-z0-9_\-]{5,}\.[A-Za-z0-9_\-]{5,}\b")
AUTH_HEADER = re.compile(
    r"(?i)\b(?:authorization|proxy-authorization|x-api-key|x-auth-token|www-authenticate)"
    r"\s*[:=]\s*(?:bearer\s+|basic\s+|token\s+)?[A-Za-z0-9._\-+/=~]{6,}")
COOKIE_HEADER = re.compile(
    r"(?i)\b(?:cookie|set-cookie)\s*[:=]\s*[^\r\n\u3000-\u303f\uff00-\uffef\u4e00-\u9fff]{1,200}")
BEARER = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-+/=]{8,}")
URL_QUERY = re.compile(
    r"(?P<base>[A-Za-z][A-Za-z0-9+.\-]*://[^\s?#\"'<>(){}\[\]\u3000-\u303f\uff00-\uffef\u4e00-\u9fff]*)"
    r"\?(?P<query>[^\s#\"'<>(){}\[\]\u3000-\u303f\uff00-\uffef\u4e00-\u9fff]*)")
EMAIL = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
ID_CARD = re.compile(
    r"(?<!\d)[1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?!\d)")
BANK_CARD = re.compile(r"(?<!\d)\d{16,19}(?!\d)")
HEX_LONG = re.compile(r"\b[0-9a-fA-F]{24,}\b")
IP_INTERNAL = re.compile(
    r"\b(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}"
    r"|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}"
    r"|192\.168\.\d{1,3}\.\d{1,3}"
    r"|127\.\d{1,3}\.\d{1,3}\.\d{1,3})\b")
SECRET = re.compile(
    r"(?i)\b(?:password|passwd|pwd|passphrase|token|secret|api[_-]?key|access[_-]?key"
    r"|secret[_-]?key|private[_-]?key|credential)\s*[=:]\s*[^\s,;\u3000-\u303f\uff00-\uffef\u4e00-\u9fff]+"
    r"|\s-p\S{3,}")
PHONE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
TICKET = re.compile(r"\b[A-Z][A-Z0-9]{1,9}-\d{4,8}\b")
DOMAIN = re.compile(
    r"\b(?:[a-zA-Z0-9](?:[a-zA-Z0-9\-]{0,61}[a-zA-Z0-9])?\.)+"
    r"(?:com|cn|net|org|io|internal|local|lan|top|xyz|info|dev|co)\b")


def disabled_file():
    """总开关文件路径：KB_AI_DISABLED_FILE 覆盖，默认 /var/lib/kb/ai.disabled。"""
    return (os.environ.get(DISABLED_FILE_ENV) or "").strip() or DISABLED_FILE


def ai_disabled():
    """外发总开关是否关闭（环境变量真值，或开关文件存在）。"""
    if (os.environ.get(DISABLED_ENV) or "").strip().lower() in DISABLED_TRUTHY:
        return True
    try:
        return os.path.exists(disabled_file())
    except OSError:
        return False


def disabled_detail():
    return "外发总开关已关闭：删除 " + disabled_file() + " 或取消 " + DISABLED_ENV + " 后恢复"


def message_chars(messages):
    """实际送入模型的字符数（脱敏后 content 长度之和），与 messages 一一对应。"""
    total = 0
    for item in messages or []:
        if isinstance(item, dict):
            total += len(str(item.get("content") or ""))
    return total


def _next_name(mapping, kind):
    used = sum(1 for value in mapping if value.startswith("<" + kind + "-"))
    return "<" + kind + "-" + str(used + 1) + ">"


def _placeholder(mapping, kind, original):
    for placeholder, value in mapping.items():
        if value == original:
            return placeholder
    placeholder = _next_name(mapping, kind)
    mapping[placeholder] = original
    return placeholder


def _replace(text, pattern, kind, mapping, stats):
    def swap(match):
        original = match.group(0)
        if PLACEHOLDER.search(original):  # 已替换过的内容不再套第二层占位符
            return original
        stats["redacted"] = stats.get("redacted", 0) + 1
        return _placeholder(mapping, kind, original)

    return pattern.sub(swap, text)


def _replace_url_query(text, mapping, stats):
    def swap(match):
        parts = []
        for pair in match.group("query").split("&"):
            if not pair:
                continue
            key, sep, value = pair.partition("=")
            if not sep or not value or PLACEHOLDER.fullmatch(value):
                parts.append(pair)
                continue
            stats["redacted"] = stats.get("redacted", 0) + 1
            parts.append(key + "=" + _placeholder(mapping, "URL", value))
        return match.group("base") + "?" + "&".join(parts)

    return URL_QUERY.sub(swap, text)


def redact_text(text, mapping, stats=None):
    """就地往 mapping 里累积「占位符 -> 原文」，返回脱敏文本（顺序敏感）。

    stats（可选）{"redacted": n}：累计替换命中次数，不改返回类型。
    """
    if not text:
        return ""
    count = {"redacted": 0} if stats is None else stats
    text = _replace(text, PRIVATE_KEY, "PRIVATEKEY", mapping, count)
    text = _replace(text, AUTH_HEADER, "AUTH", mapping, count)
    text = _replace(text, COOKIE_HEADER, "COOKIE", mapping, count)
    text = _replace(text, ACCESS_KEY, "AK", mapping, count)
    text = _replace(text, JWT, "JWT", mapping, count)
    text = _replace(text, BEARER, "TOKEN", mapping, count)
    text = _replace_url_query(text, mapping, count)
    text = _replace(text, SECRET, "SECRET", mapping, count)
    text = _replace(text, EMAIL, "EMAIL", mapping, count)
    text = _replace(text, ID_CARD, "IDCARD", mapping, count)
    text = _replace(text, BANK_CARD, "BANKCARD", mapping, count)
    text = _replace(text, HEX_LONG, "HEX", mapping, count)
    text = _replace(text, IP_INTERNAL, "IP", mapping, count)
    text = _replace(text, PHONE, "PHONE", mapping, count)
    text = _replace(text, TICKET, "TICKET", mapping, count)
    text = _replace(text, DOMAIN, "DOMAIN", mapping, count)
    return text


def redact_obj(value, mapping):
    if isinstance(value, str):
        return redact_text(value, mapping)
    if isinstance(value, list):
        return [redact_obj(item, mapping) for item in value]
    if isinstance(value, dict):
        return {key: redact_obj(item, mapping) for key, item in value.items()}
    return value


def save_mapping(root, mapping):
    if not mapping:
        return ""
    path = os.path.join(client.derived_dir(root), "redact.map.json")
    merged = {}
    try:
        with open(path, "r", encoding="utf-8") as handle:
            merged = json.load(handle)
    except (OSError, ValueError):
        merged = {}
    merged.update(mapping)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(merged, handle, ensure_ascii=False, indent=1, sort_keys=True)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return path
