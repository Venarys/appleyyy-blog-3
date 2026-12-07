"""认证与安全。

组合（见 tech_architecture.md §6）：
  - argon2 密码哈希（argon2-cffi 装不上时自动降级到标准库 scrypt）
  - session(7d) + remember(180d) token，DB 只存 sha256
  - 登录防爆破：IP / 用户名双维度计数 + 5 次锁定 + 指数退避
  - 失败 3 次后触发「纯文本算术验证码」（开销最低的方案，见确认稿决策 2）
  - CSRF：SameSite=Lax cookie + 表单隐藏字段（由 sid 派生）
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import time
from datetime import timedelta

from fastapi import Form, HTTPException, Request
from sqlalchemy import delete, insert, select, update

from . import db, models
from .config import (
    CAPTCHA_AFTER,
    LOCK_STEPS,
    LOGIN_MAX_FAILURES,
    LOGIN_WINDOW,
    REMEMBER_DAYS,
    SESSION_DAYS,
    iso,
    now,
    parse,
)

# ---------------------------------------------------------------- 密码哈希

try:
    from argon2 import PasswordHasher

    _hasher = PasswordHasher()
    _HAS_ARGON = True
except Exception:  # pragma: no cover - 仅在依赖缺失时走
    _hasher = None
    _HAS_ARGON = False

_SCRYPT_N = 2**14


def hash_password(password: str) -> str:
    if _HAS_ARGON:
        return "argon2$" + _hasher.hash(password)
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode(), salt=salt, n=_SCRYPT_N, r=8, p=1)
    return "scrypt$" + salt.hex() + "$" + dk.hex()


def verify_password(password: str, stored: str) -> bool:
    try:
        if stored.startswith("argon2$") and _HAS_ARGON:
            return _hasher.verify(stored[len("argon2$") :], password)
        if stored.startswith("scrypt$"):
            _, salt_hex, dk_hex = stored.split("$")
            dk = hashlib.scrypt(
                password.encode(), salt=bytes.fromhex(salt_hex), n=_SCRYPT_N, r=8, p=1
            )
            return hmac.compare_digest(dk.hex(), dk_hex)
    except Exception:
        return False
    return False


# ---------------------------------------------------------------- Token / Cookie

COOKIE_KW = dict(
    httponly=True,
    samesite="lax",
    path="/",
    # 本地 HTTP 调试默认关闭；线上 systemd 设置 APP_COOKIE_SECURE=1
    secure=os.environ.get("APP_COOKIE_SECURE", "0") == "1",
)


def _new_token() -> str:
    return secrets.token_urlsafe(32)


def _th(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def issue_token(user_id: int, kind: str, days: int) -> str:
    raw = _new_token()
    t = now()
    db.run(
        models.auth_tokens.insert().values(
            user_id=user_id,
            token_hash=_th(raw),
            kind=kind,
            expires_at=iso(t + timedelta(days=days)),
            created_at=iso(t),
            last_used_at=iso(t),
            revoked=0,
        )
    )
    return raw


def user_for_token(raw: str | None, kind: str):
    if not raw:
        return None
    t = db.row(
        select(models.auth_tokens).where(
            models.auth_tokens.c.token_hash == _th(raw),
            models.auth_tokens.c.kind == kind,
            models.auth_tokens.c.revoked == 0,
        )
    )
    if not t:
        return None
    exp = parse(t["expires_at"])
    if not exp or exp < now():
        return None
    u = db.row(
        select(models.users).where(
            models.users.c.id == t["user_id"], models.users.c.is_active == 1
        )
    )
    if u:
        db.run(
            update(models.auth_tokens)
            .where(models.auth_tokens.c.id == t["id"])
            .values(last_used_at=iso())
        )
    return u


def revoke_token(raw: str | None) -> None:
    if raw:
        db.run(
            update(models.auth_tokens)
            .where(models.auth_tokens.c.token_hash == _th(raw))
            .values(revoked=1)
        )


def revoke_all(user_id: int) -> None:
    db.run(
        update(models.auth_tokens)
        .where(models.auth_tokens.c.user_id == user_id)
        .values(revoked=1)
    )


def set_login_cookies(resp, user_id: int, remember: bool) -> None:
    sid = issue_token(user_id, "session", SESSION_DAYS)
    resp.set_cookie("sid", sid, max_age=SESSION_DAYS * 86400, **COOKIE_KW)
    if remember:
        rid = issue_token(user_id, "remember", REMEMBER_DAYS)
        resp.set_cookie("rid", rid, max_age=REMEMBER_DAYS * 86400, **COOKIE_KW)
    else:
        resp.delete_cookie("rid", path="/")


def clear_login_cookies(resp, request: Request) -> None:
    revoke_token(request.cookies.get("sid"))
    revoke_token(request.cookies.get("rid"))
    resp.delete_cookie("sid", path="/")
    resp.delete_cookie("rid", path="/")
    resp.delete_cookie("cap_id", path="/")


# ---------------------------------------------------------------- 登录防爆破


def login_keys(ip: str, username: str) -> list[str]:
    return [f"ip:{ip}", "user:" + (username or "").strip().lower()]


def _attempt(scope_key: str):
    return db.row(
        select(models.login_attempts).where(
            models.login_attempts.c.scope_key == scope_key
        )
    )


def lock_state(keys: list[str]) -> tuple[bool, int]:
    t = now()
    for k in keys:
        r = _attempt(k)
        if r and r["locked_until"]:
            until = parse(r["locked_until"])
            if until and until > t:
                return True, int((until - t).total_seconds())
    return False, 0


def captcha_needed(keys: list[str]) -> bool:
    return any((r := _attempt(k)) and r["failures"] >= CAPTCHA_AFTER for k in keys)


def record_failure(keys: list[str]) -> None:
    t = now()
    for k in keys:
        r = _attempt(k)
        if not r:
            db.run(
                models.login_attempts.insert().values(
                    scope_key=k,
                    failures=1,
                    first_failed_at=iso(t),
                    locked_until=None,
                    updated_at=iso(t),
                )
            )
            continue
        first = parse(r["first_failed_at"])
        window_expired = (not first) or (t - first).total_seconds() > LOGIN_WINDOW
        fails = 1 if window_expired else r["failures"] + 1
        locked_until = None
        if fails >= LOGIN_MAX_FAILURES:
            idx = min(fails - LOGIN_MAX_FAILURES, len(LOCK_STEPS) - 1)
            locked_until = iso(t + timedelta(seconds=LOCK_STEPS[idx]))
        db.run(
            update(models.login_attempts)
            .where(models.login_attempts.c.scope_key == k)
            .values(
                failures=fails,
                first_failed_at=iso(t) if window_expired else (r["first_failed_at"] or iso(t)),
                locked_until=locked_until,
                updated_at=iso(t),
            )
        )


def clear_failures(keys: list[str]) -> None:
    db.run(
        delete(models.login_attempts).where(
            models.login_attempts.c.scope_key.in_(keys)
        )
    )


# ---------------------------------------------------------------- 验证码（纯文本算术，零依赖）

_CAPTCHAS: dict[str, dict] = {}
_CAPTCHA_TTL = 300


def _purge_captchas() -> None:
    t = time.time()
    for k in [k for k, v in _CAPTCHAS.items() if v["exp"] < t]:
        _CAPTCHAS.pop(k, None)


def new_captcha() -> tuple[str, str]:
    """返回 (captcha_id, 题目)。答案只留在服务端进程内存中。"""
    _purge_captchas()
    a, b = secrets.randbelow(9) + 1, secrets.randbelow(9) + 1
    if secrets.randbelow(2):
        question, answer = f"{a} + {b} = ?", a + b
    else:
        hi, lo = max(a, b), min(a, b)
        question, answer = f"{hi} - {lo} = ?", hi - lo
    cid = _new_token()
    _CAPTCHAS[cid] = {"answer": str(answer), "exp": time.time() + _CAPTCHA_TTL}
    return cid, question


def check_captcha(cid: str | None, answer: str | None) -> bool:
    _purge_captchas()
    c = _CAPTCHAS.pop(cid or "", None)
    return bool(c and hmac.compare_digest(c["answer"], (answer or "").strip()))


# ---------------------------------------------------------------- CSRF


def make_csrf(request: Request) -> str:
    return hashlib.sha256(
        ("csrf:" + (request.cookies.get("sid") or "")).encode()
    ).hexdigest()


def check_csrf(request: Request, csrf_token: str = Form("")) -> None:
    if not hmac.compare_digest(csrf_token or "", make_csrf(request)):
        raise HTTPException(status_code=403, detail="CSRF 校验失败，请刷新页面重试")


# ---------------------------------------------------------------- 依赖


class NeedLogin(Exception):
    """页面未登录 -> 由 main 的异常处理器 303 到登录页。"""


def current_user(request: Request):
    u = user_for_token(request.cookies.get("sid"), "session")
    if u:
        return u
    # sid 失效但 rid 有效：静默续签，实现「不必每次登录」
    u = user_for_token(request.cookies.get("rid"), "remember")
    if u:
        request.state.new_sid = issue_token(u["id"], "session", SESSION_DAYS)
    return u


def require_user(request: Request):
    u = current_user(request)
    if not u:
        raise NeedLogin()
    return u


def require_api_user(request: Request):
    u = current_user(request)
    if not u:
        raise HTTPException(status_code=401, detail="未登录")
    return u


def tctx(request: Request, user=None, **extra) -> dict:
    """所有页面模板的公共上下文。"""
    base = {
        "user": user,
        "csrf": make_csrf(request),
        "remember_days": REMEMBER_DAYS,
    }
    base.update(extra)
    return base
