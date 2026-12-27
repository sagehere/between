"""SQLite serializes workers and recovery requests with BEGIN IMMEDIATE."""

import hashlib
import logging
import shutil
from contextlib import closing
from pathlib import Path

from .backup import create_backup
from .db import connect
from .lifecycle import withdraw
from .utc import now_iso, now_utc
from .vault import deadline

log = logging.getLogger("between.cleanup")


def attach_receipts(db):
    if any(r[1] == "receipts" for r in db.execute("PRAGMA database_list")):
        return
    path = db.execute("PRAGMA database_list").fetchone()[2]
    db.execute("ATTACH DATABASE ? AS receipts", (path + ".deletions",))
    db.execute("""CREATE TABLE IF NOT EXISTS receipts.erased(
        kind TEXT, fingerprint TEXT, at TEXT, PRIMARY KEY(kind,fingerprint))""")


def fingerprint(kind, target, stamp):
    return hashlib.sha256(f"{kind}/{target}/{stamp}".encode()).hexdigest()


def receipt(db, kind, target, stamp):
    attach_receipts(db)
    digest = fingerprint(kind, target, stamp)
    db.execute("INSERT OR REPLACE INTO receipts.erased VALUES(?,?,?)", (kind, digest, now_iso()))
    db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", ("erased:" + digest, now_iso()))


def legacy_preferences(db, column, value):
    if any(c["name"] == column for c in db.execute("PRAGMA table_info(legacy_push_preferences)")):
        db.execute(f"DELETE FROM legacy_push_preferences WHERE {column}=?", (value,))


def purge_space(db, sid):
    row = db.execute("SELECT created_at FROM spaces WHERE id=?", (sid,)).fetchone()
    if not row:
        return
    receipt(db, "space", sid, row[0])
    legacy_preferences(db, "space_id", sid)
    # Legacy databases may lack cascades. Work from leaves to parents.
    db.execute(
        "DELETE FROM comments WHERE snapshot IN (SELECT id FROM shared_snapshots WHERE space_id=?)", (sid,)
    )
    db.execute(
        """DELETE FROM review_values WHERE review_id IN (SELECT r.id FROM reviews r
        JOIN plans p ON p.id=r.plan_id WHERE p.space_id=?)""",
        (sid,),
    )
    for table in (
        "reviews",
        "plan_confirmations",
        "plan_events",
        "plan_roles",
        "plan_versions",
        "plan_participants",
    ):
        db.execute(f"DELETE FROM {table} WHERE plan_id IN (SELECT id FROM plans WHERE space_id=?)", (sid,))
    for table in (
        "plans",
        "shared_snapshots",
        "diary_entries",
        "topics",
        "creatives",
        "ai_usage_logs",
        "space_invitations",
        "space_memberships",
        "space_badges",
        "space_content_hides",
        "preferences",
        "preference_history",
        "revisit_marks",
        "ai_consents",
        "play_guides",
        "photos",
        "diary_drafts",
        "moments",
        "space_notes",
        "notification_outbox",
        "inbox",
        "user_push_preferences",
        "space_push_policies",
    ):
        db.execute(f"DELETE FROM {table} WHERE space_id=?", (sid,))
    db.execute("DELETE FROM spaces WHERE id=?", (sid,))


def erase_epoch(db, mid):
    db.execute("DELETE FROM vault_items WHERE membership_id=? AND temporary=1", (mid,))
    db.execute("UPDATE space_memberships SET retention_until=NULL,data_status='deleted' WHERE id=?", (mid,))


