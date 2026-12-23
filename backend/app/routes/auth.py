from __future__ import annotations

import hmac
import re
import sqlite3
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from ..config import Settings
from ..deps import get_current_user, get_db, get_settings, require_admin, space_members
from ..security import (
    DUMMY_PASSWORD_HASH,
    clear_attempts,
    hash_password,
    hash_token,
    is_locked,
    new_invite_code,
    new_session_token,
    record_failure,
    session_expiry,
    validate_password,
    verify_password,
)
from ..utc import now_iso, now_utc, to_iso

router = APIRouter(prefix="/api/auth", tags=["auth"])
space_router = APIRouter(prefix="/api/space", tags=["space"])

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.\-\u4e00-\u9fff]{2,32}$")


class SetupBody(BaseModel):
    setup_token: str = ""
    username: str
    password: str
    display_name: str
    space_name: str | None = None


class JoinBody(BaseModel):
    username: str
    password: str
    display_name: str
    invite_code: str


class LoginBody(BaseModel):
    username: str
    password: str


def _clean_username(username: str) -> str:
    username = (username or "").strip()
    if not USERNAME_RE.match(username):
        raise HTTPException(status_code=422, detail="用户名需为 2–32 位中文、字母、数字或 . _ -")
    return username


def _clean_display_name(display_name: str) -> str:
    name = (display_name or "").strip()
    if not name or len(name) > 24:
        raise HTTPException(status_code=422, detail="昵称需为 1–24 个字符")
    return name


def _password_or_422(password: str) -> str:
    try:
        validate_password(password)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return password


def public_user(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "username": row["username"],
        "display_name": row["display_name"],
        "is_admin": bool(row["is_admin"]),
        "space_id": row["space_id"],
        "created_at": row["created_at"],
    }


def _space_payload(db: sqlite3.Connection, space_id: int, user: sqlite3.Row) -> dict:
    space = db.execute("SELECT * FROM spaces WHERE id = ?", (space_id,)).fetchone()
    members = space_members(db, space_id)
    payload = {
        "id": space["id"],
        "name": space["name"],
        "member_count": len(members),
        "full": len(members) >= 2,
        "members": [
            {"id": m["id"], "display_name": m["display_name"], "is_admin": bool(m["is_admin"])}
            for m in members
        ],
    }
    if user["is_admin"] and len(members) < 2:
        payload["invite_code"] = space["invite_code"]
    return payload


def _set_session(
    response: Response, db: sqlite3.Connection, settings: Settings, user_id: int
) -> None:
    token = new_session_token()
    db.execute(
        "INSERT INTO sessions(token_hash, user_id, expires_at, created_at) VALUES (?,?,?,?)",
        (hash_token(token), user_id, session_expiry(settings.session_days), now_iso()),
    )
    # Housekeeping: remove expired sessions lazily.
    db.execute("DELETE FROM sessions WHERE expires_at <= ?", (now_iso(),))
    db.commit()
    response.set_cookie(
        key=settings.cookie_name,
        value=token,
        max_age=settings.session_days * 24 * 3600,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


@router.get("/status")
def setup_status(db: sqlite3.Connection = Depends(get_db), settings: Settings = Depends(get_settings)) -> dict:
    user_count = db.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"]
    space = db.execute("SELECT * FROM spaces ORDER BY id LIMIT 1").fetchone()
    member_count = 0
    if space is not None:
        member_count = db.execute("SELECT COUNT(*) AS n FROM users WHERE space_id = ?", (space["id"],)).fetchone()["n"]
    return {
        "initialized": user_count > 0,
        "requires_setup_token": not user_count and bool(settings.setup_token or settings.cookie_secure),
        "space_full": bool(space is not None and member_count >= 2),
        "member_count": member_count,
    }


@router.post("/setup")
def setup(body: SetupBody, request: Request, response: Response, db: sqlite3.Connection = Depends(get_db)) -> dict:
    settings: Settings = request.app.state.settings
    db.execute("BEGIN IMMEDIATE")
    existing = db.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"]
    if existing > 0:
        raise HTTPException(status_code=409, detail="网站已完成初始化，请直接登录或使用邀请码加入")
    if settings.cookie_secure and len(settings.setup_token) < 32:
        raise HTTPException(status_code=503, detail="请先在服务器配置至少 32 位随机初始化口令 APP_SETUP_TOKEN")
    if settings.setup_token and not hmac.compare_digest(body.setup_token.encode(), settings.setup_token.encode()):
        raise HTTPException(status_code=403, detail="初始化口令不正确")
    username = _clean_username(body.username)
    display_name = _clean_display_name(body.display_name)
    _password_or_422(body.password)
    space_name = (body.space_name or "我们的小空间").strip()[:40] or "我们的小空间"
    ts = now_iso()
    try:
        cur = db.execute(
            "INSERT INTO spaces(name, invite_code, created_at) VALUES (?,?,?)",
            (space_name, new_invite_code(), ts),
        )
        space_id = int(cur.lastrowid)
        cur = db.execute(
            "INSERT INTO users(space_id, username, display_name, password_hash, is_admin, created_at) VALUES (?,?,?,?,1,?)",
            (space_id, username, display_name, hash_password(body.password), ts),
        )
    except sqlite3.IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="该用户名已被使用")
    user_id = int(cur.lastrowid)
    _set_session(response, db, settings, user_id)
    user = db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return {"user": public_user(user), "space": _space_payload(db, space_id, user)}


