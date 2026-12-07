"""FastAPI 应用：页面路由 / JSON API。

v0.1 为降低复杂度，两个 APIRouter 集中在同一文件；二期再拆到 routers/。
静态博客由 Nginx（本地由 StaticFiles）直出 dist/，动态应用只处理 /app/**。
"""
from __future__ import annotations

import csv
import io
import json

from fastapi import (
    APIRouter, Depends, FastAPI, Form, HTTPException, Request,
)
from fastapi.responses import PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import delete, desc, func, select, update

from . import auth, bloggen, db, models, services
from .config import DIST_DIR, REMEMBER_DAYS, SESSION_DAYS, STATIC_DIR, iso, now
from .templating import render, safe_markdown

app = None  # 由 create_app() 构造，见文件末尾

RECORDS_PER_PAGE = 20


def _keep_task_ids(src: dict | None, id_key: str, choice_key: str) -> set[int]:
    """编辑记录时保留当前引用的任务，即使它已经是 done。"""
    if not src:
        return set()
    if src.get(id_key):
        return {int(src[id_key])}
    choice = str(src.get(choice_key) or "")
    if choice.startswith("existing:"):
        try:
            return {int(choice.split(":", 1)[1])}
        except ValueError:
            pass
    return set()


def _record_form_ctx(u, record: dict | None = None, error: str = "",
                     action: str = "/app/records/new", editing: bool = False,
                     values: dict | None = None) -> dict:
    """学习记录表单的公共上下文：新建与编辑共用同一模板。"""
    all_tasks = db.rows(
        select(models.tasks)
        .where(models.tasks.c.user_id == u["id"])
        .order_by(desc(models.tasks.c.id))
    )
    src = record or values
    keep_completed = _keep_task_ids(src, "completed_task_id", "completed_choice")
    keep_ongoing = _keep_task_ids(src, "ongoing_task_id", "ongoing_choice")
    completed_tasks = [t for t in all_tasks
                       if t["status"] != "done" or t["id"] in keep_completed]
    ongoing_tasks = [t for t in all_tasks
                     if t["status"] != "done" or t["id"] in keep_ongoing]
    form = dict(
        action=action, editing=editing, error=error,
        completed_tasks=completed_tasks, ongoing_tasks=ongoing_tasks,
        today_h=services.today_hours(u["id"]),
        completed_choice="custom", completed_custom="",
        ongoing_choice="none", ongoing_custom="",
        duration_h=1.0, detail="", insights="", mood="", importance="",
    )
    if record:
        completed_id = record.get("completed_task_id")
        ongoing_id = record.get("ongoing_task_id")
        form.update(
            completed_choice=(f"existing:{completed_id}" if completed_id
                              else record.get("completed_choice", "custom")),
            completed_custom=record.get("completed_custom",
                                        record.get("completed_task_text") or ""),
            ongoing_choice=(f"existing:{ongoing_id}" if ongoing_id
                            else record.get("ongoing_choice",
                                            "custom" if record.get("ongoing_task_text") else "none")),
            ongoing_custom=record.get("ongoing_custom",
                                      record.get("ongoing_task_text") or ""),
            duration_h=record.get("duration_h", 1.0), detail=record.get("detail", ""),
            insights=record.get("insights") or "", mood=record.get("mood") or "",
            importance=str(record.get("importance") or ""),
        )
    if values:
        form.update(values)
    return form


