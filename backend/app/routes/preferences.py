from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..crypto import Cipher
from ..deps import get_cipher, get_current_user, get_db
from ..library import get_visible_topic, visible_topic_rows
from ..matching import CHOICE_LABELS, CHOICES, compute_matches
from ..services import jloads
from ..utc import now_iso

router = APIRouter(tags=["preferences"])


class ChoiceBody(BaseModel):
    choice: str


class RevisitBody(BaseModel):
    marked: bool


def _own_choices(
    db: sqlite3.Connection, cipher: Cipher, user_id: int, space_id: int
) -> dict[str, dict]:
    result: dict[str, dict] = {}
    for row in db.execute(
        "SELECT topic_id, choice_enc, updated_at FROM preferences WHERE user_id = ? AND space_id = ?",
        (user_id, space_id),
    ).fetchall():
        result[row["topic_id"]] = {
            "choice": cipher.decrypt_text(row["choice_enc"]),
            "updated_at": row["updated_at"],
        }
    return result


@router.get("/preferences/me")
def my_preferences(
    user: sqlite3.Row = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
    cipher: Cipher = Depends(get_cipher),
) -> dict:
    choices = _own_choices(db, cipher, user["id"], user["space_id"])
    items = [
        {
            "topic_id": tid,
            "choice": info["choice"],
            "choice_label": CHOICE_LABELS[info["choice"]],
            "updated_at": info["updated_at"],
        }
        for tid, info in choices.items()
    ]
    return {"items": items, "choices": CHOICE_LABELS}


@router.put("/preferences/{topic_id}")
def set_preference(
    topic_id: str,
    body: ChoiceBody,
    user: sqlite3.Row = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
    cipher: Cipher = Depends(get_cipher),
) -> dict:
    if body.choice not in CHOICES:
        raise HTTPException(status_code=422, detail="选择只能是 感兴趣 / 可以了解 / 暂不考虑 / 明确拒绝")
    topic = get_visible_topic(db, user["space_id"], topic_id)
    if topic is None:
        raise HTTPException(status_code=404, detail="主题不存在")
    ts = now_iso()
    existing = db.execute(
        "SELECT choice_enc FROM preferences WHERE space_id = ? AND user_id = ? AND topic_id = ?",
        (user["space_id"], user["id"], topic_id),
    ).fetchone()
    old_choice = cipher.decrypt_text(existing["choice_enc"]) if existing else None
    if old_choice == body.choice:
        return {"topic_id": topic_id, "choice": body.choice, "choice_label": CHOICE_LABELS[body.choice], "updated_at": ts}
    enc = cipher.encrypt_text(body.choice)
    db.execute(
        """
        INSERT INTO preferences(space_id, user_id, topic_id, choice_enc, updated_at) VALUES (?,?,?,?,?)
        ON CONFLICT(space_id, user_id, topic_id) DO UPDATE SET choice_enc = excluded.choice_enc, updated_at = excluded.updated_at
        """,
        (user["space_id"], user["id"], topic_id, enc, ts),
    )
    db.execute(
        "INSERT INTO preference_history(space_id, user_id, topic_id, choice_enc, changed_at) VALUES (?,?,?,?,?)",
        (user["space_id"], user["id"], topic_id, enc, ts),
    )
    db.commit()
    return {
        "topic_id": topic_id,
        "choice": body.choice,
        "choice_label": CHOICE_LABELS[body.choice],
        "updated_at": ts,
        "previous": old_choice,
    }


@router.get("/preferences/history")
def preference_history(
    user: sqlite3.Row = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
    cipher: Cipher = Depends(get_cipher),
) -> dict:
    """Only the current user's own history; never a partner's choices or timestamps."""
    rows = db.execute(
        """
        SELECT h.topic_id, h.choice_enc, h.changed_at, t.title, t.category
        FROM preference_history h JOIN topics t ON t.id = h.topic_id
        WHERE h.user_id = ? AND h.space_id = ? ORDER BY h.changed_at DESC, h.id DESC
        """,
        (user["id"], user["space_id"]),
    ).fetchall()
    grouped: dict[str, dict] = {}
    for row in rows:
        entry = grouped.setdefault(
            row["topic_id"],
            {"topic_id": row["topic_id"], "title": row["title"], "category": row["category"], "changes": []},
        )
        entry["changes"].append(
            {
                "choice": cipher.decrypt_text(row["choice_enc"]),
                "choice_label": CHOICE_LABELS[cipher.decrypt_text(row["choice_enc"])],
                "changed_at": row["changed_at"],
            }
        )
    return {"items": list(grouped.values())}


