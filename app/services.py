"""业务查询与文件存储（薄封装，二期接 OSS 只需替换 storage 部分）。

网盘以真实物理目录为唯一真源：Web 直接扫描 NETDISK_DIR，数据库只保存
Web 上传文件的展示名/上传者/时间等元数据；scp 传进来的文件没有 DB 记录，
用文件名与 stat 信息合成展示，因此命令行与网页看到的是同一棵目录树。
"""
from __future__ import annotations

import os
import shutil
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import delete, func, select, update

from . import db, models
from .config import CST, MAX_UPLOAD, NETDISK_DIR, iso, now

# ---------------------------------------------------------------- 统计聚合


def today_hours(user_id: int) -> float:
    d = now().date().isoformat()
    v = db.scalar(
        select(func.coalesce(func.sum(models.study_records.c.duration_h), 0.0)).where(
            models.study_records.c.user_id == user_id,
            func.date(models.study_records.c.created_at) == d,
        )
    )
    return round(float(v or 0.0), 2)


def summary(user_id: int) -> dict:
    total = db.scalar(
        select(func.coalesce(func.sum(models.study_records.c.duration_h), 0.0)).where(
            models.study_records.c.user_id == user_id
        )
    )
    count = db.scalar(
        select(func.count()).select_from(models.study_records).where(
            models.study_records.c.user_id == user_id
        )
    )
    return {
        "today_h": today_hours(user_id),
        "total_h": round(float(total or 0.0), 2),
        "records": int(count or 0),
        "today": now().date().isoformat(),
    }


def heatmap(user_id: int, year: int) -> list[list]:
    stmt = (
        select(
            func.date(models.study_records.c.created_at).label("d"),
            func.sum(models.study_records.c.duration_h).label("h"),
        )
        .where(
            models.study_records.c.user_id == user_id,
            func.strftime("%Y", models.study_records.c.created_at) == str(year),
        )
        .group_by(func.date(models.study_records.c.created_at))
    )
    return [[r["d"], round(float(r["h"]), 2)] for r in db.rows(stmt)]


def trend(user_id: int, days: int = 30) -> dict:
    end = now().date()
    start = end - timedelta(days=days - 1)
    stmt = (
        select(
            func.date(models.study_records.c.created_at).label("d"),
            func.sum(models.study_records.c.duration_h).label("h"),
        )
        .where(
            models.study_records.c.user_id == user_id,
            func.date(models.study_records.c.created_at) >= start.isoformat(),
        )
        .group_by(func.date(models.study_records.c.created_at))
    )
    data = {r["d"]: round(float(r["h"]), 2) for r in db.rows(stmt)}
    dates = [(start + timedelta(days=i)).isoformat() for i in range(days)]
    return {"dates": dates, "hours": [data.get(d, 0.0) for d in dates]}


def gantt(user_id: int) -> list[dict]:
    stmt = (
        select(models.tasks)
        .where(
            models.tasks.c.user_id == user_id,
            models.tasks.c.planned_start.is_not(None),
        )
        .order_by(models.tasks.c.planned_start, models.tasks.c.id)
    )
    out = []
    for t in db.rows(stmt):
        out.append(
            {
                "name": t["title"],
                "start": t["planned_start"],
                "end": t["planned_end"] or t["planned_start"],
                "status": t["status"],
            }
        )
    return out


# ---------------------------------------------------------------- 文件存储

_ALLOWED_SUFFIX = {
    "", ".txt", ".md", ".csv", ".json", ".log", ".yaml", ".yml", ".ini", ".conf",
    ".py", ".sh", ".c", ".h", ".cpp", ".go", ".js", ".ts", ".sql", ".ipynb",
    ".pdf", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".zip", ".tar",
    ".gz", ".bz2", ".xz", ".7z", ".bin", ".dat", ".xlsx", ".docx", ".pptx",
}


def _suffix(original: str) -> str:
    s = Path(original).suffix.lower()
    return s if s in _ALLOWED_SUFFIX else ".bin"


