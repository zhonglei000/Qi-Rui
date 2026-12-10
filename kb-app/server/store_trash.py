"""回收站（契约 §4.1 / §4.11）：软删除与恢复。"""

import errno
import os
import re
import shutil
import time

from .store_history import atomic_write_bytes

from . import store  # 循环 import：store 的属性只在调用时读取

# ------------------------------------------------------------ 回收站（§4.1）

def trash_entry(root, path, stamp=None):
    """把文件移进 <vault>/_trash/<YYYY-MM-DD>/，返回相对 vault 的路径。

    同盘 os.replace 原子移动；仅跨盘（EXDEV）才 copy2 + unlink。
    并发删除竞争失败者会在 os.replace 处拿到 FileNotFoundError。
    """
    stamp = stamp or time.strftime("%Y-%m-%d/%H%M%S")
    day, hhmmss = stamp.split("/", 1)
    name = os.path.basename(path)
    trash_dir = os.path.join(root, store.TRASH_DIR, day)
    os.makedirs(trash_dir, exist_ok=True)
    dest = os.path.join(trash_dir, name)
    if os.path.exists(dest):
        stem, ext = os.path.splitext(name)
        dest = os.path.join(trash_dir, "%s-%s%s" % (stem, hhmmss, ext))
        n = 2
        while os.path.exists(dest):
            dest = os.path.join(trash_dir, "%s-%s-%d%s" % (stem, hhmmss, n, ext))
            n += 1
    try:
        os.replace(path, dest)
    except OSError as exc:
        if getattr(exc, "errno", None) != errno.EXDEV:
            raise
        shutil.copy2(path, dest)
        os.unlink(path)
    store._fsync_dir(trash_dir)
    return "%s/%s/%s" % (store.TRASH_DIR, day, os.path.basename(dest))



# ------------------------------------------------------ 回收站列表（§4.11）

def list_trash(root):
    """列出 _trash/**/*.md，新 → 旧。"""
    base = os.path.join(root, store.TRASH_DIR)
    items = []
    if not os.path.isdir(base):
        return items
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        for name in sorted(filenames):
            if name.startswith(".") or not name.endswith(".md"):
                continue
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            try:
                size = os.path.getsize(path)
                mtime = os.path.getmtime(path)
            except OSError:
                continue
            deleted_on = rel.split("/")[1] if len(rel.split("/")) > 2 else ""
            if not re.match(r"^\d{4}-\d{2}-\d{2}$", deleted_on or ""):
                deleted_on = time.strftime("%Y-%m-%d", time.localtime(mtime))
            title, type_, folder = name[:-3], "", ""
            try:
                meta, _body = store.read_entry(path)
                title = str(meta.get("title") or title)
                type_ = str(meta.get("type") or "")
                folder = str(meta.get("folder") or "")
            except (store.StoreError, UnicodeDecodeError, OSError):
                pass
            items.append({"path": rel, "id": name[:-3], "title": title, "type": type_,
                          "folder": folder, "deleted_on": deleted_on,
                          "deleted_at": deleted_on, "size": size, "mtime": mtime})
    items.sort(key=lambda item: (item["deleted_on"], item["mtime"]), reverse=True)
    return items


def resolve_trash_path(root, rel):
    """校验 rel 落在 <vault>/_trash/ 下，返回真实路径；不合法返回 None。"""
    if not isinstance(rel, str) or not rel.strip():
        return None
    cleaned = rel.strip().lstrip("/")
    base = os.path.realpath(os.path.join(root, store.TRASH_DIR))
    target = os.path.realpath(os.path.join(root, *cleaned.split("/")))
    if not target.startswith(base + os.sep) or not target.endswith(".md"):
        return None
    return target


def _prune_empty_dirs(root, directory):
    """自下而上删空的日期目录，最多删到 _trash/ 的下一层；_trash/ 本身与 root 绝不动。失败静默。"""
    base = os.path.realpath(os.path.join(root, store.TRASH_DIR))
    current = os.path.realpath(directory)
    while current != base and current.startswith(base + os.sep):
        try:
            os.rmdir(current)
        except OSError:
            return
        current = os.path.dirname(current)