def _record_save(u, v: dict) -> str | None:
    """校验并写入学习记录；返回错误文案或 None。"""
    try:
        dh = float(v.get("duration_h", 0))
    except (TypeError, ValueError):
        dh = 0.0
    if dh <= 0 or dh > 24:
        return "耗时需在 0.1 ~ 24 小时之间"
    if not v.get("detail", "").strip():
        return "「任务完成情况」是必填项"
    ch = v.get("completed_choice", "")
    if ch == "custom" and not v.get("completed_custom", "").strip():
        return "请填写自定义的任务名称"
    if ch != "custom" and not ch.startswith("existing:"):
        return "请选择或新建一个已完成任务"

    today = now().date().isoformat()

    def resolve(choice: str, custom: str, status: str):
        if choice.startswith("existing:"):
            try:
                tid = int(choice.split(":", 1)[1])
            except ValueError:
                return None, None
            t = db.row(
                select(models.tasks).where(
                    models.tasks.c.id == tid, models.tasks.c.user_id == u["id"]
                )
            )
            if not t:
                return None, None
            # 新建记录时选择已有任务作为「已完成」，即视为该任务完成并封口；
            # 编辑旧记录只改记录的引用，不回写任务状态和日期。
            if status == "done" and not v.get("_rid") and t["status"] != "done":
                db.run(
                    update(models.tasks)
                    .where(models.tasks.c.id == tid)
                    .values(
                        status="done", completed_at=iso(),
                        planned_start=t["planned_start"] or today,
                    )
                )
            elif status == "doing" and t["status"] == "todo":
                db.run(
                    update(models.tasks)
                    .where(models.tasks.c.id == tid)
                    .values(status="doing",
                            planned_start=t["planned_start"] or today)
                )
            return tid, t["title"]
        if choice == "custom" and custom.strip():
            tid = db.run(
                models.tasks.insert().values(
                    user_id=u["id"], title=custom.strip(), status=status,
                    planned_start=today,
                    completed_at=iso() if status == "done" else None,
                    created_at=iso(),
                )
            )
            return tid, custom.strip()
        return None, None

    cid, ctext = resolve(ch, v.get("completed_custom", ""), "done")
    oid, otext = resolve(v.get("ongoing_choice", ""), v.get("ongoing_custom", ""), "doing")
    imp_s = str(v.get("importance") or "")
    imp = int(imp_s) if imp_s.isdigit() and 1 <= int(imp_s) <= 5 else None
    values = dict(
        completed_task_id=cid, completed_task_text=ctext,
        ongoing_task_id=oid, ongoing_task_text=otext,
        duration_h=dh, detail=v["detail"].strip(),
        insights=v.get("insights", "").strip() or None,
        mood=v.get("mood", "").strip() or None, importance=imp,
    )
    if v.get("_rid"):
        db.run(
            models.study_records.update()
            .where(
                models.study_records.c.id == v["_rid"],
                models.study_records.c.user_id == u["id"],
            )
            .values(**values)
        )  # 保留原 created_at，热力图日期不漂移
    else:
        db.run(
            models.study_records.insert().values(
                user_id=u["id"], created_at=iso(), **values
            )
        )
    return None


def client_ip(request: Request) -> str:
    xff = request.headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else "0.0.0.0"


def _users() -> list[dict]:
    return db.rows(
        select(models.users)
        .where(models.users.c.is_active == 1)
        .order_by(models.users.c.id)
    )


def _task_map() -> dict[int, str]:
    return {t["id"]: t["title"] for t in db.rows(select(models.tasks))}


def _enrich(records: list[dict]) -> list[dict]:
    tm = _task_map()
    for r in records:
        # 快照优先：任务被改名或删除后，历史记录仍显示当时填写的标题
        r["completed_title"] = r["completed_task_text"] or tm.get(r["completed_task_id"])
        r["ongoing_title"] = r["ongoing_task_text"] or tm.get(r["ongoing_task_id"])
    return records


def _records_query():
    return (
        select(models.study_records, models.users.c.username.label("username"))
        .select_from(
            models.study_records.join(
                models.users, models.users.c.id == models.study_records.c.user_id
            )
        )
        .order_by(desc(models.study_records.c.id))
    )


def _valid_view(target: int, current: dict) -> int:
    ids = [u["id"] for u in _users()]
    return target if target in ids else current["id"]


# ================================================================ 页面路由
pages = APIRouter(prefix="/app")


def _render_login(request: Request, error: str = "", notice: str = "", username: str = "",
                  status_code: int = 200, force_captcha: bool = False):
    keys = auth.login_keys(client_ip(request), username)
    cid, question = "", ""
    if force_captcha or auth.captcha_needed(keys):
        cid, question = auth.new_captcha()
    resp = render(
        "login.html",
        status_code=status_code,
        error=error,
        notice=notice,
        username=username,
        captcha_question=question,
        remember_days=REMEMBER_DAYS,
    )
    if cid:
        resp.set_cookie("cap_id", cid, max_age=300, httponly=True, samesite="lax", path="/")
    return resp


@pages.get("/login")
def login_get(request: Request, msg: str = ""):
    if auth.current_user(request):
        return RedirectResponse("/app/", status_code=303)
    return _render_login(request, notice=msg)


