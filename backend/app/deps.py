from __future__ import annotations

import sqlite3
from typing import Iterator

from fastapi import Depends, HTTPException, Request, status

from .config import Settings
from .crypto import Cipher
from .db import connect
from .security import hash_token
from .utc import now_iso


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_cipher(request: Request) -> Cipher:
    return request.app.state.cipher


def get_db(request: Request) -> Iterator[sqlite3.Connection]:
    conn = connect(request.app.state.settings.db_path)
    try:
        yield conn
    finally:
        conn.close()


def _session_user(request: Request) -> sqlite3.Row | None:
    settings: Settings = request.app.state.settings
    token = request.cookies.get(settings.cookie_name)
    if not token:
        return None
    conn = connect(settings.db_path)
    try:
        row = conn.execute(
            """
            SELECT s.token_hash, s.expires_at, u.id, u.space_id, u.username, u.display_name,
                   u.is_admin, u.created_at
            FROM sessions s JOIN users u ON u.id = s.user_id
            WHERE s.token_hash = ?
            """,
            (hash_token(token),),
        ).fetchone()
        if row is None:
            return None
        if row["expires_at"] <= now_iso():
            conn.execute("DELETE FROM sessions WHERE token_hash = ?", (row["token_hash"],))
            conn.commit()
            return None
        return row
    finally:
        conn.close()


def get_current_user(request: Request) -> sqlite3.Row:
    user = _session_user(request)
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="请先登录")
    return user


def require_admin(user: sqlite3.Row = Depends(get_current_user)) -> sqlite3.Row:
    if not user["is_admin"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="需要管理员权限")
    return user


def space_members(db: sqlite3.Connection, space_id: int) -> list[sqlite3.Row]:
    return list(
        db.execute(
            "SELECT id, space_id, username, display_name, is_admin, created_at "
            "FROM users WHERE space_id = ? ORDER BY id",
            (space_id,),
        ).fetchall()
    )


def partner_of(db: sqlite3.Connection, user: sqlite3.Row) -> sqlite3.Row | None:
    row = db.execute(
        "SELECT id, space_id, username, display_name, is_admin, created_at "
        "FROM users WHERE space_id = ? AND id != ? ORDER BY id LIMIT 1",
        (user["space_id"], user["id"]),
    ).fetchone()
    return row
