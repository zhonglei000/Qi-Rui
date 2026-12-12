#!/usr/bin/env python3
"""Safely restore a Qi-Rui backup. Stop kb.service before running."""
import argparse
import datetime
import os
import pathlib
import shutil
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


def open_backup(path, workdir):
    if path.endswith(".enc"):
        key = os.environ.get("KB_BACKUP_KEY_FILE", "/etc/kb/backup.key")
        if not os.path.isfile(key):
            raise ValueError("备份密钥不存在：%s" % key)
        if os.stat(key).st_mode & 0o077:
            raise ValueError("备份密钥权限过宽；建议 chmod 600 %s" % key)
        decrypted = os.path.join(workdir, "decrypted-backup.tar.gz")
        with open(decrypted, "wb") as output:
            subprocess.run([
                "openssl", "enc", "-d", "-aes-256-cbc", "-pbkdf2", "-iter", "200000",
                "-pass", "file:" + key, "-in", path,
            ], check=True, stdout=output, stderr=subprocess.PIPE)
        return decrypted
    return path


def safe_members(archive):
    members = archive.getmembers()
    allowed = {"manifest.json", "index.sqlite3"}
    for member in members:
        path = pathlib.PurePosixPath(member.name)
        if path.is_absolute() or ".." in path.parts or not path.parts:
            raise ValueError("归档包含不安全路径: %s" % member.name)
        if member.issym() or member.islnk() or not (member.isdir() or member.isfile()):
            raise ValueError("归档包含不支持的文件类型: %s" % member.name)
        if path.parts[0] == "vault":
            continue
        if len(path.parts) != 1 or path.name not in allowed:
            raise ValueError("归档包含未知条目: %s" % member.name)
    if not any(m.name == "manifest.json" and m.isfile() for m in members):
        raise ValueError("归档缺少 manifest.json")
    if not any(m.name == "vault" and m.isdir() for m in members):
        raise ValueError("归档缺少 vault/ 数据")
    return members


def extract_checked(archive, members, destination):
    base = os.path.realpath(destination)
    for member in members:
        target = os.path.realpath(os.path.join(base, *pathlib.PurePosixPath(member.name).parts))
        if target != base and not target.startswith(base + os.sep):
            raise ValueError("归档路径越界: %s" % member.name)
        if member.isdir():
            os.makedirs(target, mode=0o700, exist_ok=True)
            continue
        os.makedirs(os.path.dirname(target), mode=0o700, exist_ok=True)
        source = archive.extractfile(member)
        if source is None:
            raise ValueError("无法读取归档条目: %s" % member.name)
        with source, open(target, "wb") as output:
            shutil.copyfileobj(source, output)
        os.chmod(target, 0o600)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", help="kb-backup.py 创建的 .tar.gz 文件")
    parser.add_argument("--vault", default=store.vault_root())
    parser.add_argument("--index", default=index_path())
    parser.add_argument("--service", default="kb.service", help="要求此 systemd 服务已停止")
    parser.add_argument("--skip-service-check", action="store_true",
                        help="仅用于无 systemd 的离线恢复环境")
    args = parser.parse_args()
    if not args.skip_service_check:
        try:
            result = subprocess.run(["systemctl", "is-active", "--quiet", args.service],
                                    check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            parser.error("无法检查 systemd；确认服务已停止后可用 --skip-service-check")
        if result.returncode == 0:
            parser.error("%s 仍在运行；请先 systemctl stop %s" % (args.service, args.service))

    vault = os.path.abspath(args.vault)
    index = os.path.abspath(args.index)
    if vault in ("/", "/srv", "/var", "/opt") or index in ("/", "/var", "/var/lib"):
        parser.error("拒绝使用过于宽泛的目标路径")
    os.makedirs(os.path.dirname(vault), exist_ok=True)
    os.makedirs(os.path.dirname(index), exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d%H%M%S")
    vault_old = vault + ".pre-restore-" + stamp
    index_old = index + ".pre-restore-" + stamp
    sidecars = [index + suffix for suffix in ("-wal", "-shm")]
    sidecar_old = {path: path + ".pre-restore-" + stamp for path in sidecars}

    with tempfile.TemporaryDirectory(prefix="qi-rui-restore-", dir=os.path.dirname(vault)) as temp:
        archive_path = open_backup(args.archive, temp)
        with tarfile.open(archive_path, "r:gz") as archive:
            members = safe_members(archive)
            extract_checked(archive, members, temp)
            staged_vault = os.path.join(temp, "vault")
            if not os.path.isdir(staged_vault):
                parser.error("归档中的 Vault 数据无效")
            staged_index = os.path.join(temp, "index.sqlite3")
            if os.path.isfile(staged_index):
                import sqlite3
                check = sqlite3.connect(
                    "file:%s?mode=ro" % urllib.parse.quote(staged_index, safe="/"), uri=True)
                try:
                    result = check.execute("PRAGMA quick_check").fetchone()
                    if not result or result[0] != "ok":
                        raise ValueError("SQLite 索引完整性检查失败")
                finally:
                    check.close()

                # Put the final index copy on the destination filesystem so os.replace stays atomic.
                fd, index_stage = tempfile.mkstemp(prefix=".qi-rui-index-restore-",
                                                   dir=os.path.dirname(index))
                os.close(fd)
                shutil.copyfile(staged_index, index_stage)
                os.chmod(index_stage, 0o600)
            else:
                index_stage = ""

            moved_vault = moved_index = installed_vault = installed_index = False
            moved_sidecars = []
            try:
                if os.path.lexists(vault):
                    os.replace(vault, vault_old)
                    moved_vault = True
                os.replace(staged_vault, vault)
                installed_vault = True

                if os.path.lexists(index):
                    os.replace(index, index_old)
                    moved_index = True
                for sidecar in sidecars:
                    if os.path.lexists(sidecar):
                        os.replace(sidecar, sidecar_old[sidecar])
                        moved_sidecars.append(sidecar)
                if index_stage:
                    os.replace(index_stage, index)
                    installed_index = True
            except Exception:
                if index_stage and os.path.exists(index_stage):
                    os.unlink(index_stage)
                if installed_index and os.path.lexists(index):
                    os.unlink(index)
                if moved_index and os.path.lexists(index_old):
                    os.replace(index_old, index)
                for sidecar in moved_sidecars:
                    if os.path.lexists(sidecar_old[sidecar]):
                        os.replace(sidecar_old[sidecar], sidecar)
                if installed_vault and os.path.lexists(vault):
                    shutil.rmtree(vault)
                if moved_vault and os.path.lexists(vault_old):
                    os.replace(vault_old, vault)
                raise

    print("restore complete")
    print("vault: %s" % vault)
    if os.path.isfile(index):
        print("index: %s" % index)
    else:
        print("index not in archive; rebuild it with POST /api/reindex after service start")
    if moved_vault:
        print("previous vault retained: %s" % vault_old)
    if moved_index:
        print("previous index retained: %s" % index_old)
    for sidecar in moved_sidecars:
        print("previous SQLite sidecar retained: %s" % sidecar_old[sidecar])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
