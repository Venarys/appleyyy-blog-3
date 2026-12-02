"""业务查询与统计聚合。"""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select

from . import db, models
from .config import now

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