def purge_user(db, cipher, uid):
    u = db.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if not u:
        return
    receipt(db, "user", uid, u["created_at"])
    legacy_preferences(db, "user_id", uid)
    for s in db.execute("SELECT * FROM spaces WHERE owner_id=?", (uid,)).fetchall():
        if s["status"] == "solo":
            purge_space(db, s["id"])
            db.execute("DELETE FROM data_cleanup_jobs WHERE kind='space' AND target=?", (s["id"],))
        elif s["status"] == "pending":
            db.execute("UPDATE spaces SET owner_id=NULL WHERE id=?", (s["id"],))
        else:
            raise RuntimeError("unresolved ownership")
    for table, col in (("inbox", "event_key"), ("notification_outbox", "dedupe_key")):
        db.execute(
            f"DELETE FROM {table} WHERE {col} LIKE ? OR {col} LIKE ?",
            (f"member_joined:{uid}:%", f"member_left:{uid}:%"),
        )
    for m in db.execute("SELECT * FROM space_memberships WHERE user_id=?", (uid,)).fetchall():
        withdraw(db, cipher, m["space_id"], uid)
    db.execute(
        "DELETE FROM data_cleanup_jobs WHERE kind='membership' AND target IN (SELECT membership_id FROM vault_items WHERE user_id=?)",
        (uid,),
    )
    db.execute("DELETE FROM login_attempts WHERE key=?", ("verify:" + str(uid),))
    db.execute("DELETE FROM login_attempts WHERE key=?", ("login:" + u["username"].lower(),))
    db.execute("DELETE FROM space_invitations WHERE created_by=?", (uid,))
    db.execute("DELETE FROM ai_usage_logs WHERE user_id=?", (uid,))
    db.execute(
        "DELETE FROM review_values WHERE review_id IN (SELECT id FROM reviews WHERE user_id=?)", (uid,)
    )
    for table in (
        "reviews",
        "plan_roles",
        "plan_confirmations",
        "plan_participants",
        "lesson_progress",
        "diary_entries",
    ):
        db.execute(f"DELETE FROM {table} WHERE user_id=?", (uid,))
    for table, column in (
        ("plans", "paused_by"),
        ("plans", "cancelled_by"),
        ("plan_events", "actor_id"),
        ("plan_versions", "created_by"),
        ("space_push_policies", "updated_by"),
        ("space_memberships", "removed_by"),
        ("content_candidates", "reviewed_by"),
    ):
        db.execute(f"UPDATE {table} SET {column}=NULL WHERE {column}=?", (uid,))
    for table in ("plans", "content_candidates"):
        db.execute(f"UPDATE {table} SET created_by=0 WHERE created_by=?", (uid,))
    for r in db.execute("SELECT id,snapshot_enc FROM plan_versions"):
        data = cipher.decrypt_json(r["snapshot_enc"])
        if uid in data.get("participant_ids", []) or str(uid) in data.get("roles", {}):
            data.get("roles", {}).pop(str(uid), None)
            data["participant_ids"] = [v for v in data.get("participant_ids", []) if v != uid]
            db.execute(
                "UPDATE plan_versions SET snapshot_enc=? WHERE id=?", (cipher.encrypt_json(data), r["id"])
            )
    for table, col in (
        ("comments", "author"),
        ("moments", "owner"),
        ("diary_drafts", "owner"),
        ("photos", "owner"),
        ("play_guides", "created_by"),
        ("space_notes", "author_id"),
        ("shared_snapshots", "author_id"),
    ):
        db.execute(f"DELETE FROM {table} WHERE {col}=?", (uid,))
    db.execute("DELETE FROM users WHERE id=?", (uid,))


def replay(db, cipher):
    """A restored snapshot must not resurrect completed deletions."""
    with db:
        attach_receipts(db)
        db.execute("BEGIN IMMEDIATE")
        marks = {
            r[0]
            for r in db.execute("""SELECT fingerprint FROM receipts.erased e WHERE NOT EXISTS
            (SELECT 1 FROM meta WHERE key='erased:'||e.fingerprint AND value>=e.at)""")
        }
        if not marks:
            return
        for kind, table, stamp in (
            ("erase", "space_memberships", "joined_at"),
            ("membership", "space_memberships", "joined_at"),
            ("private", "space_memberships", "joined_at"),
            ("item", "vault_items", "saved_at"),
            ("space", "spaces", "created_at"),
            ("user", "users", "created_at"),
        ):
            for r in db.execute(f"SELECT id,{stamp} FROM {table}").fetchall():
                key = r[0]
                if fingerprint(kind, key, r[1]) not in marks:
                    continue
                if kind == "space":
                    purge_space(db, key)
                elif kind == "user":
                    from .lifecycle import freeze

                    for s in db.execute(
                        "SELECT id FROM spaces WHERE owner_id=? AND status='active'", (key,)
                    ).fetchall():
                        freeze(db, s[0])
                    purge_user(db, cipher, key)
                elif kind == "item":
                    db.execute("DELETE FROM vault_items WHERE id=?", (key,))
                else:
                    from .vault import collect

                    m = db.execute("SELECT * FROM space_memberships WHERE id=?", (key,)).fetchone()
                    if kind == "private":
                        withdraw(db, cipher, m["space_id"], m["user_id"])
                        collect(db, cipher, m, "erase")
                        continue
                    if not m["left_at"]:
                        withdraw(db, cipher, m["space_id"], m["user_id"])
                        from .spaces_service import end_membership

                        collect(db, cipher, m, "erase" if kind == "erase" else "hold")
                        end_membership(db, m["space_id"], m["user_id"], None, cipher)
                    erase_epoch(db, key)
                    db.execute("DELETE FROM data_cleanup_jobs WHERE kind='membership' AND target=?", (key,))
        db.executemany(
            "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", [("erased:" + k, now_iso()) for k in marks]
        )
        # All restored sessions, delivery credentials and outstanding grants
        # need fresh consent after replay against an older account graph.
        for table in (
            "sessions",
            "push_requests",
            "notification_outbox",
            "user_push_preferences",
            "ai_consents",
        ):
            db.execute(f"DELETE FROM {table}")
        db.execute("UPDATE space_invitations SET revoked_at=? WHERE revoked_at IS NULL", (now_iso(),))


