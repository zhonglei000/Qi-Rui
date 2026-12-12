#!/usr/bin/env python3
"""ops-kb 认证安全原语（纯标准库）：TOTP / 恢复码 / 登录限速器。

设计要点：
- 路径常量集中在本模块，测试 monkeypatch 即可指向临时目录；
- 时钟统一走 _now()，测试注入假时间即可验证封禁窗口；
- 所有密文比较走 hmac.compare_digest（先 sha256 再比，长度不泄露）；
- 未启用 TOTP（无 totp.secret）时只验密码，避免自锁；setup 写 totp.pending，
  enable 验码通过后才转正为 totp.secret；启用后登录必须密码 + 验证码。
"""

import base64
import hashlib
import hmac
import math
import os
import struct
import tempfile
import threading
import time
import urllib.parse

# ---------------------------------------------------------------- 路径常量
SECRET_DIR = os.environ.get("KB_SECRET_DIR", "/etc/kb")
PASSWORD_FILE = os.environ.get("KB_PASSWORD_FILE", os.path.join(SECRET_DIR, "app.password"))
SESSION_SECRET_FILE = os.environ.get("KB_SESSION_SECRET_FILE", os.path.join(SECRET_DIR, "session.secret"))
# TOTP 在启用时才写入，必须落在服务可写的状态目录（/etc/kb 在 systemd 下只读）
STATE_DIR = "/var/lib/kb"
TOTP_SECRET_FILE = os.path.join(STATE_DIR, "totp.secret")
TOTP_PENDING_FILE = os.path.join(STATE_DIR, "totp.pending")
TOTP_RECOVERY_FILE = os.path.join(STATE_DIR, "totp.recovery")
AI_DISABLED_FILE = "/var/lib/kb/ai.disabled"

# ------------------------------------------------------------------ TOTP 参数
TOTP_STEP = 30
TOTP_DIGITS = 6
TOTP_WINDOW = 1
TOTP_ISSUER = "ops-kb"

# ---------------------------------------------------------------- 限速参数
FAIL_WINDOW = 600          # 10 分钟滑动窗口（秒）
FAIL_LIMIT_PER_IP = 5      # 同 IP 窗口内失败上限
BAN_SECONDS = 900          # 触发后封禁 15 分钟（秒）
GLOBAL_WINDOW = 600        # 全局兜底窗口（秒）
GLOBAL_LIMIT = 20          # 全局窗口内失败上限

RECOVERY_COUNT = 10
RECOVERY_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"


def _now():
    """统一的时钟入口：测试 monkeypatch 本函数即可拨动时间。"""
    return time.time()


# ---------------------------------------------------------------- 私有文件

def _ensure_dir(path):
    directory = os.path.dirname(path) or "."
    if os.path.isdir(directory):
        return
    try:
        os.makedirs(directory, mode=0o700)
    except OSError:
        if not os.path.isdir(directory):
            raise
    try:
        os.chmod(directory, 0o700)
    except OSError:
        pass


def _write_private(path, data):
    """原子写 600 文件：同目录临时文件 -> chmod -> rename。"""
    if isinstance(data, str):
        data = data.encode("utf-8")
    _ensure_dir(path)
    directory = os.path.dirname(path) or "."
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".tmp-")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _read_secret_file(path):
    try:
        with open(path, "rb") as handle:
            return handle.read().decode("utf-8", "replace").strip()
    except OSError:
        return ""


def _unlink(path):
    try:
        os.unlink(path)
    except OSError:
        pass


def read_password():
    """密码文件内容（缺省空串 = 未配置，任何登录都拒绝）。"""
    return _read_secret_file(PASSWORD_FILE)


def session_secret():
    """读取 cookie 签名密钥；缺失或过短时拒绝服务，绝不退回固定密钥。"""
    secret = _read_secret_file(SESSION_SECRET_FILE).encode("utf-8")
    if len(secret) < 32:
        raise RuntimeError(
            "%s 缺失或长度不足（至少 32 字节）；请生成独立随机密钥后重启服务"
            % SESSION_SECRET_FILE
        )
    return secret


def validate_startup_configuration():
    """启动前检查必需凭据，不回显任何密钥或密码内容。"""
    problems = []
    if not read_password():
        problems.append("%s 不存在或为空" % PASSWORD_FILE)
    try:
        session_secret()
    except RuntimeError as exc:
        problems.append(str(exc))
    for path in (PASSWORD_FILE, SESSION_SECRET_FILE):
        try:
            mode = os.stat(path).st_mode & 0o777
        except OSError:
            continue
        if mode & 0o077:
            problems.append("%s 权限过宽（当前 %04o，建议 0600）" % (path, mode))
    return problems


def ct_equal(given, expected):
    """常量时间比较：先 sha256 再 compare_digest，长度差异不进入耗时。"""
    if not isinstance(given, bytes):
        given = str(given).encode("utf-8")
    if not isinstance(expected, bytes):
        expected = str(expected).encode("utf-8")
    return hmac.compare_digest(hashlib.sha256(given).digest(),
                               hashlib.sha256(expected).digest())