@pages.post("/login")
def login_post(
    request: Request,
    username: str = Form(""),
    password: str = Form(""),
    remember: str = Form(""),
    captcha: str = Form(""),
):
    username = username.strip()
    keys = auth.login_keys(client_ip(request), username)

    locked, wait = auth.lock_state(keys)
    if locked:
        return _render_login(request, error=f"尝试过于频繁，请约 {wait // 60 + 1} 分钟后再试",
                             username=username, status_code=429)

    if auth.captcha_needed(keys):
        if not auth.check_captcha(request.cookies.get("cap_id"), captcha):
            auth.record_failure(keys)
            return _render_login(request, error="验证码不正确，请重新计算",
                                 username=username, status_code=400, force_captcha=True)

    u = db.row(
        select(models.users).where(
            models.users.c.username == username, models.users.c.is_active == 1
        )
    )
    if not u or not auth.verify_password(password, u["password_hash"]):
        auth.record_failure(keys)  # 统一错误信息，防用户枚举
        return _render_login(request, error="用户名或密码错误", username=username,
                             status_code=401)

    auth.clear_failures(keys)
    resp = RedirectResponse("/app/", status_code=303)
    auth.set_login_cookies(resp, u["id"], remember == "1")
    resp.delete_cookie("cap_id", path="/")
    return resp


@pages.post("/logout")
def logout(request: Request, u=Depends(auth.require_user), _=Depends(auth.check_csrf)):
    resp = RedirectResponse("/app/login?msg=已退出登录", status_code=303)
    auth.clear_login_cookies(resp, request)
    return resp


@pages.get("/register")
def register_get(request: Request):
    db.run(
        update(models.register_clicks).values(
            cnt=models.register_clicks.c.cnt + 1, updated_at=iso()
        )
    )
    clicks = db.scalar(select(models.register_clicks.c.cnt)) or 0
    return render("register.html", clicks=clicks)


@pages.get("/")
def dashboard(request: Request, user_id: int = 0, year: int = 0,
              u=Depends(auth.require_user)):
    users = _users()
    view_user = _valid_view(user_id, u)
    y = year or now().year
    years = sorted({now().year - i for i in range(3)} | {y})
    return render(
        "dashboard.html",
        **auth.tctx(
            request, u, active="dash", users=users, view_user=view_user,
            year=y, years=years,
            summary=services.summary(view_user),
            heatmap_payload={"year": y, "data": services.heatmap(view_user, y)},
            trend_payload=services.trend(view_user),
        ),
    )