@router.post("/join")
def join(body: JoinBody, request: Request, response: Response, db: sqlite3.Connection = Depends(get_db)) -> dict:
    settings: Settings = request.app.state.settings
    code = (body.invite_code or "").strip().upper()
    db.execute("BEGIN IMMEDIATE")
    space = db.execute("SELECT * FROM spaces WHERE UPPER(invite_code) = ?", (code,)).fetchone() if code else None
    if space is None:
        raise HTTPException(status_code=400, detail="邀请码不正确")
    member_count = db.execute("SELECT COUNT(*) AS n FROM users WHERE space_id = ?", (space["id"],)).fetchone()["n"]
    if member_count >= 2:
        raise HTTPException(status_code=409, detail="这个空间已经有两个成员，无法再加入")
    username = _clean_username(body.username)
    display_name = _clean_display_name(body.display_name)
    _password_or_422(body.password)
    ts = now_iso()
    try:
        cur = db.execute(
            "INSERT INTO users(space_id, username, display_name, password_hash, is_admin, created_at) VALUES (?,?,?,?,0,?)",
            (space["id"], username, display_name, hash_password(body.password), ts),
        )
        user_id = int(cur.lastrowid)
        if member_count + 1 >= 2:
            # The invite is single-use: remove it as soon as the space is full.
            db.execute("UPDATE spaces SET invite_code = NULL WHERE id = ?", (space["id"],))
        db.commit()
    except sqlite3.IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="该用户名已被使用")
    _set_session(response, db, settings, user_id)
    user = db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return {"user": public_user(user), "space": _space_payload(db, space["id"], user)}


@router.post("/login")
def login(body: LoginBody, request: Request, response: Response, db: sqlite3.Connection = Depends(get_db)) -> dict:
    settings: Settings = request.app.state.settings
    username = (body.username or "").strip()
    key = "login:" + username.lower()
    locked, retry_after = is_locked(db, key)
    if locked:
        raise HTTPException(
            status_code=429,
            detail="尝试次数过多，请稍后再试",
            headers={"Retry-After": str(retry_after)},
        )
    row = db.execute("SELECT * FROM users WHERE username = ? COLLATE NOCASE", (username,)).fetchone()
    password_hash = row["password_hash"] if row is not None else DUMMY_PASSWORD_HASH
    ok = verify_password(body.password or "", password_hash)
    if row is None or not ok:
        record_failure(db, key, settings.login_max_failures, settings.login_lock_seconds)
        remaining = settings.login_max_failures - (
            db.execute("SELECT failures FROM login_attempts WHERE key = ?", (key,)).fetchone()["failures"] or 0
        )
        raise HTTPException(status_code=401, detail="用户名或密码不正确")
    clear_attempts(db, key)
    _set_session(response, db, settings, row["id"])
    return {"user": public_user(row), "space": _space_payload(db, row["space_id"], row)}


@router.post("/logout")
def logout(request: Request, response: Response, db: sqlite3.Connection = Depends(get_db)) -> dict:
    settings: Settings = request.app.state.settings
    token = request.cookies.get(settings.cookie_name)
    if token:
        db.execute("DELETE FROM sessions WHERE token_hash = ?", (hash_token(token),))
        db.commit()
    response.delete_cookie(settings.cookie_name, path="/")
    return {"ok": True}


@router.get("/me")
def me(user: sqlite3.Row = Depends(get_current_user), db: sqlite3.Connection = Depends(get_db)) -> dict:
    return {"user": public_user(user), "space": _space_payload(db, user["space_id"], user)}


@router.post("/invite/rotate")
def rotate_invite(
    admin: sqlite3.Row = Depends(require_admin), db: sqlite3.Connection = Depends(get_db)
) -> dict:
    count = db.execute("SELECT COUNT(*) AS n FROM users WHERE space_id = ?", (admin["space_id"],)).fetchone()["n"]
    if count >= 2:
        raise HTTPException(status_code=409, detail="空间已满，不再需要邀请码")
    code = new_invite_code()
    db.execute("UPDATE spaces SET invite_code = ? WHERE id = ?", (code, admin["space_id"]))
    db.commit()
    return {"invite_code": code}