class TooLarge(Exception):
    pass


def _norm_rel(path: str) -> Path:
    """把用户输入规范成网盘内的相对路径；绝对路径与 .. 一律拒绝。"""
    p = (path or "").strip().replace("\\", "/")
    if not p or p in (".", "/"):
        return Path()
    if p.startswith("/"):
        raise ValueError("非法路径")
    parts = []
    for seg in p.split("/"):
        if seg in ("", "."):
            continue
        if seg == "..":
            raise ValueError("非法路径")
        parts.append(seg)
    return Path(*parts)


def _full(rel: str | Path) -> Path:
    """解析为网盘内的绝对路径，并校验没有借 .. 或符号链接逃出根目录。"""
    rp = _norm_rel(str(rel))
    root = NETDISK_DIR.resolve()
    target = (root / rp).resolve()
    if not target.is_relative_to(root):
        raise ValueError("非法路径")
    return target


def _rel(path: Path) -> str:
    return path.resolve().relative_to(NETDISK_DIR.resolve()).as_posix()


def _clean_name(name: str) -> str:
    n = (name or "").strip().replace("/", "").replace("\\", "")
    if not n or n in (".", ".."):
        raise ValueError("非法名称")
    return n


def _update_stored_prefix(old: str, new: str) -> None:
    """重命名/移动目录后，同步维护 DB 里所有相关 stored_name 前缀。"""
    old, new = old.replace("\\", "/"), new.replace("\\", "/")
    for r in db.rows(select(models.files)):
        s = r["stored_name"].replace("\\", "/")
        if s == old:
            db.run(
                update(models.files)
                .where(models.files.c.id == r["id"])
                .values(stored_name=new)
            )
        elif s.startswith(old + "/"):
            db.run(
                update(models.files)
                .where(models.files.c.id == r["id"])
                .values(stored_name=new + s[len(old):])
            )


def _meta_map() -> dict[str, dict]:
    rows = db.rows(
        select(models.files, models.users.c.username.label("uploader"))
        .select_from(
            models.files.join(models.users, models.users.c.id == models.files.c.uploader_id)
        )
    )
    return {r["stored_name"].replace("\\", "/"): r for r in rows}


def list_entries(folder: str = "") -> dict:
    """扫描当前目录，返回面包屑、子目录与文件；文件系统是唯一真源。"""
    try:
        rel = _norm_rel(folder)
        base = _full(rel)
    except ValueError:
        rel, base = Path(), NETDISK_DIR.resolve()
    if not base.is_dir():
        rel, base = Path(), NETDISK_DIR.resolve()

    meta = _meta_map()
    dirs, files = [], []
    try:
        entries = list(os.scandir(base))
    except (FileNotFoundError, NotADirectoryError):
        entries = []
    for e in entries:
        if e.is_symlink():
            continue
        rp = _rel(Path(e.path))
        if e.is_dir():
            try:
                count = sum(1 for _ in os.scandir(e.path))
            except OSError:
                count = 0
            dirs.append({"path": rp, "name": e.name, "count": count})
            continue
        if not e.is_file():
            continue
        r = meta.get(rp)
        if r:
            files.append({
                "path": rp, "name": r["original_name"], "size": r["size"],
                "uploader": r["uploader"], "created_at": r["created_at"],
            })
        else:
            st = e.stat()
            files.append({
                "path": rp, "name": e.name, "size": st.st_size,
                "uploader": "终端",
                "created_at": iso(datetime.fromtimestamp(st.st_mtime, CST)),
            })
    dirs.sort(key=lambda x: x["name"])
    files.sort(key=lambda x: x["path"])

    crumbs, cur = [], Path()
    for part in rel.parts:
        cur = cur / part
        crumbs.append({"name": part, "path": cur.as_posix()})
    return {"folder": rel.as_posix(), "crumbs": crumbs, "dirs": dirs, "files": files}


