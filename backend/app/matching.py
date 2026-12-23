from __future__ import annotations

import json
import sqlite3

from .crypto import Cipher

CHOICES = ("interested", "curious", "not_now", "refuse")
CHOICE_LABELS = {
    "interested": "感兴趣",
    "curious": "可以了解",
    "not_now": "暂不考虑",
    "refuse": "明确拒绝",
}


def get_choice_map(db: sqlite3.Connection, cipher: Cipher, space_id: int) -> dict[int, dict[str, str]]:
    """Decrypt preferences for matching inside the server only."""
    rows = db.execute(
        """
        SELECT p.user_id, p.topic_id, p.choice_enc
        FROM preferences p JOIN users u ON u.id = p.user_id
        WHERE u.space_id = ?
        """,
        (space_id,),
    ).fetchall()
    result: dict[int, dict[str, str]] = {}
    for row in rows:
        result.setdefault(row["user_id"], {})[row["topic_id"]] = cipher.decrypt_text(row["choice_enc"])
    return result


def compute_matches(
    db: sqlite3.Connection, cipher: Cipher, space_id: int, include_private_hint: bool = False
) -> list[dict]:
    """Return the shared-space recommendation list.

    Rules from the plan:
    - either partner explicitly refuses -> never recommended;
    - unanswered or "not now" -> not recommended;
    - both interested -> creative cards for the theme;
    - both curious, or one curious + one interested -> lessons and discussion only;
    - the output never contains either person's raw choice.
    """
    members = [
        row["id"]
        for row in db.execute("SELECT id FROM users WHERE space_id = ? ORDER BY id", (space_id,)).fetchall()
    ]
    if len(members) < 2:
        return []
    choice_maps = get_choice_map(db, cipher, space_id)
    first = choice_maps.get(members[0], {})
    second = choice_maps.get(members[1], {})
    refused = {tid for choices in (first, second) for tid, choice in choices.items() if choice == "refuse"}

    topics = db.execute(
        "SELECT * FROM topics WHERE is_published = 1 ORDER BY sort_order, id"
    ).fetchall()
    lessons_by_id = {
        row["id"]: row
        for row in db.execute("SELECT * FROM lessons WHERE is_published = 1").fetchall()
    }
    creatives = db.execute(
        "SELECT * FROM creatives WHERE is_published = 1 ORDER BY sort_order, id"
    ).fetchall()

    matches: list[dict] = []
    for topic in topics:
        a = first.get(topic["id"])
        b = second.get(topic["id"])
        if a not in CHOICES or b not in CHOICES:
            continue
        if a == "refuse" or b == "refuse":
            continue
        if a == "not_now" or b == "not_now":
            continue
        if a == "interested" and b == "interested":
            level = "creative"
        elif a in ("interested", "curious") and b in ("interested", "curious"):
            level = "learn"
        else:
            continue

        lesson_ids = json.loads(topic["lesson_ids"] or "[]")
        linked_lessons = [
            {
                "id": lid,
                "title": lessons_by_id[lid]["title"],
                "category": lessons_by_id[lid]["category"],
                "summary": lessons_by_id[lid]["summary"],
                "duration_min": lessons_by_id[lid]["duration_min"],
                "level": lessons_by_id[lid]["level"],
            }
            for lid in lesson_ids
            if lid in lessons_by_id
        ]
        item: dict = {
            "topic": {
                "id": topic["id"],
                "title": topic["title"],
                "category": topic["category"],
                "intro": topic["intro"],
                "caution": topic["caution"],
            },
            "level": level,
            "level_label": "可以一起探索创意" if level == "creative" else "可以一起了解与讨论",
            "discussion": topic["discussion"],
            "lessons": linked_lessons,
        }
        if level == "creative":
            item["creatives"] = []
            for creative in creatives:
                linked = json.loads(creative["topic_ids"] or "[]")
                if topic["id"] in linked and refused.isdisjoint(linked):
                    item["creatives"].append(
                        {
                            "id": creative["id"],
                            "title": creative["title"],
                            "description": creative["description"],
                            "category": creative["category"],
                            "intensity": creative["intensity"],
                            "caution": creative["caution"],
                            "tags": json.loads(creative["tags"] or "[]"),
                        }
                    )
            item["note"] = "看到创意不代表同意实践。把感兴趣的内容加入计划后，仍需双方单独确认。"
        else:
            # Deliberately no creative suggestions at this level.
            item["note"] = "你们可以一起学习入门课程、聊聊这个话题。双方都改为「感兴趣」后，才会推荐相关创意。"
        matches.append(item)
    return matches