@router.get("/matches")
def matches(
    user: sqlite3.Row = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
    cipher: Cipher = Depends(get_cipher),
) -> dict:
    partner_count = db.execute(
        "SELECT COUNT(*) AS n FROM space_memberships WHERE space_id = ? AND left_at IS NULL AND user_id != ?",
        (user["space_id"], user["id"]),
    ).fetchone()["n"]
    items = compute_matches(db, cipher, user["space_id"])
    return {
        "items": items,
        "partner_present": partner_count > 0,
        "note": "这里只显示双方已匹配的主题，不显示任何一方的单项选择。未匹配、未作答或暂不考虑的选择保持私密；任一方明确拒绝的主题永远不会出现。",
    }


@router.get("/exploration-map")
def exploration_map(
    user: sqlite3.Row = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
    cipher: Cipher = Depends(get_cipher),
) -> dict:
    uid = user["id"]
    prefs = _own_choices(db, cipher, uid, user["space_id"])
    completed = {
        r["lesson_id"]
        for r in db.execute(
            "SELECT lesson_id FROM lesson_progress WHERE user_id = ? AND status = 'completed'", (uid,)
        ).fetchall()
    }
    lesson_titles = {r["id"]: r["title"] for r in db.execute("SELECT id, title FROM lessons WHERE deleted_at IS NULL").fetchall()}
    ended_topics = {
        r["topic_id"]
        for r in db.execute(
            """
            SELECT DISTINCT p.topic_id FROM plans p
            JOIN plan_participants pp ON pp.plan_id = p.id AND pp.left_at IS NULL
            WHERE p.space_id = ? AND pp.user_id = ? AND p.lifecycle = 'ended' AND p.topic_id IS NOT NULL
            """,
            (user["space_id"], uid),
        ).fetchall()
    }
    manual_revisit = {
        r["topic_id"]
        for r in db.execute(
            "SELECT topic_id FROM revisit_marks WHERE user_id = ? AND space_id = ?",
            (uid, user["space_id"]),
        ).fetchall()
    }
    # Own unshared review data may inform one's own map; nothing here is shown to the partner.
    review_revisit: set[str] = set()
    rows = db.execute(
        """
        SELECT p.topic_id, rv.value_enc FROM reviews r
        JOIN plans p ON p.id = r.plan_id
        JOIN review_values rv ON rv.review_id = r.id
        WHERE r.user_id = ? AND rv.field_key = 'will_again' AND p.topic_id IS NOT NULL AND p.lifecycle = 'ended'
        """,
        (uid,),
    ).fetchall()
    for row in rows:
        try:
            value = cipher.decrypt_json(row["value_enc"])
        except ValueError:
            continue
        if isinstance(value, (int, float)) and value >= 4:
            review_revisit.add(row["topic_id"])
    revisit = manual_revisit | review_revisit

    items = []
    for topic in visible_topic_rows(db, user["space_id"]):
        statuses: list[str] = []
        learned = [lid for lid in jloads(topic["lesson_ids"]) if lid in completed]
        if learned:
            statuses.append("learned")
        choice = prefs.get(topic["id"], {}).get("choice")
        if choice == "interested":
            statuses.append("interested")
        if topic["id"] in ended_topics:
            statuses.append("experienced")
        if topic["id"] in revisit and (topic["id"] in ended_topics or choice == "interested" or learned):
            statuses.append("revisit")
        if statuses:
            items.append(
                {
                    "topic_id": topic["id"],
                    "title": topic["title"],
                    "category": topic["category"],
                    "statuses": statuses,
                    "my_choice": choice,
                    "learned_lessons": [lesson_titles.get(lid, lid) for lid in learned],
                    "revisit_marked": topic["id"] in manual_revisit,
                }
            )
    return {
        "items": items,
        "status_labels": {
            "learned": "已了解",
            "interested": "感兴趣",
            "experienced": "已体验",
            "revisit": "希望重温",
        },
        "note": "地图只属于你本人。已了解来自你完成的课程，已体验来自共同结束的计划，感兴趣来自你自己的选择，希望重温可手动标记或来自你本人的复盘意愿。",
    }


@router.put("/map/revisit/{topic_id}")
def set_revisit(
    topic_id: str,
    body: RevisitBody,
    user: sqlite3.Row = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    topic = get_visible_topic(db, user["space_id"], topic_id)
    if topic is None:
        raise HTTPException(status_code=404, detail="主题不存在")
    if body.marked:
        db.execute(
            "INSERT OR IGNORE INTO revisit_marks(space_id, user_id, topic_id, created_at) VALUES (?,?,?,?)",
            (user["space_id"], user["id"], topic_id, now_iso()),
        )
    else:
        db.execute(
            "DELETE FROM revisit_marks WHERE space_id = ? AND user_id = ? AND topic_id = ?",
            (user["space_id"], user["id"], topic_id),
        )
    db.commit()
    return {"topic_id": topic_id, "marked": body.marked}
