from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

from .db import INDEXES, SCHEMA, SCHEMA_VERSION, connect


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone() is not None


def _add_column(conn: sqlite3.Connection, table: str, definition: str, name: str) -> None:
    if name not in _columns(conn, table):
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {definition}")


def _set_version(conn: sqlite3.Connection, version: int) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
    )
    conn.execute(
        "INSERT INTO schema_meta(key, value) VALUES ('schema_version', ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (str(version),),
    )
    conn.commit()


def _migrate_legacy(conn: sqlite3.Connection) -> None:
    """Convert the old one-space-per-account schema without decrypting records."""
    _add_column(conn, "spaces", "owner_id INTEGER", "owner_id")
    _add_column(conn, "spaces", "max_members INTEGER NOT NULL DEFAULT 2", "max_members")
    _add_column(conn, "spaces", "updated_at TEXT", "updated_at")
    _add_column(conn, "topics", "space_id INTEGER", "space_id")
    _add_column(conn, "topics", "archived_at TEXT", "archived_at")
    _add_column(conn, "creatives", "space_id INTEGER", "space_id")
    _add_column(conn, "creatives", "archived_at TEXT", "archived_at")
    conn.execute("UPDATE spaces SET updated_at = COALESCE(updated_at, created_at)")

    owners = {
        row["space_id"]: row["uid"]
        for row in conn.execute(
            "SELECT u.space_id, MIN(u.id) AS uid FROM users u GROUP BY u.space_id"
        ).fetchall()
    }
    for space_id, owner_id in owners.items():
        conn.execute(
            "UPDATE spaces SET owner_id = ?, max_members = 2, updated_at = COALESCE(updated_at, created_at) WHERE id = ?",
            (owner_id, space_id),
        )

    # Accounts keep their global identity; memberships become explicit rows.
    for row in conn.execute(
        "SELECT id, space_id, created_at FROM users ORDER BY id"
    ).fetchall():
        conn.execute(
            "INSERT OR IGNORE INTO space_memberships(space_id, user_id, role, joined_at) VALUES (?,?,?,?)",
            (
                row["space_id"],
                row["id"],
                "owner" if owners.get(row["space_id"]) == row["id"] else "member",
                row["created_at"],
            ),
        )

    # Existing two-person plans become plans whose participants are both
    # members. Roles, confirmations and versions remain untouched.
    conn.execute(
        """
        INSERT OR IGNORE INTO plan_participants(plan_id, user_id, joined_version, joined_at)
        SELECT pl.id, u.id, 1, pl.created_at
        FROM plans pl JOIN users u ON u.space_id = pl.space_id
        """
    )

    # Preserve an unused legacy invite as a single-use invitation.
    for row in conn.execute(
        "SELECT id, invite_code, created_at FROM spaces WHERE invite_code IS NOT NULL AND invite_code != ''"
    ).fetchall():
        digest = hashlib.sha256(str(row["invite_code"]).strip().upper().encode()).hexdigest()
        conn.execute(
            """
            INSERT OR IGNORE INTO space_invitations
                (space_id, token_hash, created_by, created_at, max_uses, used_count)
            VALUES (?,?,?,?,1,0)
            """,
            (row["id"], digest, owners.get(row["id"], 1), row["created_at"]),
        )

    def rebuild_preferences() -> None:
        conn.execute(
            """
            CREATE TABLE preferences_new (
                space_id INTEGER NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                topic_id TEXT NOT NULL,
                choice_enc TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (space_id, user_id, topic_id)
            )
            """
        )
        conn.execute(
            """
            INSERT INTO preferences_new(space_id, user_id, topic_id, choice_enc, updated_at)
            SELECT u.space_id, p.user_id, p.topic_id, p.choice_enc, p.updated_at
            FROM preferences p JOIN users u ON u.id = p.user_id
            """
        )
        conn.execute("DROP TABLE preferences")
        conn.execute("ALTER TABLE preferences_new RENAME TO preferences")

    def rebuild_history() -> None:
        conn.execute(
            """
            CREATE TABLE preference_history_new (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                space_id INTEGER NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                topic_id TEXT NOT NULL,
                choice_enc TEXT NOT NULL,
                changed_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            INSERT INTO preference_history_new(id, space_id, user_id, topic_id, choice_enc, changed_at)
            SELECT h.id, u.space_id, h.user_id, h.topic_id, h.choice_enc, h.changed_at
            FROM preference_history h JOIN users u ON u.id = h.user_id
            """
        )
        conn.execute("DROP TABLE preference_history")
        conn.execute("ALTER TABLE preference_history_new RENAME TO preference_history")

    def rebuild_revisit() -> None:
        conn.execute(
            """
            CREATE TABLE revisit_marks_new (
                space_id INTEGER NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                topic_id TEXT NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY (space_id, user_id, topic_id)
            )
            """
        )
        conn.execute(
            """
            INSERT INTO revisit_marks_new(space_id, user_id, topic_id, created_at)
            SELECT u.space_id, r.user_id, r.topic_id, r.created_at
            FROM revisit_marks r JOIN users u ON u.id = r.user_id
            """
        )
        conn.execute("DROP TABLE revisit_marks")
        conn.execute("ALTER TABLE revisit_marks_new RENAME TO revisit_marks")

    def rebuild_consents() -> None:
        conn.execute(
            """
            CREATE TABLE ai_consents_new (
                space_id INTEGER NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                category TEXT NOT NULL,
                allowed INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (space_id, user_id, category)
            )
            """
        )
        conn.execute(
            """
            INSERT INTO ai_consents_new(space_id, user_id, category, allowed, updated_at)
            SELECT u.space_id, c.user_id, c.category, c.allowed, c.updated_at
            FROM ai_consents c JOIN users u ON u.id = c.user_id
            """
        )
        conn.execute("DROP TABLE ai_consents")
        conn.execute("ALTER TABLE ai_consents_new RENAME TO ai_consents")

    rebuild_preferences()
    rebuild_history()
    rebuild_revisit()
    rebuild_consents()

    # Rebuild accounts without the old authoritative users.space_id. All
    # membership-dependent data was copied above.
    conn.execute(
        """
        CREATE TABLE users_new (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE COLLATE NOCASE,
            display_name TEXT NOT NULL,
            password_hash TEXT NOT NULL,
            is_admin INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        INSERT INTO users_new(id, username, display_name, password_hash, is_admin, created_at)
        SELECT id, username, display_name, password_hash, is_admin, created_at FROM users
        """
    )
    conn.execute("DROP TABLE users")
    conn.execute("ALTER TABLE users_new RENAME TO users")

