"""yyy web app CLI 控制台。
"""
from __future__ import annotations

import json
import random
import shlex
import sqlite3
import sys
from datetime import timedelta
from pathlib import Path

import typer  # noqa: E402
from sqlalchemy import delete, func, select  # noqa: E402

from app import auth, bloggen, db, models
from app.config import (  # noqa: E402
    BACKUP_DIR, CONTENT_DIR, DATA_DIR, DB_PATH, NETDISK_DIR, iso, now, parse,
)

cli = typer.Typer(add_completion=False, no_args_is_help=False,
                  help="yyy web app 控制台")
db_app = typer.Typer(add_completion=False, help="数据库")
user_app = typer.Typer(add_completion=False, help="账号管理")
blog_app = typer.Typer(add_completion=False, help="静态博客")
cli.add_typer(db_app, name="db")
cli.add_typer(user_app, name="user")
cli.add_typer(blog_app, name="blog")

DEMO_PASSWORD = "demo1234"  # 仅本地 demo；上线前必须 db reset + user add 重建


@cli.callback()
def _root():
    pass


# ---------------------------------------------------------------- db
@db_app.command("init")
def db_init():
    db.init_db()
    typer.echo(f"数据库已就绪：{DB_PATH}")


@db_app.command("reset")
def db_reset():
    for suffix in ("", "-wal", "-shm"):
        Path(str(DB_PATH) + suffix).unlink(missing_ok=True)
    db.init_db()
    typer.echo("数据库已清空并重建（演示账号与数据已移除）。")


@db_app.command("seed")
def db_seed():
    """生成演示账号与可让热力图/甘特图立刻有内容的数据。"""
    db.init_db()
    rng = random.Random(20261117)
    created = []

    for name, display in (("demo", "我"), ("xiaoyu", "小雨")):
        exists = db.row(select(models.users).where(models.users.c.username == name))
        if exists:
            uid = exists["id"]
        else:
            uid = db.run(
                models.users.insert().values(
                    username=name, password_hash=auth.hash_password(DEMO_PASSWORD),
                    display_name=display, bio=f"{display}的学习记录", is_active=1,
                    created_at=iso(),
                )
            )
            created.append(name)

    me = db.row(select(models.users).where(models.users.c.username == "demo"))["id"]
    other = db.row(select(models.users).where(models.users.c.username == "xiaoyu"))["id"]

    today = now().date()
    task_titles = [
        "读完《数据库系统概念》索引章节", "刷完动态规划专题",
        "给博客加 tag 分类", "复习 TCP 三次握手", "写完课程设计开题报告",
        "整理 Linux 常用命令笔记", "看完 Redis 持久化", "做一遍计网真题",
    ]
    task_ids = []
    existing = db.scalar(select(func.count()).select_from(models.tasks)) or 0
    if not existing:
        for i, title in enumerate(task_titles):
            start = today - timedelta(days=36 - i * 5)
            end = start + timedelta(days=6 + rng.randint(0, 8))
            task_ids.append(
                db.run(
                    models.tasks.insert().values(
                        user_id=me, title=title,
                        status=("done" if i < 3 else "doing" if i < 6 else "todo"),
                        planned_start=start.isoformat(), planned_end=end.isoformat(),
                        completed_at=iso() if i < 3 else None,
                        created_at=iso(now() - timedelta(days=60)),
                    )
                )
            )

    details = [
        "把整章过了一遍，顺手把关键概念整理成了笔记。",
        "状态转移方程推了三遍，终于能在不看题解的情况下写出来。",
        "对着文档调了一下午，最后发现是配置写错了位置。",
        "复习了之前记的卡片，有几个点隔一阵再看理解更深了。",
        "把实验数据跑完并记录了结果，明天再对比一下。",
    ]
    insights = [
        "先写清楚数据结构再动手，返工少很多。",
        "看起来复杂的东西拆小之后就没那么吓人。",
        "日志比猜测可靠，遇到问题先看日志。",
        None, None,
    ]
    moods = ["今天状态不错。", "有点累但坚持下来了。", None, None, None]

    count = db.scalar(select(func.count()).select_from(models.study_records)) or 0
    if not count:
        for uid, total in ((me, 78), (other, 26)):
            for _ in range(total):
                d = rng.randint(0, 145)
                t = now() - timedelta(days=d, hours=rng.randint(0, 9), minutes=rng.randint(0, 59))
                tid = rng.choice(task_ids) if task_ids else None
                db.run(
                    models.study_records.insert().values(
                        user_id=uid,
                        completed_task_id=tid,
                        completed_task_text=None,
                        ongoing_task_id=None, ongoing_task_text=None,
                        duration_h=round(rng.uniform(0.3, 3.8) * 10) / 10,
                        detail=rng.choice(details),
                        insights=rng.choice(insights),
                        mood=rng.choice(moods),
                        importance=rng.choice([None, None, 3, 4, 5]),
                        created_at=iso(t),
                    )
                )

    typer.echo(
        f"演示数据就绪。新建账号：{', '.join(created) or '（已存在，未重复创建）'}\n"
        f"登录：demo / {DEMO_PASSWORD}（还有 xiaoyu，同密码）\n"
        "提醒：这是本地演示账号，上线前务必 db reset 后用 user add 重建。"
    )