def run_job(db, cipher, j):
    target, kind = j["target"], j["kind"]
    if kind == "membership":
        m = db.execute("SELECT * FROM space_memberships WHERE id=?", (target,)).fetchone()
        if m:
            if m["data_status"] != "waiting" or m["retention_until"] != j["scheduled_at"]:
                raise RuntimeError("retention conflict")
            receipt(db, "membership", target, m["joined_at"])
        for item in db.execute(
            "SELECT id,saved_at FROM vault_items WHERE membership_id=? AND temporary=1", (target,)
        ):
            receipt(db, "item", item["id"], item["saved_at"])
        erase_epoch(db, target)
    else:
        table = {"user": "users", "space": "spaces"}[kind]
        row = db.execute(f"SELECT * FROM {table} WHERE id=?", (target,)).fetchone()
        if row:
            if row["status"] not in ("pending", "solo") or row["purge_at"] != j["scheduled_at"]:
                raise RuntimeError("state conflict")
            if kind == "user":
                purge_user(db, cipher, target)
            else:
                purge_space(db, target)
    db.execute(
        "UPDATE data_cleanup_jobs SET status='done',completed_at=?,last_error=NULL WHERE id=?",
        (now_iso(), j["id"]),
    )


def run_due(db, cipher):
    attach_receipts(db)
    for r in db.execute(
        """SELECT id FROM data_cleanup_jobs WHERE status IN ('waiting','failed')
        AND scheduled_at<=? ORDER BY attempts,scheduled_at LIMIT 100""",
        (now_iso(),),
    ).fetchall():
        with db:
            db.execute("BEGIN IMMEDIATE")
            j = db.execute(
                """SELECT * FROM data_cleanup_jobs WHERE id=? AND status IN ('waiting','failed')
                AND scheduled_at<=?""",
                (r[0], now_iso()),
            ).fetchone()
            if not j:
                continue
            db.execute("SAVEPOINT work")
            try:
                run_job(db, cipher, j)
            except Exception as exc:  # noqa: BLE001 - isolate failed work and retry the job
                db.execute("ROLLBACK TO work")
                db.execute(
                    "UPDATE data_cleanup_jobs SET attempts=attempts+1,status='failed',last_error=? WHERE id=?",
                    (type(exc).__name__, j["id"]),
                )
                log.error("清理任务 %d 失败 (%s)", j["id"], type(exc).__name__)


def maintain(settings, cipher):
    with closing(connect(settings.db_path)) as db:
        run_due(db, cipher)
        with db:
            now = now_iso()
            db.execute("DELETE FROM sessions WHERE expires_at<=?", (now,))
            db.execute("DELETE FROM push_requests WHERE expires<unixepoch()")
            db.execute("DELETE FROM photos WHERE attached=0 AND created<?", (deadline(-1),))
            db.execute("""DELETE FROM ai_usage_logs WHERE user_id NOT IN (SELECT id FROM users)
                OR space_id NOT IN (SELECT id FROM spaces)""")
            db.execute("DELETE FROM ai_usage_logs WHERE created_at<?", (deadline(-30),))
            db.execute("DELETE FROM privacy_notices WHERE created_at<?", (deadline(-30),))
            db.execute(
                "DELETE FROM login_attempts WHERE updated_at<? AND (locked_until IS NULL OR locked_until<?)",
                (deadline(-30), now),
            )
            db.execute(
                "DELETE FROM space_invitations WHERE COALESCE(revoked_at,expires_at)<?", (deadline(-7),)
            )
            db.execute(
                "DELETE FROM notification_outbox WHERE status IN ('sent','failed','cancelled') AND COALESCE(sent_at,created_at)<?",
                (deadline(-7),),
            )
            db.execute("DELETE FROM privacy_audit WHERE created_at<?", (deadline(-90),))
            db.execute("DELETE FROM data_cleanup_jobs WHERE completed_at<?", (deadline(-90),))
            if now_utc().weekday() == 0:
                issues = db.execute("PRAGMA foreign_key_check").fetchall()
                if issues:
                    log.error("外键检查发现 %d 条异常，需人工核查", len(issues))
        db.execute("PRAGMA wal_checkpoint(PASSIVE)")
        day = now_utc().strftime("%Y%m%d")
        if settings.backup_key:
            folder = Path(settings.data_dir) / "backups" / "automatic"
            if not any(folder.glob(f"between-backup-{day}-*.enc")):
                # Lock only the backup directory. SQLite's online backup API
                # must remain free to read during other workers' writes.
                import os

                folder.mkdir(parents=True, exist_ok=True)
                with (folder / ".worker.lock").open("a") as handle:
                    if os.name == "posix":
                        import fcntl

                        fcntl.flock(handle, fcntl.LOCK_EX)
                    if not any(folder.glob(f"between-backup-{day}-*.enc")):
                        create_backup(settings.db_path, settings.backup_key, folder)
            for f in folder.glob("between-backup-*.enc"):
                if now_utc().timestamp() - f.stat().st_mtime > 30 * 86400:
                    f.unlink(missing_ok=True)
        if day.endswith("01"):
            free = db.execute("PRAGMA freelist_count").fetchone()[0]
            pages = db.execute("PRAGMA page_count").fetchone()[0]
            size = db.execute("PRAGMA page_size").fetchone()[0]
            if (
                free * 4 > pages
                and free * size > 100 * 1024**2
                and shutil.disk_usage(settings.data_dir).free > pages * size * 2
            ) and db.execute("PRAGMA integrity_check").fetchone()[0] == "ok":
                db.execute("VACUUM")
