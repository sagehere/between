from __future__ import annotations

import sqlite3
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from ..deps import (
    get_cipher,
    get_current_account,
    get_current_user,
    get_db,
    require_space_owner,
)
from ..crypto import Cipher
from .. import lifecycle, cleanup
from . import journal
from .privacy import lock, verify
from ..spaces_service import (
    MAX_CAPACITY,
    MIN_CAPACITY,
    active_membership,
    create_invitation,
    find_invitation,
    invitation_payload,
    list_spaces,
    member_count,
    redeem_invitation,
    space_payload,
)
from ..push_service import enqueue_event
from ..utc import now_iso

router = APIRouter(prefix="/api/spaces", tags=["spaces"])
invitation_router = APIRouter(prefix="/api/invitations", tags=["invitations"])


class ResetBody(BaseModel):
    categories: set[Literal["diary", "guides", "moments", "lesson", "topic"]] = Field(min_length=1)


@router.post("/{space_id}/reset")
def reset_space(body: ResetBody, user=Depends(require_space_owner), db=Depends(get_db), cipher=Depends(get_cipher)):
    sid = user["space_id"]
    with db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM spaces WHERE id=? AND owner_id=?", (sid, user["id"])).fetchone():
            raise HTTPException(403, "仅现任所有者可重置空间")
        if "diary" in body.categories:
            db.execute("DELETE FROM shared_snapshots WHERE space_id=?", (sid,))
            db.execute("DELETE FROM inbox WHERE space_id=? AND resource_type='record'", (sid,))
            db.execute("""UPDATE notification_outbox SET status='cancelled', title_enc='', last_error='分享已撤回'
                          WHERE space_id=? AND resource_type='record' AND status IN ('pending','sending')""", (sid,))
            journal.collect_photos(db, user, cipher, all_users=True)
        if "guides" in body.categories:
            db.execute("UPDATE play_guides SET shared_at=NULL WHERE space_id=? AND shared_at IS NOT NULL", (sid,))
        if "moments" in body.categories:
            for row in db.execute("SELECT id,data FROM moments WHERE space_id=?", (sid,)).fetchall():
                data = cipher.decrypt_json(row["data"])
                if data["scope"] == "space":
                    data.update(scope="private", viewers=[], editors=[])
                    db.execute("UPDATE moments SET data=?, revision=revision+1 WHERE id=?",
                               (cipher.encrypt_json(data), row["id"]))
        for kind in body.categories & {"lesson", "topic"}:
            db.execute("DELETE FROM space_notes WHERE space_id=? AND kind=?", (sid, kind))
    return {"ok": True}


class SpaceCreate(BaseModel):
    name: str
    max_members: int = 2


class SpaceUpdate(BaseModel):
    name: str | None = None
    max_members: int | None = None


class InvitationCreate(BaseModel):
    max_uses: int = 1
    expires_hours: int | None = 72


class TransferBody(BaseModel):
    user_id: int


class DeleteBody(BaseModel):
    confirm_name: str
    password: str


class LeaveBody(BaseModel):
    mode: Literal["save","hold","erase"]="save"
    password: str=""


def _clean_name(value: str) -> str:
    name = (value or "").strip()
    if not name or len(name) > 40:
        raise HTTPException(status_code=422, detail="空间名称需为 1–40 个字符")
    return name


def _validate_capacity(value: int) -> int:
    if not (MIN_CAPACITY <= value <= MAX_CAPACITY):
        raise HTTPException(
            status_code=422,
            detail=f"空间人数上限需在 {MIN_CAPACITY}–{MAX_CAPACITY} 之间",
        )
    return value


def _invitation_view(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "space_id": row["space_id"],
        "created_at": row["created_at"],
        "expires_at": row["expires_at"],
        "max_uses": row["max_uses"],
        "used_count": row["used_count"],
        "revoked_at": row["revoked_at"],
        "active": not row["revoked_at"]
        and (row["expires_at"] is None or row["expires_at"] > now_iso())
        and row["used_count"] < row["max_uses"],
    }


