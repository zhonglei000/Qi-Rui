#!/usr/bin/env python3
"""Create a consistent, restorable Qi-Rui archive (Vault + SQLite index)."""
import argparse
import datetime
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from server import store  # noqa: E402


def index_path():
    return os.path.abspath(os.environ.get("KB_INDEX_PATH", "/var/lib/kb/index.db"))


def backup_key_path():
    return os.environ.get("KB_BACKUP_KEY_FILE", "/etc/kb/backup.key")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dest", default="/var/backups/kb", help="备份目录")
    parser.add_argument("--keep", type=int, default=14, help="最多保留多少个本工具生成的归档")
    args = parser.parse_args()
    if args.keep < 1:
        parser.error("--keep 必须大于 0")
    if not os.path.isfile(backup_key_path()):
        parser.error("备份密钥不存在：%s" % backup_key_path())
    try:
        mode = os.stat(backup_key_path()).st_mode & 0o777
    except OSError as exc:
        parser.error("无法读取备份密钥权限：%s" % exc)
    if mode & 0o077:
        parser.error("备份密钥权限过宽（建议 chmod 600 %s）" % backup_key_path())

    vault = store.vault_root()
    if not os.path.isdir(vault):
        parser.error("Vault 目录不存在：%s" % vault)
    for current, directories, files in os.walk(vault, followlinks=False):
        linked = [name for name in directories + files if os.path.islink(os.path.join(current, name))]
        if linked:
            parser.error("Vault 含符号链接，拒绝创建无法安全恢复的归档：%s"
                         % os.path.join(current, linked[0]))
    os.makedirs(args.dest, mode=0o700, exist_ok=True)
    os.chmod(args.dest, 0o700)
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    output = os.path.abspath(os.path.join(args.dest, "qi-rui-%s.tar.gz.enc" % now))
    index = index_path()

    with tempfile.TemporaryDirectory(prefix="qi-rui-backup-") as work:
        index_copy = os.path.join(work, "index.sqlite3")
        if os.path.isfile(index):
            source = sqlite3.connect("file:%s?mode=ro" % urllib.parse.quote(index, safe="/"), uri=True)
            target = sqlite3.connect(index_copy)
            try:
                source.backup(target)
            finally:
                target.close()
                source.close()
        manifest = {
            "product": "Qi-Rui",
            "version": os.environ.get("KB_VERSION", "1.0.0"),
            "created_utc": now,
            "vault": os.path.abspath(vault),
            "index_included": os.path.isfile(index),
        }
        manifest_path = os.path.join(work, "manifest.json")
        with open(manifest_path, "w", encoding="utf-8") as handle:
            json.dump(manifest, handle, ensure_ascii=False, indent=2)

        plaintext = os.path.join(work, "backup.tar.gz")
        try:
            with tarfile.open(plaintext, "w:gz") as archive:
                archive.add(vault, arcname="vault", recursive=True)
                if os.path.isfile(index):
                    archive.add(index_copy, arcname="index.sqlite3", recursive=False)
                archive.add(manifest_path, arcname="manifest.json", recursive=False)
            temporary = output + ".tmp"
            if os.path.exists(temporary):
                os.unlink(temporary)
            subprocess.run([
                "openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-iter", "200000", "-salt",
                "-pass", "file:" + backup_key_path(), "-in", plaintext, "-out", temporary,
            ], check=True, stdout=subprocess.DEVNULL)
            os.chmod(temporary, 0o600)
            os.replace(temporary, output)
        finally:
            if "temporary" in locals() and os.path.exists(temporary):
                os.unlink(temporary)

    archives = sorted(
        (os.path.join(os.path.abspath(args.dest), name) for name in os.listdir(args.dest)
         if name.startswith("qi-rui-") and name.endswith(".tar.gz.enc")),
        key=os.path.getmtime,
        reverse=True,
    )
    for old in archives[args.keep:]:
        if old != output:
            os.unlink(old)
    print("backup created: %s (%d bytes)" % (output, os.path.getsize(output)))
    print("vault: %s" % vault)
    print("index: %s" % ("included" if os.path.isfile(index) else "not present; will rebuild"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
