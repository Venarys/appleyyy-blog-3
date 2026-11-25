"""SQLAlchemy Core 表定义（不用完整 ORM，保持轻量）。

所有查询经 db.py 的参数化执行，杜绝字符串拼接 SQL。
"""
from sqlalchemy import Column, Float, Index, Integer, MetaData, Table, Text

metadata = MetaData()

users = Table(
    "users",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("username", Text, nullable=False, unique=True),
    Column("password_hash", Text, nullable=False),
    Column("display_name", Text, nullable=False, default=""),
    Column("bio", Text, nullable=False, default=""),
    Column("is_active", Integer, nullable=False, default=1),
    Column("created_at", Text, nullable=False),
)

# session 与「记住我」统一存放；DB 只存 token 的 sha256
auth_tokens = Table(
    "auth_tokens",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", Integer, nullable=False),
    Column("token_hash", Text, nullable=False, unique=True),
    Column("kind", Text, nullable=False),  # session | remember
    Column("expires_at", Text, nullable=False),
    Column("created_at", Text, nullable=False),
    Column("last_used_at", Text, nullable=False),
    Column("revoked", Integer, nullable=False, default=0),
)

# 登录失败计数：IP 与用户名双维度
login_attempts = Table(
    "login_attempts",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("scope_key", Text, nullable=False, unique=True),
    Column("failures", Integer, nullable=False, default=0),
    Column("first_failed_at", Text, nullable=False, default=""),
    Column("locked_until", Text, nullable=True),
    Column("updated_at", Text, nullable=False, default=""),
)

# 任务独立实体：表单下拉与甘特图共用
tasks = Table(
    "tasks",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", Integer, nullable=False),
    Column("title", Text, nullable=False),
    Column("status", Text, nullable=False, default="todo"),  # todo | doing | done
    Column("planned_start", Text, nullable=True),
    Column("planned_end", Text, nullable=True),
    Column("completed_at", Text, nullable=True),
    Column("created_at", Text, nullable=False),
)

study_records = Table(
    "study_records",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", Integer, nullable=False),
    Column("completed_task_id", Integer, nullable=True),
    Column("completed_task_text", Text, nullable=True),
    Column("ongoing_task_id", Integer, nullable=True),
    Column("ongoing_task_text", Text, nullable=True),
    Column("duration_h", Float, nullable=False),
    Column("detail", Text, nullable=False, default=""),
    Column("insights", Text, nullable=True),
    Column("mood", Text, nullable=True),
    Column("importance", Integer, nullable=True),  # 1-5 星
    Column("created_at", Text, nullable=False),
)

files = Table(
    "files",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("stored_name", Text, nullable=False, unique=True),
    Column("original_name", Text, nullable=False),
    Column("size", Integer, nullable=False),
    Column("mime", Text, nullable=False, default="application/octet-stream"),
    Column("uploader_id", Integer, nullable=False),
    Column("created_at", Text, nullable=False),
)

# 随手记：全员可读，仅作者可改删；正文存 Markdown 原文
notes = Table(
    "notes",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", Integer, nullable=False),
    Column("title", Text, nullable=False),
    Column("body", Text, nullable=False, default=""),
    Column("created_at", Text, nullable=False),
    Column("updated_at", Text, nullable=False),
)

# 「不开放注册」按钮的极简点击计数（完整 PV/UV 归 v0.2）
register_clicks = Table(
    "register_clicks",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("cnt", Integer, nullable=False, default=0),
    Column("updated_at", Text, nullable=False, default=""),
)

# 建索引，加快查询
Index("ix_records_user_created", study_records.c.user_id, study_records.c.created_at)
Index("ix_records_created", study_records.c.created_at)
Index("ix_tasks_user_status", tasks.c.user_id, tasks.c.status)
Index("ix_notes_user_id", notes.c.user_id)
Index("ix_tokens_hash", auth_tokens.c.token_hash)