def purge_trash_entry(root, rel):
    """彻底删除回收站里的单条 .md；返回相对 vault 的路径。

    越界（../绝对路径/软链指向外面）与非 .md 由 resolve_trash_path 拒绝 → ValueError；
    不存在 → FileNotFoundError；删除失败原样抛 OSError。删完顺手清理空的日期目录。
    """
    target = resolve_trash_path(root, rel)
    if target is None:
        raise ValueError("path 不在 _trash/ 下")
    if not os.path.isfile(target):
        raise FileNotFoundError(rel)
    os.remove(target)
    _prune_empty_dirs(root, os.path.dirname(target))
    return os.path.relpath(target, root).replace(os.sep, "/")


def purge_trash_all(root):
    """清空 _trash/**/*.md，返回 (removed 条数, failed:[{path,error}])。

    只删 .md；隐藏文件与非 .md 保留（不是库内容）。逐条容错，不因一条失败中断。
    """
    base = os.path.join(root, store.TRASH_DIR)
    removed, failed = 0, []
    if not os.path.isdir(base):
        return removed, failed
    for dirpath, _dirnames, filenames in os.walk(base):
        for name in sorted(filenames):
            if name.startswith(".") or not name.endswith(".md"):
                continue
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            try:
                os.remove(path)
            except OSError as exc:
                failed.append({"path": rel, "error": str(exc)})
                continue
            removed += 1
    real_base = os.path.realpath(base)
    for dirpath, _dirnames, _filenames in os.walk(base, topdown=False):
        if os.path.realpath(dirpath) == real_base:
            continue
        try:
            os.rmdir(dirpath)
        except OSError:
            pass
    return removed, failed


def _id_taken(root, entry_id):
    """全库占用判定（审计 A6）：vault 内任意位置已有同名 .md 即算占用。

    只比对目标 type + date 目录会让两篇不同笔记共用同一个 id，
    版本历史（_derived/history/<id>/）随之互相污染。
    """
    return store.find_path(root, entry_id) is not None


def _copy_history(root, old_id, new_id):
    """id 改名时把 _derived/history/<旧id>/ 复制到 <新id>/；旧目录保留。失败只记日志。"""
    source = store.history_dir(root, old_id)
    if not os.path.isdir(source):
        return
    dest = store.history_dir(root, new_id)
    try:
        os.makedirs(dest, mode=0o700, exist_ok=True)
        for name in sorted(os.listdir(source)):
            path = os.path.join(source, name)
            if not os.path.isfile(path) or not name.endswith(".md"):
                continue
            target = os.path.join(dest, name)
            seq = 1
            while os.path.exists(target):  # 绝不覆盖 <新id>/ 已有的历史
                target = os.path.join(dest, "%s-%d.md" % (name[:-3], seq))
                seq += 1
            shutil.copy2(path, target)
    except OSError as exc:
        store.log_error("copy history %s -> %s failed: %s" % (old_id, new_id, exc))


def restore_from_trash(root, rel):
    """把回收站里的文件放回按 type 推导的目录；全库同名加 -1/-2。返回 (id, 相对路径)。"""
    target = resolve_trash_path(root, rel)
    if target is None:
        raise ValueError("path 不在 _trash/ 下")
    if not os.path.isfile(target):
        raise FileNotFoundError(rel)
    meta, body = store.read_entry(target)
    type_ = str(meta.get("type") or "incident")
    if type_ not in store.TYPE_DIRS:
        type_ = "incident"
    date_str = str(meta.get("date") or time.strftime("%Y-%m-%d"))
    stem = os.path.basename(target)[:-3]
    entry_id = stem
    dest = store.path_for(root, entry_id, type_, date_str)
    seq = 1
    while _id_taken(root, entry_id) or os.path.exists(dest):
        entry_id = "%s-%d" % (stem, seq)
        dest = store.path_for(root, entry_id, type_, date_str)
        seq += 1
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    if entry_id != stem:
        meta["id"] = entry_id  # 文件名改了，front-matter 的 id 跟着改，保持一致
        data = store.render_document(meta, body).encode("utf-8")
    else:
        with open(target, "rb") as handle:
            data = handle.read()
    atomic_write_bytes(dest, data)
    if entry_id != stem:
        _copy_history(root, stem, entry_id)
    try:
        os.unlink(target)
    except OSError as exc:
        store.log_error("remove restored trash file failed: %s" % exc)
    return entry_id, os.path.relpath(dest, root).replace(os.sep, "/")


