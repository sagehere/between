from __future__ import annotations

import hmac
import re
import sqlite3
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel

from ..config import Settings
from ..deps import get_restricted_account, get_current_account, get_db, get_settings
from ..security import (
    DUMMY_PASSWORD_HASH,
    clear_attempts,
    hash_password,
    hash_token,
    is_locked,
    new_session_token,
    record_failure,
    session_expiry,
    validate_password,
    verify_password,
)
from ..spaces_service import (
    active_membership,
    create_invitation,
    find_invitation,
    list_spaces,
    member_count,
    redeem_invitation,
    space_payload,
)
from ..utc import now_iso

router = APIRouter(prefix="/api/auth", tags=["auth"])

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


def public_user(row: sqlite3.Row | dict) -> dict:
    return {
        "id": row["id"],
        "username": row["username"],
        "display_name": row["display_name"],
        "is_admin": bool(row["is_admin"]),
        "created_at": row["created_at"],
    }


def _set_session(
    response: Response, db: sqlite3.Connection, settings: Settings, user_id: int
) -> None:
    token = new_session_token()
    db.execute(
        "INSERT INTO sessions(token_hash, user_id, expires_at, created_at) VALUES (?,?,?,?)",
        (hash_token(token), user_id, session_expiry(settings.session_days), now_iso()),
    )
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


def _session_response(
    db: sqlite3.Connection, user_id: int, user: sqlite3.Row | dict, **extra: Any
) -> dict:
    data = {"user": public_user(user), "spaces": list_spaces(db, user_id)}
    data.update(extra)
    return data


@router.get("/status")
def setup_status(
    db: sqlite3.Connection = Depends(get_db), settings: Settings = Depends(get_settings)
) -> dict:
    user_count = db.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"]
    space = db.execute("SELECT id, max_members FROM spaces WHERE status='active' ORDER BY id LIMIT 1").fetchone()
    member_count = 0
    if space is not None:
        member_count = db.execute(
            "SELECT COUNT(*) AS n FROM space_memberships WHERE space_id = ? AND left_at IS NULL",
            (space["id"],),
        ).fetchone()["n"]
    return {
        "initialized": user_count > 0,
        "requires_setup_token": not user_count and bool(settings.setup_token or settings.cookie_secure),
        # Deprecated single-space hints kept for older pages.
        "space_full": bool(space is not None and member_count >= space["max_members"]),
        "member_count": member_count,
    }


@router.post("/setup")
def setup(
    body: SetupBody,
    request: Request,
    response: Response,
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    settings: Settings = request.app.state.settings
    db.execute("BEGIN IMMEDIATE")
    existing = db.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"]
    if existing > 0:
        raise HTTPException(status_code=409, detail="网站已完成初始化，请直接登录或使用邀请码加入")
    if settings.cookie_secure and len(settings.setup_token) < 32:
        raise HTTPException(status_code=503, detail="请先在服务器配置至少 32 位随机初始化口令 APP_SETUP_TOKEN")
    if settings.setup_token and not hmac.compare_digest(
        body.setup_token.encode(), settings.setup_token.encode()
    ):
        raise HTTPException(status_code=403, detail="初始化口令不正确")
    username = _clean_username(body.username)
    display_name = _clean_display_name(body.display_name)
    _password_or_422(body.password)
    space_name = (body.space_name or "我们的小空间").strip()[:40] or "我们的小空间"
    ts = now_iso()
    try:
        cur = db.execute(
            "INSERT INTO users(username, display_name, password_hash, is_admin, created_at) VALUES (?,?,?,1,?)",
            (username, display_name, hash_password(body.password), ts),
        )
        user_id = int(cur.lastrowid)
        cur = db.execute(
            "INSERT INTO spaces(name, owner_id, max_members, created_at, updated_at) VALUES (?,?,2,?,?)",
            (space_name, user_id, ts, ts),
        )
        space_id = int(cur.lastrowid)
        db.execute(
            "INSERT INTO space_memberships(space_id, user_id, role, joined_at) VALUES (?,?,?,?)",
            (space_id, user_id, "owner", ts),
        )
        _, invite_token = create_invitation(
            db, space_id, user_id, max_uses=1, expires_hours=72
        )
    except sqlite3.IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="该用户名已被使用")
    db.commit()
    _set_session(response, db, settings, user_id)
    user = db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    space = space_payload(db, space_id, user_id)
    # Kept as a one-time onboarding convenience. New clients use the
    # invitation endpoint instead of reading a persistent space code.
    space["invite_code"] = invite_token
    return _session_response(db, user_id, user, space=space)