@db_app.command("backup")
def db_backup():
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    out = BACKUP_DIR / f"app-{now().strftime('%Y%m%d-%H%M%S')}.db"
    src = sqlite3.connect(str(DB_PATH))
    dst = sqlite3.connect(str(out))
    try:
        src.backup(dst)  # 在线备份，WAL 安全
    finally:
        dst.close()
        src.close()
    typer.echo(f"备份完成：{out}")


# ---------------------------------------------------------------- user
@user_app.command("add")
def user_add(
    username: str,
    password: str = typer.Option(None, "--password", "-p", prompt=True,
                                 hide_input=True, confirmation_prompt=True),
    display: str = typer.Option("", "--display", "-d"),
):
    if db.row(select(models.users).where(models.users.c.username == username)):
        typer.echo("该用户名已存在", err=True)
        raise typer.Exit(1)
    db.init_db()
    db.run(
        models.users.insert().values(
            username=username, password_hash=auth.hash_password(password),
            display_name=display or username, bio="", is_active=1, created_at=iso(),
        )
    )
    typer.echo(f"账号 {username} 已创建")
    typer.echo("  登录名 : " + username + "   <- 登录时用这个")
    typer.echo("  昵称   : " + (display or username) + "   <- 仅供显示，不能用来登录")
    typer.echo("  提示   : 若之前输错被锁，执行 unlock 可立即解除等待时间")


@cli.command("unlock")
def unlock():
    """解除所有登录锁定：清空失败计数与等待时间（被锁住登不进时用）。"""
    db.init_db()
    n = db.run(delete(models.login_attempts))
    typer.echo(f"已清除 {n} 条失败/锁定记录，所有 IP 与账号现在都能立即重新登录。")


@cli.command("locks")
def locks():
    """查看当前登录失败计数与锁定状态。"""
    db.init_db()
    rs = db.rows(select(models.login_attempts).order_by(models.login_attempts.c.id))
    if not rs:
        typer.echo("当前没有任何失败或锁定记录。")
        return
    t = now()
    typer.echo(f"{'范围':<28}{'失败':<6}{'锁定到':<24}状态")
    for r in rs:
        until = parse(r["locked_until"])
        state = "锁定中" if (until and until > t) else "未锁定"
        typer.echo(f"{r['scope_key']:<28}{r['failures']:<6}{(r['locked_until'] or '-')[:19]:<24}{state}")


@user_app.command("list")
def user_list():
    us = db.rows(select(models.users).order_by(models.users.c.id))
    typer.echo(f"{'ID':<4}{'用户名':<16}{'昵称':<14}状态")
    for u in us:
        typer.echo(f"{u['id']:<4}{u['username']:<16}{u['display_name'] or '-':<14}"
                   f"{'启用' if u['is_active'] else '禁用'}")


