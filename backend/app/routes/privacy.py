from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from .. import cleanup, lifecycle, vault
from ..deps import (
    get_cipher,
    get_current_account,
    get_db,
    get_restricted_account,
    require_admin,
)
from ..security import is_locked, record_failure, verify_password
from ..utc import now_iso

router = APIRouter(prefix="/api/privacy")
Account = Depends(get_current_account)
Restricted = Depends(get_restricted_account)
DB = Depends(get_db)
Key = Depends(get_cipher)
Admin = Depends(require_admin)


def verify(db, request, user, password):
    key = "verify:" + str(user["id"])
    if is_locked(db, key)[0]:
        raise HTTPException(429, "验证次数过多，请稍后重试")
    row = db.execute("SELECT password_hash FROM users WHERE id=?", (user["id"],)).fetchone()
    if not row or not verify_password(password, row[0]):
        settings = request.app.state.settings
        record_failure(db, key, settings.login_max_failures, settings.login_lock_seconds)
        raise HTTPException(403, "密码不正确")
    if db.execute("SELECT 1 FROM login_attempts WHERE key=?", (key,)).fetchone():
        db.execute("DELETE FROM login_attempts WHERE key=?", (key,))
        db.commit()


def lock(db, user):
    db.execute("BEGIN IMMEDIATE")
    if not db.execute(
        """SELECT 1 FROM users JOIN sessions ON users.id=sessions.user_id
        WHERE users.id=? AND users.status=? AND sessions.token_hash=? AND
        (purge_at IS NULL OR purge_at>?)""",
        (user["id"], user["status"], user["token_hash"], now_iso()),
    ).fetchone():
        raise HTTPException(409, "登录状态已变更，请重新登录")


@router.get("")
def overview(user=Restricted, db=DB):
    uid = user["id"]
    spaces = db.execute(
        """SELECT m.id,m.space_id,m.role,m.data_status,s.status,s.name,s.purge_at
        FROM space_memberships m JOIN spaces s ON s.id=m.space_id
        WHERE m.user_id=? AND m.left_at IS NULL AND (s.purge_at IS NULL OR s.purge_at>?)""",
        (uid, now_iso()),
    )
    items = db.execute(
        """SELECT v.id,v.membership_id,v.kind,v.saved_at,v.source,j.scheduled_at AS expires
        FROM vault_items v LEFT JOIN data_cleanup_jobs j ON v.temporary=1 AND j.kind='membership' AND j.target=v.membership_id
        WHERE v.user_id=? AND (v.temporary=0 OR (j.status!='done' AND j.scheduled_at>?)) ORDER BY v.id DESC""",
        (uid, now_iso()),
    )
    alerts = db.execute("SELECT * FROM privacy_notices WHERE user_id=? ORDER BY id DESC LIMIT 20", (uid,))
    return {
        "spaces": list(map(dict, spaces)),
        "items": list(map(dict, items)),
        "notices": list(map(dict, alerts)),
        "purge_at": user["purge_at"],
    }


def find_item(db, uid, item):
    r = db.execute(
        """SELECT v.*, j.scheduled_at AS expires FROM vault_items v
        LEFT JOIN data_cleanup_jobs j ON v.temporary=1 AND j.kind='membership' AND j.target=v.membership_id
        WHERE v.id=? AND v.user_id=? AND (v.temporary=0 OR (j.scheduled_at>? AND j.status!='done'))""",
        (item, uid, now_iso()),
    ).fetchone()
    if not r:
        raise HTTPException(404, "资料不存在或已到期")
    return r


@router.get("/originals/{mid}")
def originals(mid: int, kind: str = "", source: str = "", user=Account, db=DB, cipher=Key):
    db.execute("BEGIN")
    m = db.execute(
        """SELECT m.* FROM space_memberships m JOIN spaces s ON s.id=m.space_id
        WHERE m.id=? AND m.user_id=? AND left_at IS NULL AND (s.purge_at IS NULL OR s.purge_at>?)""",
        (mid, user["id"], now_iso()),
    ).fetchone()
    if not m:
        raise HTTPException(404, "资料不可用")
    if not kind:
        return [
            {"kind": k, "source": src, "created": info["created"]}
            for k, src, _, info in vault.records(db, cipher, m, index=True)
        ]
    item = next(vault.records(db, cipher, m, lookup=(kind, source)), None)
    if not item:
        raise HTTPException(404, "资料不存在")
    return item[3]


