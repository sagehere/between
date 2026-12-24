from __future__ import annotations

import sqlite3

from .utc import now_iso


def _award(db: sqlite3.Connection, space_id: int, code: str) -> bool:
    cur = db.execute(
        "INSERT OR IGNORE INTO space_badges(space_id, code, awarded_at) VALUES (?,?,?)",
        (space_id, code, now_iso()),
    )
    return cur.rowcount > 0


def evaluate_badges(db: sqlite3.Connection, space_id: int) -> list[str]:
    """Award badges from shared/joint facts only.

    Review content is never inspected here, only the fact that a participant
    explicitly marked an item as shared.
    """
    newly: list[str] = []
    plans_count = db.execute("SELECT COUNT(*) AS n FROM plans WHERE space_id = ?", (space_id,)).fetchone()["n"]
    ended_count = db.execute(
        "SELECT COUNT(*) AS n FROM plans WHERE space_id = ? AND lifecycle = 'ended'", (space_id,)
    ).fetchone()["n"]
    snapshot_count = db.execute(
        "SELECT COUNT(*) AS n FROM shared_snapshots WHERE space_id = ? AND revoked_at IS NULL", (space_id,)
    ).fetchone()["n"]
    shared_review_count = db.execute(
        """
        SELECT COUNT(*) AS n FROM review_values rv
        JOIN reviews r ON r.id = rv.review_id
        JOIN plans p ON p.id = r.plan_id
        WHERE p.space_id = ? AND rv.shared = 1 AND r.status = 'submitted'
        """,
        (space_id,),
    ).fetchone()["n"]
    mutual = db.execute(
        """
        SELECT COUNT(DISTINCT r.user_id) AS n FROM review_values rv
        JOIN reviews r ON r.id = rv.review_id
        JOIN plans p ON p.id = r.plan_id
        WHERE p.space_id = ? AND rv.shared = 1 AND r.status = 'submitted' AND r.plan_id IN (
            SELECT r2.plan_id FROM review_values rv2
            JOIN reviews r2 ON r2.id = rv2.review_id
            JOIN plans p2 ON p2.id = r2.plan_id
            WHERE p2.space_id = ? AND rv2.shared = 1 AND r2.status = 'submitted'
            GROUP BY r2.plan_id HAVING COUNT(DISTINCT r2.user_id) >= 2
        )
        """,
        (space_id, space_id),
    ).fetchone()["n"]
    agreement = db.execute(
        "SELECT 1 FROM plan_events WHERE space_id = ? AND type = 'plan_agreed' LIMIT 1", (space_id,)
    ).fetchone()
    ready = db.execute(
        "SELECT 1 FROM plan_events WHERE space_id = ? AND type = 'plan_ready' LIMIT 1", (space_id,)
    ).fetchone()
    checks = {
        "first_plan": plans_count >= 1,
        "first_agreement": agreement is not None,
        "first_ready": ready is not None,
        "first_experience": ended_count >= 1,
        "first_diary_share": snapshot_count >= 1,
        "first_shared_review": shared_review_count >= 1,
        "mutual_share": mutual >= 2,
        "three_experiences": ended_count >= 3,
        "five_moments": snapshot_count >= 5,
    }
    for code, condition in checks.items():
        if condition and _award(db, space_id, code):
            newly.append(code)
    return newly
