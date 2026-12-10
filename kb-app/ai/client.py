"""AI 客户端：OpenAI 兼容 chat/completions + 预算与 _derived 目录。

配置全部来自环境变量（缺 key 时 enabled=False，端点一律 503）：
  KB_AI_KEY / KB_AI_KEY_FILE（默认 /etc/kb/ai.token）
  KB_AI_BASE（默认 https://api.deepseek.com）、KB_AI_MODEL（默认 deepseek-chat）
  KB_AI_TIMEOUT（默认 20s，测试可调小）、KB_AI_BUDGET（默认 200 次/天）
"""

import json
import os
import time
import urllib.error
import urllib.request

KEY_ENV = "KB_AI_KEY"
KEY_FILE_ENV = "KB_AI_KEY_FILE"
KEY_FILE = "/etc/kb/ai.token"
BASE_ENV = "KB_AI_BASE"
MODEL_ENV = "KB_AI_MODEL"
TIMEOUT_ENV = "KB_AI_TIMEOUT"
BUDGET_ENV = "KB_AI_BUDGET"
DEFAULT_BASE = "https://api.deepseek.com"
DEFAULT_MODEL = "deepseek-chat"
DEFAULT_TIMEOUT = 20.0
DEFAULT_BUDGET = 200
RETRIES = 3
RETRY_BASE = 0.5
TEMPERATURE = 0.2
MAX_TOKENS = 512
DERIVED = "_derived"


class ModelError(Exception):
    def __init__(self, message, detail="", status=0):
        Exception.__init__(self, message)
        self.message = message
        self.detail = detail
        self.status = status


def _env(name, default=""):
    return (os.environ.get(name) or "").strip() or default


def api_key():
    value = _env(KEY_ENV)
    if value:
        return value
    path = _env(KEY_FILE_ENV, KEY_FILE)
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return handle.read().strip()
    except OSError:
        return ""


def base_url():
    return _env(BASE_ENV, DEFAULT_BASE).rstrip("/")


def model_name():
    return _env(MODEL_ENV, DEFAULT_MODEL)


def timeout_seconds():
    try:
        value = float(_env(TIMEOUT_ENV, str(DEFAULT_TIMEOUT)))
    except ValueError:
        return DEFAULT_TIMEOUT
    return value if value > 0 else DEFAULT_TIMEOUT


def enabled():
    return bool(api_key())


def derived_dir(root, *parts):
    path = os.path.join(root, DERIVED, *parts)
    os.makedirs(path, mode=0o700, exist_ok=True)
    for target in (os.path.join(root, DERIVED), path):
        try:
            os.chmod(target, 0o700)
        except OSError:
            pass
    return path


def usage_path(root):
    return os.path.join(derived_dir(root), "usage.jsonl")


def budget_limit():
    try:
        value = int(_env(BUDGET_ENV, str(DEFAULT_BUDGET)))
    except ValueError:
        return DEFAULT_BUDGET
    return value if value > 0 else DEFAULT_BUDGET


def _today():
    return time.strftime("%Y-%m-%d")


def budget_used_today(root):
    used = 0
    try:
        with open(usage_path(root), "r", encoding="utf-8") as handle:
            for line in handle:
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if record.get("day") == _today() and record.get("counted"):
                    used += 1
    except OSError:
        return 0
    return used


def record_usage(root, endpoint, tokens=0, counted=True, ok=True):
    record = {"day": _today(), "ts": round(time.time(), 3), "endpoint": endpoint,
              "tokens": int(tokens or 0), "counted": bool(counted), "ok": bool(ok)}
    path = usage_path(root)
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return record


def budget_exceeded(root):
    return budget_used_today(root) >= budget_limit()


def chat(messages, max_tokens=MAX_TOKENS, temperature=TEMPERATURE):
    key = api_key()
    if not key:
        raise ModelError("AI 未配置", "缺少 KB_AI_KEY 或 " + KEY_FILE)
    payload = json.dumps({
        "model": model_name(), "messages": messages,
        "temperature": temperature, "max_tokens": max_tokens,
    }, ensure_ascii=False).encode("utf-8")
    last = None
    for attempt in range(RETRIES):
        request = urllib.request.Request(
            base_url() + "/chat/completions", data=payload,
            headers={"Content-Type": "application/json",
                     "Authorization": "Bearer " + key},
            method="POST")
        try:
            with urllib.request.urlopen(request, timeout=timeout_seconds()) as response:
                raw = response.read()
            data = json.loads(raw.decode("utf-8"))
            choice = data["choices"][0]
            content = choice["message"]["content"]
            finish = choice.get("finish_reason") if isinstance(choice, dict) else None
            return {"content": content, "usage": data.get("usage") or {},
                    "finish": finish}
        except urllib.error.HTTPError as exc:
            last = ModelError("模型调用失败", "HTTP %s" % exc.code, exc.code)
            if exc.code not in (429, 500, 502, 503, 504):
                raise last
        except (urllib.error.URLError, OSError) as exc:
            last = ModelError("模型调用失败", str(getattr(exc, "reason", exc)))
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            last = ModelError("模型响应不可解析", "%s: %s" % (type(exc).__name__, exc))
        if attempt < RETRIES - 1:
            time.sleep(RETRY_BASE * (2 ** attempt))
    raise last or ModelError("模型调用失败")


BS = chr(92)
NL = chr(10)
TAB = chr(9)
CR = chr(13)


def _escape_raw_controls(text):
    """把字符串字面量里的裸换行/制表符转义——模型常在 JSON 字符串里直接换行，json.loads 会报错。"""
    out = []
    in_str = False
    esc = False
    for ch in text:
        if esc:
            out.append(ch)
            esc = False
            continue
        if ch == BS:
            out.append(ch)
            esc = True
            continue
        if ch == '"':
            in_str = not in_str
            out.append(ch)
            continue
        if in_str and ch == NL:
            out.append(BS + "n")
            continue
        if in_str and ch == CR:
            continue
        if in_str and ch == TAB:
            out.append(BS + "t")
            continue
        out.append(ch)
    return "".join(out)


def parse_json_reply(content):
    text = (content or "").strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1]
        if text.rstrip().endswith("```"):
            text = text.rstrip()[:-3]
    text = text.strip()
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        text = text[start:end + 1]
    try:
        return json.loads(text)
    except ValueError:
        repaired = _escape_raw_controls(text)
        if repaired == text:
            raise
        return json.loads(repaired)