@user_app.command("passwd")
def user_passwd(
    username: str,
    password: str = typer.Option(None, "--password", "-p", prompt=True,
                                 hide_input=True, confirmation_prompt=True),
):
    n = db.run(
        models.users.update()
        .where(models.users.c.username == username)
        .values(password_hash=auth.hash_password(password))
    )
    typer.echo("密码已更新" if n else "用户不存在", err=not n)
    if n:
        auth.revoke_all(db.row(select(models.users).where(
            models.users.c.username == username))["id"])


@user_app.command("disable")
def user_disable(username: str):
    n = db.run(
        models.users.update()
        .where(models.users.c.username == username)
        .values(is_active=0)
    )
    typer.echo("已禁用" if n else "用户不存在")


@user_app.command("revoke-tokens")
def user_revoke(username: str):
    u = db.row(select(models.users).where(models.users.c.username == username))
    if not u:
        typer.echo("用户不存在", err=True)
        raise typer.Exit(1)
    auth.revoke_all(u["id"])
    typer.echo(f"已撤销 {username} 的全部登录令牌（全端失效）")


# ---------------------------------------------------------------- blog
@blog_app.command("build")
def blog_build():
    """全量重建静态博客。29 篇实测约 0.5 秒，无需增量；
    归档/标签/搜索索引都依赖全部文章，全量最不容易出现缓存不一致。"""
    n = bloggen.build()
    typer.echo(f"静态博客已生成：{n} 篇文章 -> dist/")


@blog_app.command("add")
def blog_add(title: str):
    """新建一篇文章：按当天日期生成 md，自动填 title/date，tags 留空。

    例：blog add "my blog"  ->  content/posts/2026-11-17-my-blog.md
    中文标题同样可用：blog add "我的随笔" -> 2026-11-17-我的随笔.md
    """
    import re

    posts_dir = CONTENT_DIR / "posts"
    posts_dir.mkdir(parents=True, exist_ok=True)
    date = now().strftime("%Y-%m-%d")
    slug = re.sub(r"[^\w\u4e00-\u9fff\s-]", "", title.strip())
    slug = re.sub(r"[\s_]+", "-", slug)
    slug = re.sub(r"-+", "-", slug).strip("-") or "untitled"
    path = posts_dir / f"{date}-{slug}.md"
    if path.exists():
        typer.echo(f"文件已存在，未覆盖：{path}", err=True)
        raise typer.Exit(1)
    # title 用 JSON 引号包住，中文、冒号、引号等特殊字符都不会破坏 YAML frontmatter
    title_yaml = json.dumps(title.strip(), ensure_ascii=False)
    path.write_text(
        f"---\ntitle: {title_yaml}\ndate: {date}\ntime: {now().strftime('%H:%M')}\n"
        f"tags: []\n---\n\n"
        "Write what you wanna express.\n",
        encoding="utf-8",
    )
    typer.echo(f"已创建：{path.relative_to(CONTENT_DIR.parent.parent)}")
    typer.echo("写好正文后执行 blog build 即可全量刷新。")
    typer.echo("时间不确定时，可把 frontmatter 的 time 改成 XX:XX。")


# ---------------------------------------------------------------- 顶层
@cli.command("export")
def export_cmd(
    fmt: str = typer.Option("csv", "--format", "-f"),
    user: str = typer.Option("all", "--user", "-u"),
):
    """导出学习记录到 data/export.<csv|json>"""
    stmt = select(models.study_records, models.users.c.username.label("username")).select_from(
        models.study_records.join(models.users,
                                  models.users.c.id == models.study_records.c.user_id)
    )
    if user != "all":
        stmt = stmt.where(models.users.c.username == user)
    rs = db.rows(stmt)
    tm = {t["id"]: t["title"] for t in db.rows(select(models.tasks))}
    for r in rs:
        r["completed_title"] = tm.get(r["completed_task_id"]) or r["completed_task_text"]
    if fmt == "json":
        out = DATA_DIR / "export.json"
        out.write_text(json.dumps(rs, ensure_ascii=False, indent=1, default=str),
                       encoding="utf-8")
    else:
        import csv as _csv
        out = DATA_DIR / "export.csv"
        cols = ["id", "created_at", "username", "completed_title", "duration_h",
                "detail", "insights", "mood", "importance"]
        with out.open("w", newline="", encoding="utf-8-sig") as f:
            w = _csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
            w.writeheader()
            for r in rs:
                w.writerow({k: r.get(k) for k in cols})
    typer.echo(f"已导出 {len(rs)} 条 -> {out}")


