from __future__ import annotations

import sqlite3
from collections.abc import Iterator

from fastapi import Depends, HTTPException, Request, status

from .config import Settings
from .crypto import Cipher
from .db import connect
from .security import hash_token
from .spaces_service import active_membership
from .utc import now_iso


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_cipher(request: Request) -> Cipher:
    return request.app.state.cipher


class RequestConnection(sqlite3.Connection):
    """Recheck the exact session and membership after acquiring the writer lock.

    Requests may wait for an AI provider or another writer after authorization.
    A revoked request must not recreate data, even after a rapid rejoin.
    """

    request: Request

    def _guard(self, sql):
        if self.in_transaction or not hasattr(self, "request"):
            return False
        user = getattr(self.request.state, "authorized", None)
        verb = sql.lstrip().split(None, 1)[0].upper()
        if verb == "BEGIN" and sql.strip().upper() == "BEGIN":
            return False  # explicit read-only snapshots (export and preview)
        if not user or verb not in {"BEGIN", "INSERT", "REPLACE", "DELETE", "UPDATE"}:
            return False
        cursor = super().execute("BEGIN IMMEDIATE")
        active = (
            super()
            .execute(
                """SELECT 1 FROM sessions t JOIN users u ON u.id=t.user_id
            WHERE u.id=? AND t.token_hash=? AND t.expires_at>? AND u.status=? AND
            (u.purge_at IS NULL OR u.purge_at>?)""",
                (user["id"], user["token_hash"], now_iso(), user["status"], now_iso()),
            )
            .fetchone()
        )
        if not active:
            self.rollback()
            raise HTTPException(401, "登录状态已变更")
        if "membership_id" in user:
            m = active_membership(self, user["space_id"], user["id"])
            if not m or m["membership_id"] != user["membership_id"] or m["role"] != user["space_role"]:
                self.rollback()
                raise HTTPException(409, "空间或成员状态已变更")
        return cursor if verb == "BEGIN" else False

    def execute(self, sql, parameters=()):
        return self._guard(sql) or super().execute(sql, parameters)

    def executemany(self, sql, parameters):
        self._guard(sql)
        return super().executemany(sql, parameters)


def get_db(request: Request) -> Iterator[sqlite3.Connection]:
    conn = connect(request.app.state.settings.db_path, factory=RequestConnection)
    conn.request = request
    try:
        yield conn
    finally:
        conn.close()


def get_ai_settings(
    settings: Settings = Depends(get_settings), db=Depends(get_db), cipher=Depends(get_cipher)
):
    row = db.execute("SELECT value FROM meta WHERE key='ai_config'").fetchone()
    if not row:
        return settings
    config = cipher.decrypt_json(row["value"])
    return settings.with_changes(**config)


def _session_account(request: Request) -> dict | None:
    settings: Settings = request.app.state.settings
    token = request.cookies.get(settings.cookie_name)
    if not token:
        return None
    conn = connect(settings.db_path)
    try:
        row = conn.execute(
            """
            SELECT s.token_hash, s.expires_at, u.id, u.username, u.display_name,
                   u.is_admin, u.created_at, u.status, u.purge_at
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
        return dict(row)
    finally:
        conn.close()


def get_restricted_account(request: Request) -> dict:
    """The account behind the session. This never implies a space role."""
    user = _session_account(request)
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="请先登录")
    if user["purge_at"] and user["purge_at"] <= now_iso():
        raise HTTPException(401, "注销期限已过")
    request.state.authorized = user
    return user


def get_current_account(request: Request) -> dict:
    user = get_restricted_account(request)
    if user["status"] != "active":
        raise HTTPException(403, "账号正在注销，仅允许导出或撤销注销")
    return user


def get_current_user(request: Request) -> dict:
    """Resolve the account *and* its active membership in the URL's space.

    The space is always taken from the routed path; no client header, stale
    session field or object ID is trusted as authorisation.
    """
    user = get_current_account(request)
    raw_space_id = request.path_params.get("space_id")
    conn = connect(request.app.state.settings.db_path)
    try:
        if raw_space_id is not None:
            try:
                space_id = int(raw_space_id)
            except (TypeError, ValueError):
                raise HTTPException(status_code=404, detail="空间不存在")
            membership = active_membership(conn, space_id, int(user["id"]))
        else:
            # Deprecated unscoped routes remain for older clients. They are
            # only safe when the account has exactly one active space.
            rows = conn.execute(
                """
                SELECT space_id FROM space_memberships
                WHERE user_id = ? AND left_at IS NULL AND space_id IN (SELECT id FROM spaces WHERE status='active') ORDER BY space_id
                """,
                (user["id"],),
            ).fetchall()
            if len(rows) > 1:
                raise HTTPException(
                    status_code=409,
                    detail="你已加入多个空间，请使用带空间编号的页面或接口",
                )
            if not rows:
                raise HTTPException(status_code=404, detail="你还没有加入任何空间")
            space_id = int(rows[0]["space_id"])
            membership = active_membership(conn, space_id, int(user["id"]))
    finally:
        conn.close()
    if membership is None:
        raise HTTPException(status_code=404, detail="空间不存在或你已不是成员")
    user = dict(user)
    user.update(
        space_id=space_id,
        space_role=membership["role"],
        membership_id=membership["membership_id"],
        joined_at=membership["joined_at"],
    )
    request.state.authorized = user
    return user


def require_admin(user: dict = Depends(get_current_account)) -> dict:
    if not user["is_admin"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="需要站点管理员权限")
    return user


def require_space_owner(user: dict = Depends(get_current_user)) -> dict:
    if user.get("space_role") != "owner":
        raise HTTPException(status_code=403, detail="需要空间所有者权限")
    return user


def space_members(db: sqlite3.Connection, space_id: int) -> list[sqlite3.Row]:
    return list(
        db.execute(
            """
            SELECT u.id, m.space_id, u.username, u.display_name, u.created_at,
                   m.role, m.joined_at, m.id AS membership_id,
                   CASE WHEN m.role = 'owner' THEN 1 ELSE 0 END AS is_space_owner
            FROM space_memberships m JOIN users u ON u.id = m.user_id
            WHERE m.space_id = ? AND m.left_at IS NULL
            ORDER BY CASE m.role WHEN 'owner' THEN 0 ELSE 1 END, u.id
            """,
            (space_id,),
        ).fetchall()
    )


def partner_of(db: sqlite3.Connection, user: dict) -> sqlite3.Row | None:
    """Legacy helper for two-person screens. Multi-person code uses members_of."""
    return db.execute(
        """
        SELECT u.id, u.display_name, m.role, m.joined_at
        FROM space_memberships m JOIN users u ON u.id = m.user_id
        WHERE m.space_id = ? AND m.left_at IS NULL AND m.user_id != ?
        ORDER BY u.id LIMIT 1
        """,
        (user["space_id"], user["id"]),
    ).fetchone()
