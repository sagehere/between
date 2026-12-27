from __future__ import annotations

import hashlib
import secrets
import sqlite3
from datetime import timedelta

from fastapi import HTTPException

from .utc import now_iso, now_utc, to_iso

MIN_CAPACITY = 2
MAX_CAPACITY = 50


def invite_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_invite_token() -> str:
    # Case-normalised so manually typed legacy invites remain forgiving.
    return secrets.token_urlsafe(32).upper()


def active_membership(
    db: sqlite3.Connection, space_id: int, user_id: int
) -> sqlite3.Row | None:
    return db.execute(
        """
        SELECT m.id AS membership_id, m.space_id, m.user_id, m.role, m.joined_at,
               s.name AS space_name, s.owner_id, s.max_members
        FROM space_memberships m JOIN spaces s ON s.id = m.space_id
        WHERE m.space_id = ? AND m.user_id = ? AND m.left_at IS NULL
          AND s.status='active' AND EXISTS(SELECT 1 FROM users WHERE id=m.user_id AND status='active')
        """,
        (space_id, user_id),
    ).fetchone()


def member_count(db: sqlite3.Connection, space_id: int) -> int:
    return int(
        db.execute(
            "SELECT COUNT(*) AS n FROM space_memberships WHERE space_id = ? AND left_at IS NULL",
            (space_id,),
        ).fetchone()["n"]
    )


def space_payload(
    db: sqlite3.Connection, space_id: int, viewer_id: int
) -> dict:
    space = db.execute("SELECT * FROM spaces WHERE id = ?", (space_id,)).fetchone()
    if space is None:
        raise HTTPException(status_code=404, detail="空间不存在")
    mine = active_membership(db, space_id, viewer_id)
    if mine is None:
        raise HTTPException(status_code=404, detail="空间不存在")
    members = list(
        db.execute(
            """
            SELECT u.id, u.display_name, m.role, m.joined_at, m.id AS membership_id
            FROM space_memberships m JOIN users u ON u.id = m.user_id
            WHERE m.space_id = ? AND m.left_at IS NULL
            ORDER BY CASE m.role WHEN 'owner' THEN 0 ELSE 1 END, u.id
            """,
            (space_id,),
        ).fetchall()
    )
    return {
        "id": space["id"],
        "name": space["name"],
        "owner_id": space["owner_id"],
        "max_members": space["max_members"],
        "member_count": len(members),
        "is_owner": mine["role"] == "owner",
        "my_role": mine["role"],
        "joined_at": mine["joined_at"],
        "full": len(members) >= space["max_members"],
        "members": [
            {
                "id": m["id"],
                "display_name": m["display_name"],
                "role": m["role"],
                "is_owner": m["role"] == "owner",
                "joined_at": m["joined_at"],
            }
            for m in members
        ],
    }


def list_spaces(db: sqlite3.Connection, user_id: int) -> list[dict]:
    rows = db.execute(
        """
        SELECT s.id FROM spaces s JOIN space_memberships m ON m.space_id = s.id
        WHERE m.user_id = ? AND m.left_at IS NULL AND s.status='active' ORDER BY s.id
        """,
        (user_id,),
    ).fetchall()
    return [space_payload(db, row["id"], user_id) for row in rows]


def create_invitation(
    db: sqlite3.Connection,
    space_id: int,
    created_by: int,
    *,
    max_uses: int = 1,
    expires_hours: int | None = 72,
) -> tuple[sqlite3.Row, str]:
    token = new_invite_token()
    ts = now_iso()
    expires_at = (
        to_iso(now_utc() + timedelta(hours=expires_hours))
        if expires_hours is not None
        else None
    )
    cur = db.execute(
        """
        INSERT INTO space_invitations
            (space_id, token_hash, created_by, created_at, expires_at, max_uses)
        VALUES (?,?,?,?,?,?)
        """,
        (space_id, invite_hash(token), created_by, ts, expires_at, max_uses),
    )
    row = db.execute(
        "SELECT * FROM space_invitations WHERE id = ?", (cur.lastrowid,)
    ).fetchone()
    return row, token


def find_invitation(db: sqlite3.Connection, token: str) -> sqlite3.Row | None:
    if not token or len(token) > 128:
        return None
    row = db.execute(
        "SELECT * FROM space_invitations WHERE token_hash = ?", (invite_hash(token),)
    ).fetchone()
    if row is None:
        row = db.execute(
            "SELECT * FROM space_invitations WHERE token_hash = ?",
            (invite_hash(token.strip().upper()),),
        ).fetchone()
    return row


def invitation_payload(db: sqlite3.Connection, row: sqlite3.Row) -> dict:
    space = db.execute("SELECT id, name, max_members FROM spaces WHERE id = ? AND status='active'", (row["space_id"],)).fetchone()
    if space is None:
        raise HTTPException(status_code=404, detail="邀请不存在")
    count = member_count(db, row["space_id"])
    ts = now_iso()
    reason = None
    if row["revoked_at"]:
        reason = "邀请已被撤销"
    elif row["expires_at"] and row["expires_at"] <= ts:
        reason = "邀请已过期"
    elif row["used_count"] >= row["max_uses"]:
        reason = "邀请已用完"
    elif count >= space["max_members"]:
        reason = "空间人数已满"
    return {
        "space_id": space["id"],
        "space_name": space["name"],
        "member_count": count,
        "max_members": space["max_members"],
        "available": reason is None,
        "reason": reason,
    }


