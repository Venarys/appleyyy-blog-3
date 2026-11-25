"""SQLite 引擎与极简查询助手。"""
from __future__ import annotations

from sqlalchemy import create_engine, event, func, select

from . import models
from .config import DB_PATH, iso

engine = create_engine(
    f"sqlite:///{DB_PATH}",
    connect_args={"check_same_thread": False, "timeout": 5},
    future=True,
)


@event.listens_for(engine, "connect")
def _sqlite_pragmas(conn, _record):
    cur = conn.cursor()
    cur.execute("PRAGMA journal_mode=WAL")
    cur.execute("PRAGMA busy_timeout=5000")
    cur.execute("PRAGMA foreign_keys=ON")
    cur.close()


def init_db() -> None:
    models.metadata.create_all(engine)
    with engine.begin() as c: # 初始化 register_clicks
        n = c.execute(select(func.count()).select_from(models.register_clicks)).scalar() # 查询表中是否有数据
        if not n:
            c.execute(models.register_clicks.insert().values(cnt=0, updated_at=iso())) # 插入种子行


def rows(stmt): # 返回多行
    with engine.connect() as c:
        return [dict(r._mapping) for r in c.execute(stmt)]


def row(stmt): # 返回单行
    with engine.connect() as c:
        r = c.execute(stmt).first()
        return dict(r._mapping) if r else None


def scalar(stmt): # 返回单个值
    with engine.connect() as c:
        return c.execute(stmt).scalar()


def run(stmt):
    """执行写语句；INSERT 返回新主键，其余返回影响行数。"""
    with engine.begin() as c:
        r = c.execute(stmt)
        if r.is_insert and r.inserted_primary_key:
            return int(r.inserted_primary_key[0])
        return r.rowcount
