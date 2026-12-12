"""Authenticated encryption envelope for Qi-Rui backups.

Payload encryption remains OpenSSL AES-256-CBC for compatibility. A separate
PBKDF2-derived HMAC key authenticates the format header and ciphertext before
decryption. Older Salted__ OpenSSL files are accepted by decrypt_archive as
legacy, unauthenticated backups.
"""
import hashlib
import hmac
import os
import secrets
import stat
import subprocess
import tempfile

MAGIC = b"QIRUIENC1"
SALT_BYTES = 16
MAC_BYTES = hashlib.sha256().digest_size
PBKDF2_ROUNDS = 200000
CHUNK_BYTES = 1024 * 1024
OPENSSL_ROUNDS = "200000"


def _read_passphrase(key_path):
    mode = stat.S_IMODE(os.stat(key_path).st_mode)
    if mode & 0o077:
        raise ValueError("备份密钥权限过宽；建议 chmod 600 %s" % key_path)
    with open(key_path, "rb") as handle:
        secret = handle.readline().rstrip(b"\r\n")
    if not secret:
        raise ValueError("备份密钥为空：%s" % key_path)
    return secret


def _mac_key(passphrase, salt):
    return hashlib.pbkdf2_hmac(
        "sha256", passphrase, b"Qi-Rui backup HMAC v1\x00" + salt,
        PBKDF2_ROUNDS, dklen=32,
    )


def _openssl_args(decrypt, key_path, source, destination):
    args = ["openssl", "enc"]
    if decrypt:
        args.append("-d")
    args.extend([
        "-aes-256-cbc", "-pbkdf2", "-iter", OPENSSL_ROUNDS, "-md", "sha256", "-salt",
        "-pass", "file:" + key_path, "-in", source, "-out", destination,
    ])
    return args


def encrypt_archive(plaintext_path, output_path, key_path):
    """Write MAGIC || salt || OpenSSL ciphertext || HMAC-SHA256 atomically."""
    passphrase = _read_passphrase(key_path)
    salt = secrets.token_bytes(SALT_BYTES)
    header = MAGIC + salt
    temporary = output_path + ".tmp"
    if os.path.exists(temporary):
        os.unlink(temporary)
    try:
        with tempfile.TemporaryDirectory(prefix="qi-rui-cipher-") as work:
            cipher_path = os.path.join(work, "ciphertext")
            subprocess.run(_openssl_args(False, key_path, plaintext_path, cipher_path), check=True)
            mac = hmac.new(_mac_key(passphrase, salt), digestmod=hashlib.sha256)
            mac.update(header)
            fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as output, open(cipher_path, "rb") as encrypted:
                output.write(header)
                while True:
                    chunk = encrypted.read(CHUNK_BYTES)
                    if not chunk:
                        break
                    output.write(chunk)
                    mac.update(chunk)
                output.write(mac.digest())
                output.flush()
                os.fsync(output.fileno())
        os.replace(temporary, output_path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def decrypt_archive(input_path, plaintext_path, key_path):
    """Authenticate new envelopes before decryption; return False for legacy files."""
    passphrase = _read_passphrase(key_path)
    with open(input_path, "rb") as source:
        prefix = source.read(8)

    if prefix == b"Salted__":
        # Backward compatibility for earlier OpenSSL-only .enc files.
        subprocess.run(_openssl_args(True, key_path, input_path, plaintext_path), check=True)
        os.chmod(plaintext_path, 0o600)
        return False
    if prefix != MAGIC[:8]:
        raise ValueError("备份格式无效或已损坏")

    total_size = os.path.getsize(input_path)
    header_size = len(MAGIC) + SALT_BYTES
    if total_size < header_size + MAC_BYTES + 16:
        raise ValueError("加密备份长度异常")

    with tempfile.TemporaryDirectory(prefix="qi-rui-cipher-") as work:
        cipher_path = os.path.join(work, "ciphertext")
        mac = None
        with open(input_path, "rb") as source:
            header = source.read(header_size)
            salt = header[len(MAGIC):]
            mac = hmac.new(_mac_key(passphrase, salt), digestmod=hashlib.sha256)
            mac.update(header)
            remaining = total_size - header_size - MAC_BYTES
            with open(cipher_path, "wb") as encrypted:
                while remaining:
                    chunk = source.read(min(CHUNK_BYTES, remaining))
                    if not chunk:
                        raise ValueError("加密备份被截断")
                    encrypted.write(chunk)
                    mac.update(chunk)
                    remaining -= len(chunk)
            supplied_mac = source.read(MAC_BYTES)
            if len(supplied_mac) != MAC_BYTES or source.read(1):
                raise ValueError("加密备份尾部格式异常")
        if not hmac.compare_digest(mac.digest(), supplied_mac):
            raise ValueError("加密备份完整性校验失败：密钥错误或文件已损坏/被篡改")
        subprocess.run(_openssl_args(True, key_path, cipher_path, plaintext_path), check=True)
        os.chmod(plaintext_path, 0o600)
    return True
