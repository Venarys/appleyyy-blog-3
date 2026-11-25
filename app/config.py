"""全局路径与常量。

所有数据路径都可用环境变量覆盖：本地 demo 默认落在项目内 src/data、src/dist；
上线时把 APP_NETDISK_DIR 指到 /srv/netdisk、APP_DATA_DIR 指到 /srv/webapp/data 即可，
业务代码不用改。
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

# 统一用东八区，保证「今天」「热力图按日」与用户感知的日期一致
CST = timezone(timedelta(hours=8))


def now() -> datetime:
    return datetime.now(CST)


def iso(dt: datetime | None = None) -> str:
    return (dt or now()).isoformat(timespec="seconds")


def parse(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        return None


SRC_ROOT = Path(__file__).resolve().parent.parent
APP_DIR = Path(__file__).resolve().parent


def _p(env: str, default: Path) -> Path:
    v = os.environ.get(env)
    return Path(v) if v else default


DATA_DIR = _p("APP_DATA_DIR", SRC_ROOT / "data")
DIST_DIR = _p("APP_DIST_DIR", SRC_ROOT / "dist")
CONTENT_DIR = _p("APP_CONTENT_DIR", SRC_ROOT / "content")
NETDISK_DIR = _p("APP_NETDISK_DIR", DATA_DIR / "netdisk")
BACKUP_DIR = DATA_DIR / "backups"

STATIC_DIR = APP_DIR / "static"
TEMPLATE_DIR = APP_DIR / "templates"
DB_PATH = DATA_DIR / "app.db"

# 业务常量
MAX_UPLOAD = 100 * 1024 * 1024
MAX_UPLOAD_MB = MAX_UPLOAD // (1024 * 1024)
SESSION_DAYS = 7
REMEMBER_DAYS = 180
LOGIN_MAX_FAILURES = 5
LOGIN_WINDOW = 15 * 60
LOCK_STEPS = [15 * 60, 60 * 60, 24 * 60 * 60]
CAPTCHA_AFTER = 3

for _d in (
    DATA_DIR,
    DIST_DIR,
    CONTENT_DIR / "posts",
    NETDISK_DIR,
    BACKUP_DIR,
    STATIC_DIR,
    TEMPLATE_DIR,
):
    _d.mkdir(parents=True, exist_ok=True)