@router.get("")
def list_my_spaces(
    account: dict = Depends(get_current_account),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    return {"items": list_spaces(db, account["id"])}


@router.post("")
def create_space(
    body: SpaceCreate,
    account: dict = Depends(get_current_account),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    name = _clean_name(body.name)
    capacity = _validate_capacity(body.max_members)
    ts = now_iso()
    db.execute("BEGIN IMMEDIATE")
    try:
        cur = db.execute(
            "INSERT INTO spaces(name, owner_id, max_members, created_at, updated_at) VALUES (?,?,?,?,?)",
            (name, account["id"], capacity, ts, ts),
        )
        space_id = int(cur.lastrowid)
        db.execute(
            "INSERT INTO space_memberships(space_id, user_id, role, joined_at) VALUES (?,?,?,?)",
            (space_id, account["id"], "owner", ts),
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {"space": space_payload(db, space_id, account["id"])}


@router.get("/{space_id}")
def get_space(
    user: dict = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    return {"space": space_payload(db, int(user["space_id"]), int(user["id"]))}


@router.patch("/{space_id}")
def update_space(
    body: SpaceUpdate,
    user: dict = Depends(require_space_owner),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    space_id = int(user["space_id"])
    db.execute("BEGIN IMMEDIATE")
    row = db.execute("SELECT * FROM spaces WHERE id = ?", (space_id,)).fetchone()
    name = _clean_name(body.name) if body.name is not None else row["name"]
    capacity = row["max_members"]
    if body.max_members is not None:
        capacity = _validate_capacity(body.max_members)
    count = member_count(db, space_id)
    if capacity < count:
        raise HTTPException(
            status_code=409,
            detail=f"人数上限不能低于现有成员数（{count} 人）；请先处理成员关系",
        )
    db.execute(
        "UPDATE spaces SET name = ?, max_members = ?, updated_at = ? WHERE id = ?",
        (name, capacity, now_iso(), space_id),
    )
    db.commit()
    return {"space": space_payload(db, space_id, int(user["id"]))}


@router.delete("/{space_id}")
def delete_space(
    body: DeleteBody,
    request: Request,
    user: dict = Depends(require_space_owner),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    space_id = int(user["space_id"])
    verify(db, request, user, body.password)
    lock(db, user)
    row = db.execute(
        "SELECT name FROM spaces WHERE id=? AND owner_id=? AND status='active'", (space_id, user["id"])
    ).fetchone()
    if not row:
        raise HTTPException(409, "空间状态已变更")
    if (body.confirm_name or "").strip() != row["name"]:
        raise HTTPException(status_code=409, detail="请输入完整空间名称以确认解散")
    due = lifecycle.freeze(db, space_id)
    db.commit()
    return {"ok": True, "purge_at": due}


@router.get("/{space_id}/invitations")
def list_invitations(
    user: dict = Depends(require_space_owner),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    rows = db.execute(
        "SELECT * FROM space_invitations WHERE space_id = ? ORDER BY id DESC",
        (user["space_id"],),
    ).fetchall()
    return {"items": [_invitation_view(row) for row in rows]}


@router.post("/{space_id}/invitations")
def create_space_invitation(
    body: InvitationCreate,
    user: dict = Depends(require_space_owner),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    if not (1 <= body.max_uses <= 100):
        raise HTTPException(status_code=422, detail="邀请可用次数需在 1–100 之间")
    if body.expires_hours is not None and not (1 <= body.expires_hours <= 720):
        raise HTTPException(status_code=422, detail="邀请有效期需在 1–720 小时之间")
    if member_count(db, int(user["space_id"])) >= db.execute(
        "SELECT max_members FROM spaces WHERE id = ?", (user["space_id"],)
    ).fetchone()["max_members"]:
        raise HTTPException(status_code=409, detail="空间人数已满，请先提高人数上限")
    row, token = create_invitation(
        db,
        int(user["space_id"]),
        int(user["id"]),
        max_uses=body.max_uses,
        expires_hours=body.expires_hours,
    )
    db.commit()
    return {"invitation": _invitation_view(row), "token": token, "join_path": f"/join/{token}"}


@router.delete("/{space_id}/invitations/{invitation_id}")
def revoke_invitation(
    invitation_id: int,
    user: dict = Depends(require_space_owner),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    row = db.execute(
        "SELECT * FROM space_invitations WHERE id = ? AND space_id = ?",
        (invitation_id, user["space_id"]),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="邀请不存在")
    db.execute(
        "UPDATE space_invitations SET revoked_at = COALESCE(revoked_at, ?) WHERE id = ?",
        (now_iso(), invitation_id),
    )
    db.commit()
    return {"ok": True}


@router.delete("/{space_id}/members/{member_id}")
def remove_member(
    member_id: int,
    user: dict = Depends(require_space_owner),
    db: sqlite3.Connection = Depends(get_db),
    cipher: Cipher = Depends(get_cipher),
) -> dict:
    space_id = int(user["space_id"])
    target = active_membership(db, space_id, member_id)
    if target is None:
        raise HTTPException(status_code=404, detail="成员不存在")
    if target["role"] == "owner":
        raise HTTPException(status_code=409, detail="不能移除空间所有者；请先转移所有权")
    db.execute("BEGIN IMMEDIATE")
    try:
        current = active_membership(db, space_id, user["id"])
        m = db.execute(
            "SELECT * FROM space_memberships WHERE id=? AND left_at IS NULL", (target["membership_id"],)
        ).fetchone()
        if not current or current["role"] != "owner" or not m or m["role"] == "owner":
            raise HTTPException(409, "成员状态已变更")
        lifecycle.depart(db, cipher, m, user["id"], "hold")
        enqueue_event(
            db,
            cipher,
            space_id=space_id,
            event_type="member_left",
            category="membership",
            actor_id=int(user["id"]),
            resource_type="settings",
            dedupe_key=f"member_left:{member_id}:{now_iso()}",
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {"ok": True}


@router.post("/{space_id}/leave")
def leave_space(
    request: Request,
    body: LeaveBody = LeaveBody(),
    user: dict = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
    cipher: Cipher = Depends(get_cipher),
) -> dict:
    space_id = int(user["space_id"])
    if user.get("space_role") == "owner":
        raise HTTPException(status_code=409, detail="所有者需先转移所有权或解散空间")
    if body.mode == "erase":
        verify(db, request, user, body.password)
    lock(db, user)
    try:
        m = db.execute(
            "SELECT * FROM space_memberships WHERE id=? AND left_at IS NULL AND role!='owner'",
            (user["membership_id"],),
        ).fetchone()
        if not m:
            raise HTTPException(409, "成员关系已变更")
        lifecycle.depart(db, cipher, m, user["id"], body.mode)
        if body.mode == "erase":
            cleanup.receipt(db, "erase", m["id"], m["joined_at"])
        enqueue_event(
            db,
            cipher,
            space_id=space_id,
            event_type="member_left",
            category="membership",
            actor_id=int(user["id"]),
            resource_type="settings",
            dedupe_key=f"member_left:{user['membership_id']}:{now_iso()}",
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {"ok": True}


@router.post("/{space_id}/transfer")
def transfer_ownership(
    body: TransferBody,
    user: dict = Depends(require_space_owner),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    space_id = int(user["space_id"])
    target = active_membership(db, space_id, body.user_id)
    if target is None:
        raise HTTPException(status_code=404, detail="目标成员不存在")
    if body.user_id == user["id"]:
        return {"ok": True, "space": space_payload(db, space_id, int(user["id"]))}
    ts = now_iso()
    db.execute("BEGIN IMMEDIATE")
    try:
        owner = active_membership(db, space_id, user["id"])
        if not owner or owner["role"] != "owner" or not active_membership(db, space_id, body.user_id):
            raise HTTPException(409, "成员关系已变更")
        db.execute(
            "UPDATE spaces SET owner_id = ?, updated_at = ? WHERE id = ?", (body.user_id, ts, space_id)
        )
        db.execute(
            "UPDATE space_memberships SET role = 'member' WHERE space_id = ? AND user_id = ? AND left_at IS NULL",
            (space_id, user["id"]),
        )
        db.execute(
            "UPDATE space_memberships SET role = 'owner' WHERE space_id = ? AND user_id = ? AND left_at IS NULL",
            (space_id, body.user_id),
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {"ok": True, "space": space_payload(db, space_id, int(user["id"]))}


@invitation_router.get("/{token}")
def invitation_info(
    token: str,
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    row = find_invitation(db, token)
    if row is None:
        raise HTTPException(status_code=404, detail="邀请不存在")
    return {"invitation": invitation_payload(db, row)}


@invitation_router.post("/{token}/accept")
def accept_invitation(
    token: str,
    account: dict = Depends(get_current_account),
    db: sqlite3.Connection = Depends(get_db),
    cipher: Cipher = Depends(get_cipher),
) -> dict:
    db.execute("BEGIN IMMEDIATE")
    try:
        space_id, newly = redeem_invitation(db, token, int(account["id"]))
        if newly:
            enqueue_event(
                db, cipher, space_id=space_id, event_type="member_joined",
                category="membership", actor_id=int(account["id"]), resource_type="settings",
                dedupe_key=f"member_joined:{account['id']}:{space_id}:{now_iso()}",
            )
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {"space": space_payload(db, space_id, int(account["id"]))}