@pages.get("/records")
def records_list(request: Request, user: str = "all", page: int = 1,
                 u=Depends(auth.require_user)):
    stmt = _records_query()
    count_stmt = select(func.count()).select_from(models.study_records)
    filter_id: object = "all"
    if user != "all" and user.isdigit():
        fid = int(user)
        if fid in [x["id"] for x in _users()]:
            stmt = stmt.where(models.study_records.c.user_id == fid)
            count_stmt = count_stmt.where(models.study_records.c.user_id == fid)
            filter_id = fid
    total = db.scalar(count_stmt) or 0
    pages = max(1, (total + RECORDS_PER_PAGE - 1) // RECORDS_PER_PAGE)
    page = min(max(1, page), pages)
    records = _enrich(db.rows(stmt.limit(RECORDS_PER_PAGE).offset((page - 1) * RECORDS_PER_PAGE)))
    return render(
        "records.html",
        **auth.tctx(request, u, active="records", records=records,
                    users=_users(), filter_id=filter_id,
                    page=page, pages=pages, total=total),
    )


@pages.get("/records/new")
def record_new_get(request: Request, error: str = "", u=Depends(auth.require_user)):
    return render(
        "record_new.html",
        **auth.tctx(request, u, active="new", **_record_form_ctx(u, error=error)),
    )


@pages.post("/records/new")
def record_new_post(
    request: Request,
    completed_choice: str = Form(""),
    completed_custom: str = Form(""),
    ongoing_choice: str = Form(""),
    ongoing_custom: str = Form(""),
    duration_h: float = Form(0.0),
    detail: str = Form(""),
    insights: str = Form(""),
    mood: str = Form(""),
    importance: str = Form(""),
    u=Depends(auth.require_user),
    _=Depends(auth.check_csrf),
):
    values = dict(
        completed_choice=completed_choice, completed_custom=completed_custom,
        ongoing_choice=ongoing_choice, ongoing_custom=ongoing_custom,
        duration_h=duration_h, detail=detail, insights=insights,
        mood=mood, importance=importance,
    )
    err = _record_save(u, values)
    if err:
        return render(
            "record_new.html",
            status_code=400,
            **auth.tctx(request, u, active="new",
                        **_record_form_ctx(u, error=err, values=values)),
        )
    return RedirectResponse("/app/records", status_code=303)


@pages.get("/records/{rid}")
def record_detail(rid: int, request: Request, u=Depends(auth.require_user)):
    r = db.row(_records_query().where(models.study_records.c.id == rid))
    if not r:
        raise HTTPException(status_code=404, detail="记录不存在")
    _enrich([r])
    return render("record_detail.html", **auth.tctx(request, u, active="records", r=r))


def _owned_record(rid: int, u):
    r = db.row(
        select(models.study_records).where(
            models.study_records.c.id == rid,
            models.study_records.c.user_id == u["id"],
        )
    )
    if not r:
        raise HTTPException(status_code=403, detail="只能修改自己的记录")
    return r


@pages.get("/records/{rid}/edit")
def record_edit_get(rid: int, request: Request, error: str = "",
                    u=Depends(auth.require_user)):
    r = _owned_record(rid, u)
    return render(
        "record_new.html",
        **auth.tctx(
            request, u, active="new",
            **_record_form_ctx(u, record=r, error=error,
                               action=f"/app/records/{rid}/edit", editing=True),
        ),
    )


@pages.post("/records/{rid}/edit")
def record_edit_post(
    rid: int, request: Request,
    completed_choice: str = Form(""), completed_custom: str = Form(""),
    ongoing_choice: str = Form(""), ongoing_custom: str = Form(""),
    duration_h: float = Form(0.0), detail: str = Form(""),
    insights: str = Form(""), mood: str = Form(""), importance: str = Form(""),
    u=Depends(auth.require_user), _=Depends(auth.check_csrf),
):
    _owned_record(rid, u)
    values = dict(
        completed_choice=completed_choice, completed_custom=completed_custom,
        ongoing_choice=ongoing_choice, ongoing_custom=ongoing_custom,
        duration_h=duration_h, detail=detail, insights=insights,
        mood=mood, importance=importance, _rid=rid,
    )
    err = _record_save(u, values)
    if err:
        return render(
            "record_new.html", status_code=400,
            **auth.tctx(
                request, u, active="new",
                **_record_form_ctx(u, record=values, error=err,
                                   action=f"/app/records/{rid}/edit", editing=True,
                                   values=values),
            ),
        )
    return RedirectResponse("/app/records", status_code=303)


@pages.post("/records/{rid}/delete")
def record_delete(rid: int, request: Request,
                  u=Depends(auth.require_user), _=Depends(auth.check_csrf)):
    _owned_record(rid, u)
    db.run(delete(models.study_records).where(models.study_records.c.id == rid))
    return RedirectResponse("/app/records", status_code=303)


@pages.get("/tasks")
def tasks_page(request: Request, u=Depends(auth.require_user)):
    tasks = db.rows(
        select(models.tasks)
        .where(models.tasks.c.user_id == u["id"])
        .order_by(models.tasks.c.planned_start, models.tasks.c.id)
    )
    return render(
        "tasks.html",
        **auth.tctx(request, u, active="tasks", tasks=tasks,
                    gantt_payload={"tasks": services.gantt(u["id"])}),
    )


@pages.post("/tasks")
def tasks_post(
    request: Request,
    title: str = Form(""),
    status: str = Form("todo"),
    planned_start: str = Form(""),
    u=Depends(auth.require_user),
    _=Depends(auth.check_csrf),
):
    if title.strip():
        db.run(
            models.tasks.insert().values(
                user_id=u["id"], title=title.strip(),
                status=status if status in ("todo", "doing", "done") else "todo",
                planned_start=planned_start or None,
                completed_at=iso() if status == "done" else None,
                created_at=iso(),
            )
        )
    return RedirectResponse("/app/tasks", status_code=303)


def _owned_task(tid: int, u):
    t = db.row(
        select(models.tasks).where(
            models.tasks.c.id == tid, models.tasks.c.user_id == u["id"]
        )
    )
    if not t:
        raise HTTPException(status_code=403, detail="只能修改自己的任务")
    return t


@pages.post("/tasks/{tid}/update")
def task_update(
    tid: int, request: Request,
    title: str = Form(""), status: str = Form("todo"),
    planned_start: str = Form(""),
    u=Depends(auth.require_user), _=Depends(auth.check_csrf),
):
    t = _owned_task(tid, u)
    if not title.strip():
        return RedirectResponse("/app/tasks?msg=empty-title", status_code=303)
    status = status if status in ("todo", "doing", "done") else "todo"
    db.run(
        update(models.tasks)
        .where(models.tasks.c.id == tid)
        .values(
            title=title.strip()[:200],
            status=status,
            planned_start=planned_start or None,
            # 已完成任务再次编辑时保留原完成日，避免甘特图终点被改到今天
            completed_at=(t["completed_at"] or iso()) if status == "done" else None,
        )
    )
    return RedirectResponse("/app/tasks", status_code=303)


@pages.post("/tasks/{tid}/delete")
def task_delete(tid: int, request: Request,
                u=Depends(auth.require_user), _=Depends(auth.check_csrf)):
    t = _owned_task(tid, u)
    # 删除前把标题回填到引用它的记录，避免详情里变成「—」
    for col, text_col in (
        (models.study_records.c.completed_task_id, models.study_records.c.completed_task_text),
        (models.study_records.c.ongoing_task_id, models.study_records.c.ongoing_task_text),
    ):
        db.run(
            update(models.study_records)
            .where(col == tid, text_col.is_(None))
            .values(**{text_col.name: t["title"]})
        )
    db.run(delete(models.tasks).where(models.tasks.c.id == tid))
    return RedirectResponse("/app/tasks", status_code=303)


@pages.get("/me")
def me_page(request: Request, msg: str = "", u=Depends(auth.require_user)):
    return render("me.html", **auth.tctx(
        request, u, active="me", notice="已保存" if msg == "saved" else ""
    ))


@pages.post("/me")
def me_update(
    request: Request,
    display_name: str = Form(""),
    bio: str = Form(""),
    u=Depends(auth.require_user),
    _=Depends(auth.check_csrf),
):
    name = display_name.strip()[:50] or u["username"]
    db.run(
        update(models.users)
        .where(models.users.c.id == u["id"])
        .values(display_name=name, bio=bio.strip()[:2000])
    )
    return RedirectResponse("/app/me?msg=saved", status_code=303)


# ================================================================ 随手记
def _notes_query():
    return (
        select(models.notes, models.users.c.username.label("author"))
        .select_from(
            models.notes.join(models.users, models.users.c.id == models.notes.c.user_id)
        )
        .order_by(desc(models.notes.c.id))
    )


def _note_form_ctx(note: dict | None = None, error: str = "",
                   values: dict | None = None, action: str = "/app/notes/new",
                   editing: bool = False) -> dict:
    form = dict(action=action, editing=editing, error=error, title="", body="")
    if note:
        form.update(title=note["title"], body=note["body"])
    if values:
        form.update(values)
    return form


@pages.get("/notes")
def notes_list(request: Request, u=Depends(auth.require_user)):
    return render(
        "notes.html",
        **auth.tctx(request, u, active="notes", notes=db.rows(_notes_query())),
    )


@pages.get("/notes/new")
def note_new_get(request: Request, error: str = "", u=Depends(auth.require_user)):
    return render(
        "note_edit.html",
        **auth.tctx(request, u, active="notes", **_note_form_ctx(error=error)),
    )


@pages.post("/notes/new")
def note_new_post(request: Request, title: str = Form(""), body: str = Form(""),
                  u=Depends(auth.require_user), _=Depends(auth.check_csrf)):
    if not title.strip() or not body.strip():
        return render(
            "note_edit.html", status_code=400,
            **auth.tctx(request, u, active="notes", **_note_form_ctx(
                error="标题和正文都要填", values={"title": title, "body": body})),
        )
    t = iso()
    nid = db.run(
        models.notes.insert().values(
            user_id=u["id"], title=title.strip()[:200], body=body,
            created_at=t, updated_at=t,
        )
    )
    return RedirectResponse(f"/app/notes/{nid}", status_code=303)


@pages.get("/notes/{nid}")
def note_detail(nid: int, request: Request, u=Depends(auth.require_user)):
    n = db.row(_notes_query().where(models.notes.c.id == nid))
    if not n:
        raise HTTPException(status_code=404, detail="笔记不存在")
    return render(
        "note_detail.html",
        **auth.tctx(request, u, active="notes", n=n, html=safe_markdown(n["body"])),
    )


def _owned_note(nid: int, u):
    n = db.row(
        select(models.notes).where(
            models.notes.c.id == nid, models.notes.c.user_id == u["id"]
        )
    )
    if not n:
        raise HTTPException(status_code=403, detail="只能修改自己的笔记")
    return n


@pages.get("/notes/{nid}/edit")
def note_edit_get(nid: int, request: Request, u=Depends(auth.require_user)):
    n = _owned_note(nid, u)
    return render(
        "note_edit.html",
        **auth.tctx(request, u, active="notes", **_note_form_ctx(
            note=n, action=f"/app/notes/{nid}/edit", editing=True)),
    )


@pages.post("/notes/{nid}/edit")
def note_edit_post(nid: int, request: Request, title: str = Form(""),
                   body: str = Form(""), u=Depends(auth.require_user),
                   _=Depends(auth.check_csrf)):
    n = _owned_note(nid, u)
    if not title.strip() or not body.strip():
        return render(
            "note_edit.html", status_code=400,
            **auth.tctx(request, u, active="notes", **_note_form_ctx(
                note=n, error="标题和正文都要填",
                values={"title": title, "body": body},
                action=f"/app/notes/{nid}/edit", editing=True)),
        )
    db.run(
        update(models.notes)
        .where(models.notes.c.id == nid)
        .values(title=title.strip()[:200], body=body, updated_at=iso())
    )
    return RedirectResponse(f"/app/notes/{nid}", status_code=303)


@pages.post("/notes/{nid}/delete")
def note_delete(nid: int, request: Request,
                u=Depends(auth.require_user), _=Depends(auth.check_csrf)):
    _owned_note(nid, u)
    db.run(delete(models.notes).where(models.notes.c.id == nid))
    return RedirectResponse("/app/notes", status_code=303)


@pages.get("/export")
def export_records(request: Request, format: str = "csv", user: str = "me",
                   u=Depends(auth.require_user)):
    stmt = _records_query()
    if user != "all":
        stmt = stmt.where(models.study_records.c.user_id == u["id"])
    records = _enrich(db.rows(stmt))
    cols = ["id", "created_at", "username", "completed_title", "ongoing_title",
            "duration_h", "detail", "insights", "mood", "importance"]
    if format == "json":
        payload = [{k: r.get(k) for k in cols} for r in records]
        body = json.dumps(payload, ensure_ascii=False, indent=1, default=str)
        media, ext = "application/json; charset=utf-8", "json"
    else:
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in records:
            w.writerow({k: r.get(k) for k in cols})
        body, media, ext = buf.getvalue(), "text/csv; charset=utf-8", "csv"
    resp = PlainTextResponse(body, media_type=media)
    resp.headers["Content-Disposition"] = f'attachment; filename="study-records.{ext}"'
    return resp


# ================================================================ JSON API
api = APIRouter(prefix="/app/api")


@api.get("/records/today")
def api_today(u=Depends(auth.require_api_user)):
    return {"hours": services.today_hours(u["id"])}


@api.get("/stats/summary")
def api_summary(user_id: int = 0, u=Depends(auth.require_api_user)):
    return services.summary(_valid_view(user_id, u))


@api.get("/stats/heatmap")
def api_heatmap(user_id: int = 0, year: int = 0, u=Depends(auth.require_api_user)):
    y = year or now().year
    return {"year": y, "data": services.heatmap(_valid_view(user_id, u), y)}


@api.get("/stats/trend")
def api_trend(user_id: int = 0, u=Depends(auth.require_api_user)):
    return services.trend(_valid_view(user_id, u))


@api.get("/tasks/gantt")
def api_gantt(user_id: int = 0, u=Depends(auth.require_api_user)):
    return {"tasks": services.gantt(_valid_view(user_id, u))}


# ================================================================ 组装


def create_app() -> FastAPI:
    application = FastAPI(title="yyy web app v0.5", docs_url=None, redoc_url=None)
    db.init_db()  # 幂等：新增表（如 notes）在旧库上也能自动建好

    @application.middleware("http")
    async def _renew_sid(request: Request, call_next):
        response = await call_next(request)
        sid = request.scope.setdefault("state", {}).get("new_sid")
        if sid:
            response.set_cookie("sid", sid, max_age=SESSION_DAYS * 86400, **auth.COOKIE_KW)
        return response

    @application.exception_handler(auth.NeedLogin)
    async def _need_login(request: Request, exc):
        return RedirectResponse("/app/login", status_code=303)

    application.include_router(api)
    application.include_router(pages)

    # 静态资源优先，博客放最后（捕获所有未匹配路径）
    application.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    application.mount("/", StaticFiles(directory=str(DIST_DIR), html=True), name="blog")
    return application


# dist 尚未构建时先生成一次，保证应用起来就有博客可看
if not (DIST_DIR / "index.html").exists():
    bloggen.build()

app = create_app()
