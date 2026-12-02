"""业务查询与统计聚合。"""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, or_, select

from . import db, models
from .config import now

# ---------------------------------------------------------------- 统计聚合

# SQLite 的 date()/strftime() 会把带 +08:00 的 ISO 文本先换算成 UTC，
# 导致 0:00-7:59 的记录落到前一天。created_at 本身就是东八区墙上时间，
# 这里直接截取文本的本地日期部分，和列表页的 created_at[:10] 保持一致。
def _local_day():
    return func.substr(models.study_records.c.created_at, 1, 10)


def _local_year():
    return func.substr(models.study_records.c.created_at, 1, 4)


def today_hours(user_id: int) -> float:
    d = now().date().isoformat()
    v = db.scalar(
        select(func.coalesce(func.sum(models.study_records.c.duration_h), 0.0)).where(
            models.study_records.c.user_id == user_id,
            _local_day() == d,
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
            _local_day().label("d"),
            func.sum(models.study_records.c.duration_h).label("h"),
        )
        .where(
            models.study_records.c.user_id == user_id,
            _local_year() == str(year),
        )
        .group_by(_local_day())
    )
    return [[r["d"], round(float(r["h"]), 2)] for r in db.rows(stmt)]


def trend(user_id: int, days: int = 30) -> dict:
    end = now().date()
    start = end - timedelta(days=days - 1)
    stmt = (
        select(
            _local_day().label("d"),
            func.sum(models.study_records.c.duration_h).label("h"),
        )
        .where(
            models.study_records.c.user_id == user_id,
            _local_day() >= start.isoformat(),
        )
        .group_by(_local_day())
    )
    data = {r["d"]: round(float(r["h"]), 2) for r in db.rows(stmt)}
    dates = [(start + timedelta(days=i)).isoformat() for i in range(days)]
    return {"dates": dates, "hours": [data.get(d, 0.0) for d in dates]}


def gantt(user_id: int) -> list[dict]:
    """甘特图数据：只给起点、状态与完成日，终点由前端按状态推导。

    进行中的任务没有终点（每天画到当天），所以计划结束日不再参与渲染。
    没有计划开始日的进行中/已完成任务用创建日期兜底，避免从图里消失。
    """
    stmt = (
        select(models.tasks)
        .where(
            models.tasks.c.user_id == user_id,
            or_(
                models.tasks.c.planned_start.is_not(None),
                models.tasks.c.status.in_(("doing", "done")),
            ),
        )
        .order_by(models.tasks.c.planned_start, models.tasks.c.id)
    )
    out = []
    for t in db.rows(stmt):
        out.append(
            {
                "name": t["title"],
                "start": t["planned_start"] or (t["created_at"] or "")[:10],
                "status": t["status"],
                "completed": (t["completed_at"] or "")[:10] or None,
            }
        )
    out.sort(key=lambda t: t["start"])
    return out