def _lifecycle(conn):
    # Old owner FKs restricted deletion even after dissolution. Preserve space
    # IDs and the AUTOINCREMENT high water mark, including deleted IDs.
    if any(r["name"] == "owner_id" and r["notnull"] for r in conn.execute("PRAGMA table_info(spaces)")):
        conn.execute("PRAGMA foreign_keys=OFF")
        try:
            conn.execute("BEGIN IMMEDIATE")
            seq = conn.execute("SELECT seq FROM sqlite_sequence WHERE name='spaces'").fetchone()
            conn.execute("""CREATE TABLE spaces_v8 (
                id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
                owner_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                max_members INTEGER NOT NULL DEFAULT 2, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""")
            conn.execute(
                """INSERT INTO spaces_v8 SELECT id,name,owner_id,max_members,created_at,updated_at FROM spaces"""
            )
            conn.execute("DROP TABLE spaces")
            conn.execute("ALTER TABLE spaces_v8 RENAME TO spaces")
            if seq:
                conn.execute("UPDATE sqlite_sequence SET seq=max(seq,?) WHERE name='spaces'", (seq[0],))
            if conn.execute("PRAGMA foreign_key_check").fetchone():
                raise RuntimeError("空间迁移外键检查失败")
            conn.commit()
        finally:
            conn.rollback()
            conn.execute("PRAGMA foreign_keys=ON")
    for table in ("users", "spaces"):
        _add_column(conn, table, "status TEXT NOT NULL DEFAULT 'active'", "status")
        _add_column(conn, table, "requested_at TEXT", "requested_at")
        _add_column(conn, table, "purge_at TEXT", "purge_at")
    for col in (
        "leave_reason TEXT",
        "removed_by INTEGER",
        "retention_until TEXT",
        "data_status TEXT NOT NULL DEFAULT 'active'",
    ):
        _add_column(conn, "space_memberships", col, col.split()[0])