@router.post("/join")
def join(
    body: JoinBody,
    request: Request,
    response: Response,
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    """Create an account from an invitation, for people not yet registered."""
    settings: Settings = request.app.state.settings
    token = (body.invite_code or "").strip()
    username = _clean_username(body.username)
    display_name = _clean_display_name(body.display_name)
    _password_or_422(body.password)
    db.execute("BEGIN IMMEDIATE")
    try:
        if find_invitation(db, token) is None:
            raise HTTPException(status_code=400, detail="邀请码不正确")
        cur = db.execute(
            "INSERT INTO users(username, display_name, password_hash, is_admin, created_at) VALUES (?,?,?,0,?)",
            (username, display_name, hash_password(body.password), now_iso()),
        )
        user_id = int(cur.lastrowid)
        space_id, _ = redeem_invitation(db, token, user_id)
        from ..push_service import enqueue_event
        enqueue_event(db, request.app.state.cipher, space_id=space_id, event_type="member_joined",
                      category="membership", actor_id=user_id, resource_type="settings",
                      dedupe_key=f"member_joined:{user_id}:{space_id}")
        db.commit()
    except sqlite3.IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="该用户名已被使用")
    except Exception:
        db.rollback()
        raise
    _set_session(response, db, settings, user_id)
    user = db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return _session_response(db, user_id, user, space=space_payload(db, space_id, user_id))


@router.post("/login")
def login(
    body: LoginBody,
    request: Request,
    response: Response,
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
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
        raise HTTPException(status_code=401, detail="用户名或密码不正确")
    if row["purge_at"] and row["purge_at"] <= now_iso():
        raise HTTPException(403, "注销期限已过")
    clear_attempts(db, key)
    db.execute("BEGIN IMMEDIATE")
    row = db.execute(
        "SELECT * FROM users WHERE id=? AND password_hash=?", (row["id"], password_hash)
    ).fetchone()
    if not row:
        raise HTTPException(401, "账号状态已变更")
    _set_session(response, db, settings, row["id"])
    if row["status"] != "active":
        return {"user": dict(public_user(row), purge_at=row["purge_at"], is_admin=False), "spaces": []}
    spaces = list_spaces(db, row["id"])
    return _session_response(
        db, row["id"], row, space=spaces[0] if spaces else None
    )


@router.post("/logout")
def logout(
    request: Request,
    response: Response,
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    settings: Settings = request.app.state.settings
    token = request.cookies.get(settings.cookie_name)
    if token:
        db.execute("DELETE FROM sessions WHERE token_hash = ?", (hash_token(token),))
        db.commit()
    response.delete_cookie(settings.cookie_name, path="/")
    return {"ok": True}


@router.get("/me")
def me(
    user: dict = Depends(get_restricted_account),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    if user["status"] != "active":
        return {"user":dict(public_user(user), purge_at=user["purge_at"], is_admin=False),"spaces":[]}
    spaces = list_spaces(db, user["id"])
    return {"user": public_user(user), "spaces": spaces, "space": spaces[0] if spaces else None}


@router.post("/invite/rotate")
def rotate_invite_compat(
    account: dict = Depends(get_current_account),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    """Deprecated unscoped helper kept for the old single-space page."""
    rows = db.execute(
        "SELECT space_id FROM space_memberships WHERE user_id = ? AND left_at IS NULL AND space_id IN (SELECT id FROM spaces WHERE status='active')",
        (account["id"],),
    ).fetchall()
    if len(rows) != 1:
        raise HTTPException(status_code=409, detail="请使用空间管理页创建邀请")
    space_id = int(rows[0]["space_id"])
    membership = active_membership(db, space_id, int(account["id"]))
    if membership is None or membership["role"] != "owner":
        raise HTTPException(status_code=403, detail="需要空间所有者权限")
    space = db.execute("SELECT max_members FROM spaces WHERE id = ?", (space_id,)).fetchone()
    if member_count(db, space_id) >= space["max_members"]:
        raise HTTPException(status_code=409, detail="空间人数已满，不再需要邀请")
    db.execute(
        "UPDATE space_invitations SET revoked_at = COALESCE(revoked_at, ?) "
        "WHERE space_id = ? AND revoked_at IS NULL",
        (now_iso(), space_id),
    )
    row, token = create_invitation(db, space_id, int(account["id"]), max_uses=1, expires_hours=72)
    db.commit()
    return {"invite_code": token, "invitation": {"id": row["id"], "expires_at": row["expires_at"]}}
