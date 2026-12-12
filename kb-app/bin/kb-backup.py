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
from server.version import current_version  # noqa: E402
from backup_crypto import encrypt_archive  # noqa: E402


def index_path():
    return os.path.abspath(os.environ.get("KB_INDEX_PATH", "/var/lib/kb/index.db"))


def backup_key_path():
    return os.environ.get("KB_BACKUP_KEY_FILE", "/etc/kb/backup.key")


def pause_service(service, skip_control=False):
    """Stop the writer before snapshotting Vault and SQLite, and remember its state."""
    if skip_control:
        return False
    try:
        result = subprocess.run(
            ["systemctl", "show", "--property=ActiveState", "--value", service],
            check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        raise RuntimeError("无法确认 %s 状态；可在确认服务已停机后使用 --no-service-control" % service) from exc
    state = result.stdout.strip()
    if state in ("inactive", "failed"):
        return False
    if state != "active":
        raise RuntimeError("%s 当前状态为 %s；请等服务稳定后再备份" % (service, state or "unknown"))
    try:
        subprocess.run(["systemctl", "stop", service], check=True)
    except subprocess.CalledProcessError as exc:
        # A failed graceful stop must never be followed by an online, inconsistent snapshot.
        subprocess.run(["systemctl", "start", service], check=False)
        raise RuntimeError("停止 %s 失败；已尝试恢复服务，备份已取消" % service) from exc
    return True


def resume_service(service, was_active):
    if was_active:
        subprocess.run(["systemctl", "start", service], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dest", default="/var/backups/kb", help="备份目录")
    parser.add_argument("--keep", type=int, default=14, help="最多保留多少个本工具生成的归档")
    parser.add_argument("--service", default="kb.service", help="备份期间暂停并恢复的 systemd 服务")
    parser.add_argument("--no-service-control", action="store_true",
                        help="仅限已确认应用停机的离线环境")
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
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    output = os.path.abspath(os.path.join(args.dest, "qi-rui-%s.tar.gz.enc" % now))
    index = index_path()

    was_active = pause_service(args.service, args.no_service_control)
    try:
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
                "version": current_version(),
                "created_utc": now,
                "vault": os.path.abspath(vault),
                "index_included": os.path.isfile(index),
            }
            manifest_path = os.path.join(work, "manifest.json")
            with open(manifest_path, "w", encoding="utf-8") as handle:
                json.dump(manifest, handle, ensure_ascii=False, indent=2)

            plaintext = os.path.join(work, "backup.tar.gz")
            with tarfile.open(plaintext, "w:gz") as archive:
                archive.add(vault, arcname="vault", recursive=True)
                if os.path.isfile(index):
                    archive.add(index_copy, arcname="index.sqlite3", recursive=False)
                archive.add(manifest_path, arcname="manifest.json", recursive=False)
            encrypt_archive(plaintext, output, backup_key_path())
    finally:
        resume_service(args.service, was_active)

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