@router.get("/items/{item}")
def detail(item: int, user=Restricted, db=DB, cipher=Key):
    return cipher.decrypt_json(find_item(db, user["id"], item)["payload_enc"])


class Action(BaseModel):
    action: Literal["save", "erase", "restore", "leave"]
    password: str = ""


@router.post("/items/{item}")
def change_item(item: int, body: Action, request: Request, user=Account, db=DB):
    if body.action == "erase":
        verify(db, request, user, body.password)
    lock(db, user)
    r = find_item(db, user["id"], item)
    mid = r["membership_id"]
    if body.action == "erase":
        cleanup.receipt(db, "item", item, r["saved_at"])
        db.execute("DELETE FROM vault_items WHERE id=?", (item,))
    elif body.action == "save" and r["expires"]:
        db.execute(
            """DELETE FROM vault_items WHERE membership_id=? AND user_id=? AND temporary=0 AND EXISTS
            (SELECT 1 FROM vault_items t WHERE t.membership_id=vault_items.membership_id AND t.temporary=1
             AND t.kind=vault_items.kind AND t.source=vault_items.source)""",
            (mid, user["id"]),
        )
        db.execute(
            "UPDATE vault_items SET temporary=0 WHERE membership_id=? AND user_id=?", (mid, user["id"])
        )
        db.execute("DELETE FROM data_cleanup_jobs WHERE kind='membership' AND target=?", (mid,))
        db.execute("UPDATE space_memberships SET retention_until=NULL,data_status='saved' WHERE id=?", (mid,))
    else:
        raise HTTPException(409, "状态已变更")
    db.commit()
    return {"ok": True}


@router.post("/memberships/{mid}")
def change_membership(mid: int, body: Action, request: Request, user=Account, db=DB, cipher=Key):
    if body.action in ("erase", "restore"):
        verify(db, request, user, body.password)
    lock(db, user)
    m = db.execute(
        """SELECT m.*,s.status,s.owner_id,s.purge_at FROM space_memberships m JOIN spaces s ON s.id=m.space_id
        WHERE m.id=? AND m.user_id=? AND left_at IS NULL AND (s.purge_at IS NULL OR s.purge_at>?)""",
        (mid, user["id"], now_iso()),
    ).fetchone()
    if not m:
        raise HTTPException(404, "成员关系不存在或已到期")
    if body.action == "save":
        vault.collect(db, cipher, m, "copy")
    elif m["status"] != "pending":
        raise HTTPException(409, "仅冻结空间支持此操作")
    elif body.action == "restore" and m["owner_id"] == user["id"]:
        lifecycle.restore(db, "space", m["space_id"])
    elif body.action == "leave" and m["owner_id"] != user["id"]:
        lifecycle.depart(db, cipher, m, user["id"], "save")
    elif body.action == "erase":
        lifecycle.withdraw(db, cipher, m["space_id"], user["id"])
        vault.collect(db, cipher, m, "erase")
        cleanup.receipt(db, "private", mid, m["joined_at"])
    else:
        raise HTTPException(403, "无权操作")
    db.commit()
    return {"ok": True}


