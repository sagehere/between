from __future__ import annotations

import sqlite3

from .services import jloads


def visible_topic_rows(db: sqlite3.Connection, space_id: int) -> list[sqlite3.Row]:
    return list(
        db.execute(
            """
            SELECT t.* FROM topics t
            LEFT JOIN space_content_hides h
              ON h.space_id = ? AND h.kind = 'topic' AND h.item_id = t.id
            WHERE t.is_published = 1 AND t.archived_at IS NULL
              AND (t.space_id IS NULL OR t.space_id = ?)
              AND h.item_id IS NULL
            ORDER BY t.sort_order, t.id
            """,
            (space_id, space_id),
        ).fetchall()
    )


def visible_creative_rows(db: sqlite3.Connection, space_id: int) -> list[sqlite3.Row]:
    return list(
        db.execute(
            """
            SELECT c.* FROM creatives c
            LEFT JOIN space_content_hides h
              ON h.space_id = ? AND h.kind = 'creative' AND h.item_id = c.id
            WHERE c.is_published = 1 AND c.archived_at IS NULL
              AND (c.space_id IS NULL OR c.space_id = ?)
              AND h.item_id IS NULL
            ORDER BY c.sort_order, c.id
            """,
            (space_id, space_id),
        ).fetchall()
    )


def get_visible_topic(
    db: sqlite3.Connection, space_id: int, topic_id: str
) -> sqlite3.Row | None:
    return db.execute(
        """
        SELECT t.* FROM topics t
        LEFT JOIN space_content_hides h
          ON h.space_id = ? AND h.kind = 'topic' AND h.item_id = t.id
        WHERE t.id = ? AND t.is_published = 1 AND t.archived_at IS NULL
          AND (t.space_id IS NULL OR t.space_id = ?) AND h.item_id IS NULL
        """,
        (space_id, topic_id, space_id),
    ).fetchone()


def get_visible_creative(
    db: sqlite3.Connection, space_id: int, creative_id: str
) -> sqlite3.Row | None:
    return db.execute(
        """
        SELECT c.* FROM creatives c
        LEFT JOIN space_content_hides h
          ON h.space_id = ? AND h.kind = 'creative' AND h.item_id = c.id
        WHERE c.id = ? AND c.is_published = 1 AND c.archived_at IS NULL
          AND (c.space_id IS NULL OR c.space_id = ?) AND h.item_id IS NULL
        """,
        (space_id, creative_id, space_id),
    ).fetchone()


def topic_ids_for_creative(row: sqlite3.Row) -> list[str]:
    return [str(value) for value in jloads(row["topic_ids"], [])]