def file_meta(path: str) -> str | None:
    """Web 上传的文件用 DB 里的展示名；scp 文件返回 None，用磁盘文件名。"""
    try:
        rel = _norm_rel(path).as_posix()
    except ValueError:
        return None
    r = db.row(select(models.files).where(models.files.c.stored_name == rel))
    return r["original_name"] if r else None


async def save_upload(file, original_name: str, uploader_id: int, mime: str,
                      folder: str = "") -> int:
    """流式落盘，绝不整读进内存；物理名用 UUID，杜绝路径穿越。"""
    rel = _norm_rel(folder)
    if rel.parts:
        d = _full(rel)
        if not d.is_dir():
            d.mkdir(parents=True, exist_ok=True)
    stored_rel = (rel / (uuid.uuid4().hex + _suffix(original_name))).as_posix()
    path = _full(stored_rel)
    size = 0
    try:
        with open(path, "wb") as f:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_UPLOAD:
                    raise TooLarge()
                f.write(chunk)
    except Exception:
        path.unlink(missing_ok=True)
        raise
    if size == 0:
        path.unlink(missing_ok=True)
        raise ValueError("空文件")
    return db.run(
        models.files.insert().values(
            stored_name=stored_rel,
            original_name=original_name,
            size=size,
            mime=mime or "application/octet-stream",
            uploader_id=uploader_id,
            created_at=iso(),
        )
    )


def mkdir(folder: str, name: str) -> None:
    rel = _norm_rel(folder)
    target = _full((rel / _clean_name(name)).as_posix())
    target.mkdir(parents=True, exist_ok=False)


def rename_entry(path: str, new_name: str) -> None:
    old_rel = _norm_rel(path)
    if not old_rel.parts:
        raise ValueError("不能重命名根目录")
    name = _clean_name(new_name)
    new_rel = (old_rel.parent / name).as_posix()
    old_path, new_path = _full(old_rel), _full(new_rel)
    if not old_path.exists() or new_path.exists():
        raise ValueError("源不存在或目标已存在")
    if db.row(select(models.files).where(models.files.c.stored_name == new_rel)):
        raise ValueError("目标已存在")
    was_dir = old_path.is_dir()
    old_path.rename(new_path)
    _update_stored_prefix(old_rel.as_posix(), new_rel)
    if not was_dir:
        db.run(
            update(models.files)
            .where(models.files.c.stored_name == new_rel)
            .values(original_name=name)
        )


def move_entry(path: str, target_folder: str) -> None:
    src_rel = _norm_rel(path)
    if not src_rel.parts:
        raise ValueError("不能移动根目录")
    dst_rel = _norm_rel(target_folder)
    dst_dir = _full(dst_rel)
    if not dst_dir.is_dir():
        raise ValueError("目标文件夹不存在")
    new_rel = (dst_rel / src_rel.name).as_posix()
    src, dst = _full(src_rel), _full(new_rel)
    if not src.exists() or dst.exists():
        raise ValueError("源不存在或目标已存在")
    if db.row(select(models.files).where(models.files.c.stored_name == new_rel)):
        raise ValueError("目标已存在")
    src.rename(dst)
    _update_stored_prefix(src_rel.as_posix(), new_rel)


def _prune_empty(rel: Path) -> None:
    cur = rel
    while cur.parts:
        try:
            _full(cur.as_posix()).rmdir()
        except OSError:
            break
        cur = cur.parent


def delete_entries(paths: list[str]) -> None:
    for p in paths:
        try:
            rel = _norm_rel(p)
        except ValueError:
            continue
        if not rel.parts:
            continue
        full = _full(rel)
        if not full.exists():
            continue
        if full.is_dir():
            shutil.rmtree(full)
            prefix = rel.as_posix() + "/"
            for r in db.rows(select(models.files)):
                s = r["stored_name"].replace("\\", "/")
                if s == rel.as_posix() or s.startswith(prefix):
                    db.run(delete(models.files).where(models.files.c.id == r["id"]))
        else:
            full.unlink()
            db.run(
                delete(models.files).where(models.files.c.stored_name == rel.as_posix())
            )
        _prune_empty(rel.parent)