@router.get("/export")
def export(user=Restricted, db=DB, cipher=Key):
    db.execute("BEGIN")
    uid = user["id"]
    index = overview(user, db)
    result = {
        "account": {k: user[k] for k in ("username", "display_name", "created_at")},
        "progress": [dict(r) for r in db.execute("SELECT * FROM lesson_progress WHERE user_id=?", (uid,))],
        "vault": [dict(i, data=detail(i["id"], user, db, cipher)) for i in index["items"]],
        "spaces": [],
    }
    for s in index["spaces"]:
        m = db.execute("SELECT * FROM space_memberships WHERE id=?", (s["id"],)).fetchone()
        entries = [
            {"kind": k, "source": src, "data": data} for k, src, _, data in vault.records(db, cipher, m)
        ]
        sid = s["space_id"]
        notes = [
            {"target": r["target"], "text": cipher.decrypt_text(r["body_enc"])}
            for r in db.execute("SELECT * FROM space_notes WHERE space_id=? AND author_id=?", (sid, uid))
        ]
        preferences = [
            {"topic": r["topic_id"], "choice": cipher.decrypt_text(r["choice_enc"])}
            for r in db.execute("SELECT * FROM preferences WHERE space_id=? AND user_id=?", (sid, uid))
        ]
        comments = [
            cipher.decrypt_text(r[0])
            for r in db.execute(
                """SELECT c.body FROM comments c
            JOIN shared_snapshots ss ON ss.id=c.snapshot WHERE c.author=? AND ss.space_id=?""",
                (uid, sid),
            )
        ]
        result["spaces"].append(
            dict(s, records=entries, notes=notes, preferences=preferences, comments=comments)
        )
    return result


class Close(BaseModel):
    password: str
    confirm_username: str
    immediate: bool = False


@router.post("/close")
def close(body: Close, request: Request, user=Account, db=DB, cipher=Key):
    if body.confirm_username != user["username"]:
        raise HTTPException(409, "请输入完整用户名")
    verify(db, request, user, body.password)
    lock(db, user)
    due = lifecycle.request_close(db, cipher, user["id"])
    if body.immediate:
        vault.audit(db, "immediate_close")
        cleanup.purge_user(db, cipher, user["id"])
        db.execute("DELETE FROM data_cleanup_jobs WHERE kind='user' AND target=?", (user["id"],))
    db.commit()
    return {"purge_at": None if body.immediate else due}


@router.post("/cancel")
def cancel(user=Restricted, db=DB):
    lock(db, user)
    lifecycle.restore(db, "user", user["id"])
    for r in db.execute("SELECT id FROM spaces WHERE owner_id=? AND status='solo'", (user["id"],)).fetchall():
        db.execute("UPDATE spaces SET status='pending' WHERE id=?", (r[0],))
        lifecycle.restore(db, "space", r[0])
    db.execute("DELETE FROM sessions WHERE user_id=?", (user["id"],))
    db.commit()
    return {"ok": True}


class Promote(BaseModel):
    username: str
    password: str


@router.post("/promote")
def promote(body: Promote, request: Request, admin=Admin, db=DB):
    verify(db, request, admin, body.password)
    lock(db, admin)
    vault.audit(db, "promote")
    if not db.execute(
        "UPDATE users SET is_admin=1 WHERE username=? AND status='active' AND is_admin=0",
        (body.username.strip(),),
    ).rowcount:
        raise HTTPException(409, "未找到可指定的普通账号")
    db.commit()
    return {"ok": True}


@router.get("/maintenance")
def maintenance(request: Request, admin=Admin, db=DB):
    folder = request.app.state.settings.data_dir / "backups" / "automatic"
    return {
        "bytes": db.execute("PRAGMA page_count").fetchone()[0] * db.execute("PRAGMA page_size").fetchone()[0],
        "backup_enabled": bool(request.app.state.settings.backup_key),
        "audit_count": db.execute("SELECT COUNT(*) FROM privacy_audit").fetchone()[0],
        "violations": len(db.execute("PRAGMA foreign_key_check").fetchall()),
        "backups": len(list(folder.glob("between-backup-*.enc"))),
        "jobs": [
            dict(r)
            for r in db.execute("""SELECT kind,status,count(*) AS total,max(attempts) AS attempts,
            max(last_error) AS error FROM data_cleanup_jobs GROUP BY kind,status""")
        ],
    }


@router.post("/retry")
def retry(admin=Admin, db=DB, cipher=Key):
    cleanup.run_due(db, cipher)
    return {"ok": True}
