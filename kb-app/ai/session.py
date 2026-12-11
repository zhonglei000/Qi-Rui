"""AI 长会话存储：<KB_STATE_DIR>/ai-sessions/<sid>.json（只留最近 6 轮）。

- 会话文件绝不写进 vault：目录只由 KB_STATE_DIR 决定（缺省 /var/lib/kb，与
  server.security / folder_registry 同一口径），root 参数只用于调用方对称，不参与定位。
- 写入走「同目录临时文件 + os.replace」：并发读到的永远是完整 JSON。
- turn 是本会话累计轮次（turns 被裁到 6 轮后仍然单调递增），前端据此显示「第 N 轮」。
"""

import json
import os
import secrets
import tempfile
import threading
import time

DEFAULT_STATE_DIR = "/var/lib/kb"
STATE_DIR_ENV = "KB_STATE_DIR"
DIR_NAME = "ai-sessions"
MAX_TURNS = 6
MAX_BYTES = 256 * 1024
SID_HEX = 16
MAX_Q_CHARS = 2000
MAX_ANSWER_CHARS = 12000

_LOCK = threading.RLock()


def state_dir():
    base = os.environ.get(STATE_DIR_ENV) or DEFAULT_STATE_DIR
    return os.path.join(os.path.abspath(base), DIR_NAME)


def new_id():
    return secrets.token_hex(SID_HEX // 2)


def valid_id(sid):
    """sid 只接受 16 位小写 hex：挡住 "../x" 之类的路径穿越，也挡住外部脏输入。"""
    if not isinstance(sid, str) or len(sid) != SID_HEX:
        return False
    return all(ch in "0123456789abcdef" for ch in sid)


def path_for(sid):
    return os.path.join(state_dir(), sid + ".json")


def load(root, sid):
    """读会话；sid 非法、文件缺失、JSON 损坏、形状不对一律 None（不让 /api/ai/ask 500）。"""
    if not valid_id(sid):
        return None
    try:
        with open(path_for(sid), "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    turns = [t for t in (data.get("turns") or []) if isinstance(t, dict)][-MAX_TURNS:]
    try:
        count = int(data.get("turn") or 0)
    except (TypeError, ValueError):
        count = 0
    return {"id": sid, "updated": data.get("updated") or 0,
            "turns": turns, "turn": max(count, len(turns))}


def append(root, sid, turn):
    """追加一轮并落盘，返回实际使用的 sid（sid 缺失/非法/文件不存在则新建）。"""
    with _LOCK:
        data = load(root, sid)
        if data is None:
            sid = new_id()
            data = {"id": sid, "updated": 0, "turns": [], "turn": 0}
        payload = {"id": sid, "updated": int(time.time()),
                   "turns": data["turns"] + [_clean(turn)],
                   "turn": data["turn"] + 1}
        payload["turns"] = payload["turns"][-MAX_TURNS:]
        while len(payload["turns"]) > 1 and len(_dumps(payload)) > MAX_BYTES:
            payload["turns"].pop(0)  # 单轮过大时先丢最旧，保住最新一轮现场
        _write(sid, payload)
        return sid


def _clean(turn):
    """只留契约里的字段，并给单轮加上界，避免一次问答把文件顶爆。"""
    turn = turn if isinstance(turn, dict) else {"q": str(turn or "")}
    cites = []
    for item in turn.get("cites") or []:
        if not isinstance(item, dict):
            continue
        cites.append({"id": str(item.get("id") or ""),
                      "title": str(item.get("title") or ""),
                      "version": str(item.get("version") or ""),
                      "mtime": int(item.get("mtime") or 0)})
    return {
        "q": str(turn.get("q") or "")[:MAX_Q_CHARS],
        "answer": str(turn.get("answer") or "")[:MAX_ANSWER_CHARS],
        "cites": cites,
        "ids": [str(i) for i in (turn.get("ids") or []) if isinstance(i, str)],
        "missing": [str(m) for m in (turn.get("missing") or []) if isinstance(m, str)],
        "at": int(turn.get("at") or time.time()),
    }


def _dumps(payload):
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _write(sid, payload):
    directory = state_dir()
    os.makedirs(directory, mode=0o700, exist_ok=True)
    fd, temp_path = tempfile.mkstemp(prefix=sid + ".", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(_dumps(payload))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, os.path.join(directory, sid + ".json"))
    except Exception:
        try:
            os.unlink(temp_path)
        except OSError:
            pass
        raise