@cli.command("stats")
def stats():
    db.init_db()
    typer.echo(f"用户数     : {db.scalar(select(func.count()).select_from(models.users))}")
    typer.echo(f"学习记录   : {db.scalar(select(func.count()).select_from(models.study_records))}")
    typer.echo(f"任务数     : {db.scalar(select(func.count()).select_from(models.tasks))}")
    typer.echo(f"网盘文件   : {db.scalar(select(func.count()).select_from(models.files))}")
    typer.echo(f"注册按钮点击: {db.scalar(select(models.register_clicks.c.cnt)) or 0}")
    used = sum(p.stat().st_size for p in NETDISK_DIR.rglob("*") if p.is_file())
    typer.echo(f"网盘占用   : {used / 1024 / 1024:.2f} MB / 100 MB 单文件上限")


@cli.command("run")
def run(host: str = "127.0.0.1", port: int = 8000, reload: bool = False):
    import uvicorn
    typer.echo(f"启动 http://{host}:{port}/  (博客) 与 /app/login (私有平台)")
    uvicorn.run("app.web:app", host=host, port=port, reload=reload)


@cli.command("demo")
def demo():
    """一键跑起本地 demo：建库 + 演示数据 + 生成博客。"""
    db.init_db()
    db_seed()
    n = bloggen.build()
    typer.echo(f"静态博客：{n} 篇。\n"
               f"下一步：.venv/bin/python cli.py run\n"
               f"然后打开 http://127.0.0.1:8000/ 和 http://127.0.0.1:8000/app/login")


def _repl_help(cmd):
    import click
    try:
        cmd.main(args=["--help"], prog_name="cli", standalone_mode=False)
    except (SystemExit, click.ClickException):
        pass
    typer.echo("\n常用：db reset / db seed / user list / user add 名字 -p 密码 / "
               "unlock / locks / blog add \"标题\" / blog build / stats / export -f csv")
    typer.echo("任意命令可加 --help 看参数；exit、quit、Ctrl-C 退出。")


def _repl():
    """交互式命令界面：运行 cli.py 不带参数即进入。"""
    import click
    from typer.main import get_command

    try:
        import readline  # noqa: F401  # 上下方向键翻历史
    except ImportError:
        pass
    cmd = get_command(cli)
    typer.echo("yyy web app 控制台  ·  输入 help 看命令，exit 或 Ctrl-C 退出")
    while True:
        try:
            line = input("yyy> ").strip()
        except (KeyboardInterrupt, EOFError):
            typer.echo("\n再见。")
            break
        if not line:
            continue
        if line in ("exit", "quit", "q", ":q"):
            typer.echo("再见。")
            break
        if line in ("help", "?", "h"):
            _repl_help(cmd)
            continue
        try:
            args = shlex.split(line)
        except ValueError as e:
            typer.echo(f"输入解析失败：{e}（含空格的参数请加引号）")
            continue
        try:
            cmd.main(args=args, prog_name="cli", standalone_mode=False)
        except (KeyboardInterrupt, EOFError):
            typer.echo("\n（命令已中断）")
        except SystemExit as e:
            if e.code not in (0, None):
                typer.echo(f"命令退出码 {e.code}")
        except click.ClickException as e:
            e.show()
        except click.exceptions.Abort:
            typer.echo("已取消")
        except Exception as e:  # noqa: BLE001 - REPL 不应因单条命令崩溃
            typer.echo(f"执行出错：{type(e).__name__}: {e}")

def main() -> None:
    """入口：无参数进交互界面，带参数走一次性命令。"""
    if len(sys.argv) > 1:
        cli()
    else:
        _repl()


if __name__ == "__main__":
    main()