def redeem_invitation(
    db: sqlite3.Connection, token: str, user_id: int
) -> tuple[int, bool]:
    """Join inside the caller's BEGIN IMMEDIATE transaction.

    Returns (space_id, newly_joined). Caller commits.
    """
    row = find_invitation(db, token)
    if row is None:
        raise HTTPException(status_code=404, detail="邀请不存在")
    if active_membership(db, row["space_id"], user_id) is not None:
        return int(row["space_id"]), False
    info = invitation_payload(db, row)
    if not info["available"]:
        raise HTTPException(status_code=409, detail=info["reason"] or "邀请不可用")
    count = member_count(db, row["space_id"])
    space = db.execute("SELECT max_members FROM spaces WHERE id = ?", (row["space_id"],)).fetchone()
    if count >= space["max_members"]:
        raise HTTPException(status_code=409, detail="空间人数已满")
    now = now_iso()
    try:
        db.execute(
            "INSERT INTO space_memberships(space_id, user_id, role, joined_at) VALUES (?,?,?,?)",
            (row["space_id"], user_id, "member", now),
        )
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail="加入请求发生冲突，请重试")
    db.execute(
        "UPDATE space_invitations SET used_count = used_count + 1 WHERE id = ?",
        (row["id"],),
    )
    return int(row["space_id"]), True


def end_membership(
    db: sqlite3.Connection, space_id: int, user_id: int, actor_id: int | None, cipher
) -> None:
    """Revoke a membership and stop plans that depended on this participant.

    The caller owns the transaction and handles content and vault retention.
    """
    ts = now_iso()
    db.execute(
        "UPDATE space_memberships SET left_at = ? WHERE space_id = ? AND user_id = ? AND left_at IS NULL",
        (ts, space_id, user_id),
    )
    affected = db.execute(
        """
        SELECT p.* FROM plans p JOIN plan_participants pp ON pp.plan_id = p.id
        WHERE p.space_id = ? AND pp.user_id = ? AND pp.left_at IS NULL
          AND p.lifecycle IN ('active', 'paused')
        """,
        (space_id, user_id),
    ).fetchall()
    for plan in affected:
        version = int(plan["version"]) + 1
        lifecycle = "paused" if plan["lifecycle"] == "active" else plan["lifecycle"]
        db.execute(
            """
            UPDATE plans SET lifecycle = ?, paused_at = COALESCE(paused_at, ?), version = ?,
                started_at = NULL, updated_at = ? WHERE id = ?
            """,
            (lifecycle, ts, version, ts, plan["id"]),
        )
        db.execute(
            """
            INSERT INTO plan_events(plan_id, space_id, actor_id, type, version, created_at, meta)
            VALUES (?,?,?,?,?,?,?)
            """,
            (plan["id"], space_id, actor_id, "membership_changed", version, ts, "{}"),
        )
        db.execute(
            "UPDATE plan_participants SET left_at = ? WHERE plan_id = ? AND user_id = ?",
            (ts, plan["id"], user_id),
        )
        db.execute(
            "DELETE FROM plan_roles WHERE plan_id = ? AND user_id = ?",
            (plan["id"], user_id),
        )
        from .push_service import notify_plan
        updated = db.execute("SELECT * FROM plans WHERE id=?", (plan["id"],)).fetchone()
        notify_plan(db, cipher, updated, "membership_changed", "plan_action", actor_id)
    # Closed plans keep their history, but the member is no longer an active
    # participant in any future interaction.
    db.execute(
        """
        UPDATE plan_participants SET left_at = ?
        WHERE user_id = ? AND plan_id IN (SELECT id FROM plans WHERE space_id = ?)
          AND left_at IS NULL
        """,
        (ts, user_id, space_id),
    )
    # Revocations must not be re-enabled automatically after rejoining.
    db.execute(
        "DELETE FROM user_push_preferences WHERE space_id = ? AND user_id = ?",
        (space_id, user_id),
    )
    db.execute(
        "DELETE FROM ai_consents WHERE space_id = ? AND user_id = ?",
        (space_id, user_id),
    )
    # A future membership is a fresh consent relationship; old private
    # selections must not silently return when the account rejoins.
    db.execute(
        "DELETE FROM preferences WHERE space_id = ? AND user_id = ?",
        (space_id, user_id),
    )
    db.execute(
        "DELETE FROM preference_history WHERE space_id = ? AND user_id = ?",
        (space_id, user_id),
    )
    db.execute(
        "DELETE FROM revisit_marks WHERE space_id = ? AND user_id = ?",
        (space_id, user_id),
    )