def check_password(given):
    """密码校验：未配置密码一律拒绝；比较走 ct_equal -> hmac.compare_digest。"""
    want = read_password()
    if not want:
        return False
    return ct_equal(given or "", want)


# -------------------------------------------------------------------- base32

def b32encode(raw):
    return base64.b32encode(raw).decode("ascii").rstrip("=")


def b32decode(secret):
    text = "".join((secret or "").split()).upper()
    pad = "=" * ((8 - len(text) % 8) % 8)
    return base64.b32decode(text + pad, casefold=True)


def generate_secret(nbytes=20):
    return b32encode(os.urandom(nbytes))


# ---------------------------------------------------------------------- TOTP

def _hotp_key(key, counter, digits=TOTP_DIGITS):
    digest = hmac.new(key, struct.pack(">Q", int(counter)), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return "%0*d" % (digits, value % (10 ** digits))


def hotp(secret, counter, digits=TOTP_DIGITS):
    """RFC 4226 HOTP：HMAC-SHA1 + 动态截断（secret 为 base32 文本）。"""
    return _hotp_key(b32decode(secret), counter, digits)


def totp_at(secret, at_time=None, step=TOTP_STEP, digits=TOTP_DIGITS):
    """RFC 6238：T = floor(unix/30)；默认取当前时间。"""
    now = _now() if at_time is None else at_time
    return hotp(secret, int(now) // step, digits)


def verify_totp(secret, code, at_time=None, window=TOTP_WINDOW):
    """±window 个周期内任一匹配即通过；比较全部执行，不短路。"""
    code = "".join((code or "").split())
    if not secret or not code:
        return False
    try:
        key = b32decode(secret)
    except (ValueError, TypeError):
        return False
    counter = int(_now() if at_time is None else at_time) // TOTP_STEP
    ok = False
    for offset in range(-window, window + 1):
        expected = _hotp_key(key, counter + offset)
        ok = bool(hmac.compare_digest(expected.encode("ascii"), code.encode("utf-8"))) | ok
    return ok


def otpauth_url(secret, issuer=TOTP_ISSUER, account=TOTP_ISSUER):
    label = urllib.parse.quote("%s:%s" % (issuer, account), safe="")
    query = urllib.parse.urlencode({
        "secret": secret,
        "issuer": issuer,
        "algorithm": "SHA1",
        "digits": TOTP_DIGITS,
        "period": TOTP_STEP,
    })
    return "otpauth://totp/%s?%s" % (label, query)


def load_totp_secret():
    """已启用的 TOTP 密钥；不存在 = 未启用（只验密码）。"""
    return _read_secret_file(TOTP_SECRET_FILE) or ""


def load_pending_secret():
    """setup 之后、enable 之前的待启用密钥。"""
    return _read_secret_file(TOTP_PENDING_FILE) or ""


def totp_enabled():
    return bool(load_totp_secret())


def totp_status():
    secret = load_totp_secret()
    pending = load_pending_secret()
    return {"configured": bool(secret or pending), "enabled": bool(secret)}


def save_pending_secret(secret):
    _write_private(TOTP_PENDING_FILE, secret + "\n")


def promote_pending_secret():
    """待启用密钥转正；返回是否成功。"""
    secret = load_pending_secret()
    if not secret:
        return False
    _write_private(TOTP_SECRET_FILE, secret + "\n")
    _unlink(TOTP_PENDING_FILE)
    return True


def disable_totp():
    _unlink(TOTP_SECRET_FILE)
    _unlink(TOTP_PENDING_FILE)
    _unlink(TOTP_RECOVERY_FILE)


# ------------------------------------------------------------------ 恢复码

def normalize_recovery(code):
    return "".join((code or "").split()).replace("-", "").upper()


def hash_recovery_code(code):
    return hashlib.sha256(normalize_recovery(code).encode("utf-8")).hexdigest()


def generate_recovery_codes(count=RECOVERY_COUNT):
    """形如 XXXX-XXXX（base32 字母表），一次生成 count 个且互不相同。"""
    codes = []
    seen = set()
    while len(codes) < count:
        raw = "".join(RECOVERY_ALPHABET[b % 32] for b in os.urandom(8))
        code = "%s-%s" % (raw[:4], raw[4:])
        if code in seen:
            continue
        seen.add(code)
        codes.append(code)
    return codes


def save_recovery_codes(codes):
    """只落 sha256 哈希 + 已用标记：<hex>:0 / <hex>:1。"""
    lines = ["%s:0" % hash_recovery_code(code) for code in codes]
    _write_private(TOTP_RECOVERY_FILE, "\n".join(lines) + "\n")


_RECOVERY_LOCK = threading.RLock()


def _recovery_lines():
    raw = _read_secret_file(TOTP_RECOVERY_FILE)
    return [line.strip() for line in raw.splitlines() if line.strip()]


def recovery_remaining():
    return sum(1 for line in _recovery_lines() if not line.endswith(":1"))


def consume_recovery_code(code):
    """校验并一次性标记恢复码；成功返回 True，失败或已用返回 False。"""
    normalized = normalize_recovery(code)
    if len(normalized) != 8:
        return False
    digest = hash_recovery_code(normalized)
    with _RECOVERY_LOCK:
        lines = _recovery_lines()
        if not lines:
            return False
        found = False
        updated = []
        for line in lines:
            stored, _, flag = line.partition(":")
            matched = hmac.compare_digest(stored.encode("utf-8"), digest.encode("utf-8"))
            if matched and flag.strip() != "1":
                updated.append("%s:1" % stored)
                found = True
            else:
                updated.append(line)
        if found:
            _write_private(TOTP_RECOVERY_FILE, "\n".join(updated) + "\n")
        return found


def setup_totp():
    """生成待启用密钥 + 10 个恢复码，返回 (secret, codes)；明文只返回这一次。"""
    secret = generate_secret()
    codes = generate_recovery_codes()
    save_pending_secret(secret)
    save_recovery_codes(codes)
    return secret, codes


def verify_second_factor(code):
    """先试 TOTP，再试一次性恢复码；两者都消费同一个失败计数。"""
    secret = load_totp_secret()
    if verify_totp(secret, code):
        return True
    return consume_recovery_code(code)


# -------------------------------------------------------------------- 限速

class RateLimiter(object):
    """内存滑动窗口限速：同 IP 10 分钟 5 次失败封 15 分钟；全局 10 分钟 20 次兜底。

    check() 在验密码之前调用，封禁期内即使密码正确也返回 429。
    """

    def __init__(self, fail_window=FAIL_WINDOW, fail_limit=FAIL_LIMIT_PER_IP,
                 ban_seconds=BAN_SECONDS, global_window=GLOBAL_WINDOW,
                 global_limit=GLOBAL_LIMIT):
        self.fail_window = fail_window
        self.fail_limit = fail_limit
        self.ban_seconds = ban_seconds
        self.global_window = global_window
        self.global_limit = global_limit
        self._lock = threading.Lock()
        self._failures = {}
        self._banned = {}
        self._global = []
        self.per_ip_blocks = 0
        self.global_blocks = 0

    def _prune(self, now):
        cutoff = now - self.fail_window
        for ip in list(self._failures):
            kept = [ts for ts in self._failures[ip] if ts > cutoff]
            if kept:
                self._failures[ip] = kept
            else:
                del self._failures[ip]
        for ip in list(self._banned):
            if self._banned[ip] <= now:
                del self._banned[ip]
        global_cutoff = now - self.global_window
        if self._global:
            self._global = [ts for ts in self._global if ts > global_cutoff]

    def check(self, ip):
        """返回 (allowed, retry_after_seconds)。"""
        now = _now()
        with self._lock:
            self._prune(now)
            until = self._banned.get(ip)
            if until and until > now:
                self.per_ip_blocks += 1
                return False, max(1, int(math.ceil(until - now)))
            if until:
                del self._banned[ip]
            if len(self._global) >= self.global_limit:
                self.global_blocks += 1
                retry = self._global[0] + self.global_window - now
                return False, max(1, int(math.ceil(retry)))
            return True, 0

    def record_failure(self, ip):
        now = _now()
        with self._lock:
            self._prune(now)
            self._failures.setdefault(ip, []).append(now)
            self._global.append(now)
            if len(self._failures[ip]) >= self.fail_limit:
                self._banned[ip] = now + self.ban_seconds
                self._failures[ip] = []

    def reset(self, ip):
        with self._lock:
            self._failures.pop(ip, None)
            self._banned.pop(ip, None)

    def reset_all(self):
        with self._lock:
            self._failures.clear()
            self._banned.clear()
            self._global = []
            self.per_ip_blocks = 0
            self.global_blocks = 0


LIMITER = RateLimiter()


def client_ip(peer, forwarded=None):
    """nginx 反代场景：仅当直连对端是本机回环时采信 X-Forwarded-For 的最后一跳。

    kb-nginx.conf 用 $proxy_add_x_forwarded_for 追加真实来源，最后一跳才是
    连接 nginx 的对端；直接暴露的端口上不接受该头，避免伪造绕过限速。
    """
    peer = (peer or "").strip()
    if peer in ("127.0.0.1", "::1", "::ffff:127.0.0.1") and forwarded:
        hops = [hop.strip() for hop in str(forwarded).split(",") if hop.strip()]
        if hops:
            return hops[-1][:64]
    return peer[:64]


# ---------------------------------------------------------------- AI 总开关

def set_ai_enabled(enabled):
    """enabled=True 删除 /var/lib/kb/ai.disabled；False 写入（0600）。"""
    if enabled:
        _unlink(AI_DISABLED_FILE)
    else:
        _write_private(AI_DISABLED_FILE, "1\n")
    return bool(enabled)


def ai_enabled():
    return not os.path.exists(AI_DISABLED_FILE)
