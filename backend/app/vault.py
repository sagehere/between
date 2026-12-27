"""Personal records are keyed by account and membership epoch, never by space FK."""

from datetime import timedelta

from .utc import now_iso, now_utc, to_iso


def deadline(days=30):
    return to_iso(now_utc() + timedelta(days=days))


def schedule(db, kind, target, due):
    db.execute(
        """INSERT INTO data_cleanup_jobs(kind,target,scheduled_at) VALUES(?,?,?)
        ON CONFLICT(kind,target) DO UPDATE SET scheduled_at=excluded.scheduled_at,
        status='waiting',attempts=0,last_error=NULL,completed_at=NULL""",
        (kind, target, due),
    )


def audit(db, action):
    db.execute("INSERT INTO privacy_audit(action,created_at) VALUES(?,?)", (action, now_iso()))


def notice(db, uid, message):
    db.execute(
        "INSERT INTO privacy_notices(user_id,message,created_at) VALUES(?,?,?)", (uid, message, now_iso())
    )


# The only columns allowed into a personal export. No participant lists,
# recipient identifiers, session material or other people's review answers.
SOURCES = {
    "diary_entries": ("user_id", "created_at", "id", ("title_enc", "content_enc", "extra_enc")),
    "photos": ("owner", "created", "id", ("data",)),
    "diary_drafts": ("owner", "joined", "entry", ("data",)),
    "moments": ("owner", "created", "id", ("data",)),
    "play_guides": ("created_by", "created_at", "id", ("title_enc", "target_title_enc", "body_enc")),
    "reviews": ("user_id", "created_at", "id", ("template_id",)),
}


def records(db, cipher, m, *, index=False, lookup=None):
    uid, sid = m["user_id"], m["space_id"]
    for table, (owner, stamp, pk, columns) in SOURCES.items():
        if lookup and lookup[0] != table:
            continue
        scope = "plan_id IN (SELECT id FROM plans WHERE space_id=?)" if table == "reviews" else "space_id=?"
        columns_sql = f"{pk},{stamp}" if index else "*"
        sql = f"SELECT rowid AS rid,{columns_sql} FROM {table} WHERE {scope} AND {owner}=?"
        args = [sid, uid]
        if lookup:
            sql += f" AND {pk}=?"
            args.append(lookup[1])
        if m["left_at"]:
            sql += f" AND {stamp}<=?"
            args.append(m["left_at"])
        for row in db.execute(sql, args):
            data = {"created": row[stamp]}
            if index:
                yield table, str(row[pk]), row["rid"], data
                continue
            for key in columns:
                raw = row[key]
                if not raw:
                    continue
                if key == "template_id":
                    data["template"] = raw
                    data["answers"] = {
                        v["field_key"]: cipher.decrypt_json(v["value_enc"])
                        for v in db.execute("SELECT * FROM review_values WHERE review_id=?", (row["id"],))
                    }
                elif table == "photos":
                    data["jpeg"] = cipher.decrypt_text(raw)
                elif key in ("extra_enc", "body_enc", "data"):
                    value = cipher.decrypt_json(raw)
                    if table == "moments":
                        value = {k: value.get(k) for k in ("title", "content", "day")}
                    data[key.removesuffix("_enc")] = value
                else:
                    data[key.removesuffix("_enc")] = cipher.decrypt_text(raw)
            yield table, str(row[pk]), row["rid"], data


def collect(db, cipher, m, mode):
    """Copy while active, move on separation. A saved copy never expires."""
    mid, uid = m["id"], m["user_id"]
    ts = now_iso()
    for kind, source, rid, data in records(db, cipher, m):
        copied = False
        if mode == "hold":
            previous = db.execute(
                """SELECT payload_enc FROM vault_items WHERE user_id=? AND membership_id=?
                AND kind=? AND source=? AND temporary=0""",
                (uid, mid, kind, source),
            ).fetchone()
            copied = previous and cipher.decrypt_json(previous[0]) == data
        if mode != "erase" and not copied:
            db.execute(
                """INSERT INTO vault_items(user_id,membership_id,kind,source,payload_enc,saved_at,temporary)
                VALUES(?,?,?,?,?,?,?) ON CONFLICT(user_id,membership_id,kind,source,temporary)
                DO UPDATE SET payload_enc=excluded.payload_enc,saved_at=excluded.saved_at""",
                (uid, mid, kind, source, cipher.encrypt_json(data), ts, mode == "hold"),
            )
        if mode != "copy":
            if kind == "reviews":
                db.execute("DELETE FROM review_values WHERE review_id=?", (source,))
            db.execute(f"DELETE FROM {kind} WHERE rowid=?", (rid,))
    if mode == "erase":
        db.execute("DELETE FROM vault_items WHERE membership_id=? AND user_id=?", (mid, uid))
    if (
        mode == "hold"
        and not db.execute(
            "SELECT 1 FROM vault_items WHERE membership_id=? AND temporary=1", (mid,)
        ).fetchone()
    ):
        mode = "save"
    due = deadline() if mode == "hold" else None
    state = {"hold": "waiting", "erase": "deleted", "copy": "saved", "save": "saved"}[mode]
    db.execute("UPDATE space_memberships SET retention_until=?,data_status=? WHERE id=?", (due, state, mid))
    if due:
        schedule(db, "membership", mid, due)


def migrate_departures(db, cipher):
    # Old departures had no expiry. Process oldest first so later re-joins
    # keep their own records. The marker and move commit together.
    with db:
        db.execute("BEGIN IMMEDIATE")
        for m in db.execute("""SELECT * FROM space_memberships WHERE left_at IS NOT NULL
                AND data_status='active' ORDER BY id""").fetchall():
            collect(db, cipher, m, "hold")
            db.execute("UPDATE space_memberships SET leave_reason='legacy' WHERE id=?", (m["id"],))
            notice(db, m["user_id"], "历史退出资料已隔离，可在 30 天内转存。")
            sid, uid, until = m["space_id"], m["user_id"], m["left_at"]
            db.execute(
                "DELETE FROM shared_snapshots WHERE space_id=? AND author_id=? AND created_at<=?",
                (sid, uid, until),
            )
            db.execute(
                "DELETE FROM space_notes WHERE space_id=? AND author_id=? AND created_at<=?",
                (sid, uid, until),
            )
            db.execute(
                """DELETE FROM comments WHERE author=? AND created<=? AND snapshot IN
                (SELECT id FROM shared_snapshots WHERE space_id=?)""",
                (uid, until, sid),
            )
