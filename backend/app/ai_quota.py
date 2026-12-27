import sqlite3

from fastapi import HTTPException

from .utc import local_now

DEFAULT_LIMIT = 10


def default_limit(db: sqlite3.Connection) -> int:
    row = db.execute("SELECT value FROM meta WHERE key='ai_default_limit'").fetchone()
    return int(row[0]) if row else DEFAULT_LIMIT


def quotas(db: sqlite3.Connection, timezone: str, user_id: int | None = None) -> list[dict]:
    day = local_now(timezone).date().isoformat()
    rows = db.execute(
        """SELECT u.id, u.username, u.display_name,
                  CASE WHEN q.is_custom THEN q.daily_limit ELSE ? END AS daily_limit,
                  COALESCE(q.is_custom, 0) AS is_custom,
                  CASE WHEN q.day = ? THEN q.used ELSE 0 END AS used
           FROM users u LEFT JOIN ai_quotas q ON q.user_id = u.id
           WHERE ? IS NULL OR u.id = ? ORDER BY u.id""",
        (default_limit(db), day, user_id, user_id),
    )
    return [dict(row, is_custom=bool(row["is_custom"])) for row in rows]


def reserve(db: sqlite3.Connection, user_id: int, timezone: str) -> None:
    # Serialize the day change and debit, releasing the lock before network I/O.
    with db:
        db.execute("BEGIN IMMEDIATE")
        day = local_now(timezone).date().isoformat()
        row = db.execute("SELECT * FROM ai_quotas WHERE user_id=?", (user_id,)).fetchone()
        limit = row["daily_limit"] if row and row["is_custom"] else default_limit(db)
        used = row["used"] if row and row["day"] == day else 0
        if used >= limit:
            detail = "管理员已停用此账号的 AI 助手" if not limit else f"今日 AI 助手额度已用完，每日 0 时（{timezone}）重置"
            raise HTTPException(status_code=429, detail=detail)
        db.execute(
            """INSERT INTO ai_quotas(user_id, daily_limit, day, used) VALUES (?, ?, ?, ?)
               ON CONFLICT(user_id) DO UPDATE SET day = excluded.day, used = excluded.used""",
            (user_id, limit, day, used + 1),
        )
