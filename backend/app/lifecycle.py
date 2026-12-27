"""State transitions run inside a caller-owned BEGIN IMMEDIATE transaction."""

from fastapi import HTTPException

from .spaces_service import end_membership
from .utc import now_iso
from .vault import audit, collect, deadline, notice, schedule


def revoke(db, sid, uid=None):
    if any(c["name"] == "space_id" for c in db.execute("PRAGMA table_info(legacy_push_preferences)")):
        db.execute(
            "DELETE FROM legacy_push_preferences WHERE space_id=? AND (? IS NULL OR user_id=?)",
            (sid, uid, uid),
        )
    for table in (
        "ai_consents",
        "preferences",
        "preference_history",
        "revisit_marks",
        "user_push_preferences",
        "inbox",
        "notification_outbox",
    ):
        if uid is None:
            db.execute(f"DELETE FROM {table} WHERE space_id=?", (sid,))
        else:
            db.execute(f"DELETE FROM {table} WHERE space_id=? AND user_id=?", (sid, uid))
    db.execute(
        """UPDATE space_invitations SET revoked_at=? WHERE space_id=?
        AND (? IS NULL OR created_by=?) AND revoked_at IS NULL""",
        (now_iso(), sid, uid, uid),
    )


def withdraw(db, cipher, sid, uid):
    revoke(db, sid, uid)
    for table in ("inbox", "notification_outbox"):
        db.execute(
            f"""DELETE FROM {table} WHERE space_id=? AND resource_type='record'
            AND (resource_id IN (SELECT CAST(id AS TEXT) FROM shared_snapshots WHERE space_id=? AND author_id=?)
              OR comment_id IN (SELECT id FROM comments WHERE author=?))""",
            (sid, sid, uid, uid),
        )
    db.execute("DELETE FROM shared_snapshots WHERE space_id=? AND author_id=?", (sid, uid))
    db.execute("DELETE FROM space_notes WHERE space_id=? AND author_id=?", (sid, uid))
    db.execute(
        "DELETE FROM comments WHERE author=? AND snapshot IN (SELECT id FROM shared_snapshots WHERE space_id=?)",
        (uid, sid),
    )
    db.execute(
        "UPDATE play_guides SET shared_at=NULL,revoked_at=? WHERE space_id=? AND created_by=?",
        (now_iso(), sid, uid),
    )
    db.execute(
        """UPDATE review_values SET shared=0 WHERE review_id IN (SELECT r.id FROM reviews r
        JOIN plans p ON p.id=r.plan_id WHERE r.user_id=? AND p.space_id=?)""",
        (uid, sid),
    )
    for r in db.execute("SELECT * FROM moments WHERE space_id=?", (sid,)):
        data = cipher.decrypt_json(r["data"])
        if r["owner"] == uid:
            data.update(scope="private", viewers=[], editors=[])
        elif uid in data["viewers"] or uid in data["editors"]:
            for key in ("viewers", "editors"):
                data[key] = [i for i in data[key] if i != uid]
        else:
            continue
        db.execute(
            "UPDATE moments SET revision=revision+1,data=? WHERE id=?", (cipher.encrypt_json(data), r["id"])
        )


def depart(db, cipher, m, actor, mode):
    uid, sid = m["user_id"], m["space_id"]
    withdraw(db, cipher, sid, uid)
    collect(db, cipher, m, mode)
    end_membership(db, sid, uid, actor, cipher)
    reason = "left" if uid == actor else "removed"
    db.execute(
        "UPDATE space_memberships SET leave_reason=?,removed_by=? WHERE id=?", (reason, actor, m["id"])
    )
    audit(db, reason)
    if reason == "removed":
        notice(db, uid, "你已被移出一个空间。私人资料可在 30 天内取回。")


def pause(db, sid, uid=None):
    ts = now_iso()
    db.execute(
        """UPDATE plans SET lifecycle='paused',paused_at=?,started_at=NULL,
        version=version+1,updated_at=? WHERE space_id=? AND lifecycle IN ('active','paused')
        AND (? IS NULL OR id IN (SELECT plan_id FROM plan_participants WHERE user_id=? AND left_at IS NULL))""",
        (ts, ts, sid, uid, uid),
    )


def freeze(db, sid):
    due = deadline()
    db.execute(
        "UPDATE spaces SET status='pending',requested_at=?,purge_at=? WHERE id=?", (now_iso(), due, sid)
    )
    revoke(db, sid)
    pause(db, sid)
    schedule(db, "space", sid, due)
    audit(db, "freeze")
    for r in db.execute("SELECT user_id FROM space_memberships WHERE space_id=? AND left_at IS NULL", (sid,)):
        notice(db, r[0], "一个空间已冻结。请在 30 天内转存私人资料。")
    return due


def restore(db, kind, target):
    audit(db, "restore_" + kind)
    table = "spaces" if kind == "space" else "users"
    if not db.execute(
        f"""UPDATE {table} SET status='active',requested_at=NULL,purge_at=NULL
        WHERE id=? AND status='pending' AND purge_at>?""",
        (target, now_iso()),
    ).rowcount:
        raise HTTPException(409, "已过恢复期或状态已变更")
    db.execute("DELETE FROM data_cleanup_jobs WHERE kind=? AND target=?", (kind, target))


def request_close(db, cipher, uid):
    if db.execute(
        """SELECT 1 FROM users WHERE id=? AND is_admin=1 AND NOT EXISTS
        (SELECT 1 FROM users WHERE is_admin=1 AND id<>? AND status='active')""",
        (uid, uid),
    ).fetchone():
        raise HTTPException(409, "请先指定其他站点管理员")
    for s in db.execute("SELECT * FROM spaces WHERE owner_id=? AND status='active'", (uid,)).fetchall():
        if db.execute(
            "SELECT 1 FROM space_memberships WHERE space_id=? AND user_id<>? AND left_at IS NULL",
            (s["id"], uid),
        ).fetchone():
            raise HTTPException(409, "请先转移多人空间所有权或申请解散")
        freeze(db, s["id"])
        db.execute("UPDATE spaces SET status='solo' WHERE id=?", (s["id"],))
    for m in db.execute(
        "SELECT * FROM space_memberships WHERE user_id=? AND left_at IS NULL", (uid,)
    ).fetchall():
        withdraw(db, cipher, m["space_id"], uid)
        pause(db, m["space_id"], uid)
    due = deadline(15)
    db.execute(
        "UPDATE users SET status='pending',requested_at=?,purge_at=? WHERE id=?", (now_iso(), due, uid)
    )
    for table in ("sessions", "push_bindings", "push_requests"):
        db.execute(f"DELETE FROM {table} WHERE user_id=?", (uid,))
    schedule(db, "user", uid, due)
    audit(db, "close")
    return due