def migrate(db_path: str | Path) -> None:
    conn = connect(db_path)
    conn.isolation_level = None
    try:
        exists = _table_exists(conn, "users")
        if not exists:
            conn.executescript(SCHEMA)
            _lifecycle(conn)
            conn.executescript(INDEXES)
            _set_version(conn, SCHEMA_VERSION)
            return

        version_row = None
        if _table_exists(conn, "schema_meta"):
            version_row = conn.execute(
                "SELECT value FROM schema_meta WHERE key = 'schema_version'"
            ).fetchone()
        version = int(version_row["value"]) if version_row else 1
        if version > SCHEMA_VERSION:
            raise RuntimeError(
                f"数据库版本 {version} 高于当前支持版本 {SCHEMA_VERSION}，请先升级应用或恢复备份"
            )

        if version < SCHEMA_VERSION and "space_id" in _columns(conn, "users"):
            # The migration temporarily drops a parent table, so foreign keys
            # must be disabled outside a transaction. They are checked and
            # re-enabled before this function returns.
            # New tables can be created while old tables still exist; the
            # destructive part below then runs as one SQLite transaction.
            conn.executescript(SCHEMA)
            conn.execute("PRAGMA foreign_keys = OFF")
            conn.execute("BEGIN")
            try:
                _migrate_legacy(conn)
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
            finally:
                conn.execute("PRAGMA foreign_keys = ON")
        else:
            conn.executescript(SCHEMA)

        _lifecycle(conn)
        if "channel" not in _columns(conn, "user_push_preferences"):
            conn.execute("ALTER TABLE user_push_preferences RENAME TO legacy_push_preferences")
            conn.executescript(SCHEMA)
        if "is_custom" not in _columns(conn, "ai_quotas"):
            # Legacy first use stored 10 automatically. Unused rows were set manually.
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("ALTER TABLE ai_quotas ADD COLUMN is_custom INTEGER NOT NULL DEFAULT 0")
            conn.execute("UPDATE ai_quotas SET is_custom=1 WHERE daily_limit <> 10 OR day = ''")
            conn.commit()
        _add_column(conn, "photos", "attached INTEGER DEFAULT 0", "attached")
        for table in ("diary_entries", "shared_snapshots"):
            _add_column(conn, table, "extra_enc TEXT", "extra_enc")
        _add_column(conn, "shared_snapshots", "discussion INTEGER DEFAULT 0", "discussion")
        _add_column(conn, "notification_outbox", "channel TEXT NOT NULL DEFAULT 'legacy'", "channel")
        _add_column(conn, "lessons", "deleted_at TEXT", "deleted_at")
        _add_column(conn, "topics", "deleted_at TEXT", "deleted_at")
        _add_column(conn, "creatives", "deleted_at TEXT", "deleted_at")
        _add_column(conn, "review_templates", "deleted_at TEXT", "deleted_at")
        _add_column(conn, "space_push_policies", "detail INTEGER NOT NULL DEFAULT 0", "detail")
        _add_column(conn, "user_push_preferences", "detail INTEGER NOT NULL DEFAULT 0", "detail")
        _add_column(conn, "notification_outbox", "detail INTEGER NOT NULL DEFAULT 0", "detail")
        _add_column(conn, "notification_outbox", "comment_id INTEGER", "comment_id")
        if version < 5:
            conn.execute("UPDATE notification_outbox SET status='cancelled', title_enc='' "
                         "WHERE channel='legacy' AND status IN ('pending','sending')")
            conn.commit()
        conn.executescript(INDEXES)
        violations = conn.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise RuntimeError("数据库迁移后外键检查失败")
        _set_version(conn, SCHEMA_VERSION)
    finally:
        conn.close()
