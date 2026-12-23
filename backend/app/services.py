from __future__ import annotations

import json
import sqlite3
import uuid
from typing import Any

from .crypto import Cipher
from .utc import now_iso

ROLE_LABELS = {"lead": "主导方", "follow": "配合方", "co": "共同策划"}
VALID_ROLE_COMBOS = {frozenset({"lead", "follow"}), frozenset({"co"})}

STATE_LABELS = {
    "negotiating": "等待双方确认",
    "agreed": "计划已商定",
    "ready": "双方当前愿意开始",
    "in_progress": "正在探索",
    "paused": "计划已暂停",
    "ended": "已结束",
    "cancelled": "已取消",
}


def jloads(value: str | None, fallback: Any = None) -> Any:
    if not value:
        return fallback if fallback is not None else []
    try:
        return json.loads(value)
    except (ValueError, TypeError):
        return fallback if fallback is not None else []


def serialize_topic(row: sqlite3.Row, include_lesson_detail: bool = False) -> dict:
    return {
        "id": row["id"],
        "title": row["title"],
        "category": row["category"],
        "intro": row["intro"],
        "caution": row["caution"],
        "discussion": row["discussion"],
        "lesson_ids": jloads(row["lesson_ids"]),
        "is_published": bool(row["is_published"]),
        "is_builtin": bool(row["is_builtin"]),
        "ai_assisted": bool(row["ai_assisted"]),
        "sort_order": row["sort_order"],
    }


def serialize_lesson(row: sqlite3.Row, include_content: bool = False) -> dict:
    data = {
        "id": row["id"],
        "title": row["title"],
        "category": row["category"],
        "summary": row["summary"],
        "is_safety": bool(row["is_safety"]),
        "safety_reviewed": bool(row["safety_reviewed"]),
        "reviewed_by": row["reviewed_by"],
        "reviewed_at": row["reviewed_at"],
        "level": row["level"],
        "duration_min": row["duration_min"],
        "is_published": bool(row["is_published"]),
        "is_builtin": bool(row["is_builtin"]),
        "ai_assisted": bool(row["ai_assisted"]),
        "sort_order": row["sort_order"],
    }
    if include_content:
        data.update(
            {
                "content": row["content"],
                "discussion_prompt": row["discussion_prompt"],
                "safety_note": row["safety_note"],
                "sources": jloads(row["sources"]),
            }
        )
    return data


def serialize_creative(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "title": row["title"],
        "description": row["description"],
        "topic_ids": jloads(row["topic_ids"]),
        "category": row["category"],
        "intensity": row["intensity"],
        "caution": row["caution"],
        "tags": jloads(row["tags"]),
        "is_published": bool(row["is_published"]),
        "is_builtin": bool(row["is_builtin"]),
        "ai_assisted": bool(row["ai_assisted"]),
        "sort_order": row["sort_order"],
    }


def serialize_template(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "name": row["name"],
        "description": row["description"],
        "items": jloads(row["items"]),
        "is_published": bool(row["is_published"]),
        "is_builtin": bool(row["is_builtin"]),
        "sort_order": row["sort_order"],
    }


def members_of(db: sqlite3.Connection, space_id: int) -> list[sqlite3.Row]:
    return list(
        db.execute(
            "SELECT id, space_id, username, display_name, is_admin, created_at "
            "FROM users WHERE space_id = ? ORDER BY id",
            (space_id,),
        ).fetchall()
    )


def member_ids(db: sqlite3.Connection, space_id: int) -> list[int]:
    return [row["id"] for row in members_of(db, space_id)]


def get_roles(db: sqlite3.Connection, plan_id: str) -> dict[int, str]:
    return {
        row["user_id"]: row["role"]
        for row in db.execute("SELECT user_id, role FROM plan_roles WHERE plan_id = ?", (plan_id,)).fetchall()
    }


def get_current_confirmations(db: sqlite3.Connection, plan_id: str, version: int) -> dict[int, set[int]]:
    rounds: dict[int, set[int]] = {1: set(), 2: set()}
    for row in db.execute(
        "SELECT user_id, round FROM plan_confirmations WHERE plan_id = ? AND version = ?", (plan_id, version)
    ).fetchall():
        rounds.setdefault(row["round"], set()).add(row["user_id"])
    return rounds


def plan_state(db: sqlite3.Connection, plan: sqlite3.Row | dict) -> str:
    lifecycle = plan["lifecycle"]
    if lifecycle == "cancelled":
        return "cancelled"
    if lifecycle == "ended":
        return "ended"
    if lifecycle == "paused":
        return "paused"
    if plan["started_at"]:
        return "in_progress"
    rounds = get_current_confirmations(db, plan["id"], plan["version"])
    ids = {row["id"] for row in members_of(db, plan["space_id"])}
    if len(ids) == 2 and ids.issubset(rounds[2]):
        return "ready"
    if len(ids) == 2 and ids.issubset(rounds[1]):
        return "agreed"
    return "negotiating"


def role_combo_valid(roles: dict[int, str], ids: list[int]) -> bool:
    if set(roles.keys()) != set(ids) or len(ids) != 2:
        return False
    values = [roles[i] for i in ids]
    if any(v not in ROLE_LABELS for v in values):
        return False
    if values.count("co") == 2:
        return True
    return set(values) == {"lead", "follow"}


def plan_snapshot(db: sqlite3.Connection, cipher: Cipher, plan: sqlite3.Row | dict) -> dict:
    return {
        "title": cipher.decrypt_text(plan["title_enc"]),
        "description": cipher.decrypt_text(plan["description_enc"]),
        "boundaries": cipher.decrypt_text(plan["boundaries_enc"]),
        "checklist": cipher.decrypt_json(plan["checklist_enc"]),
        "activities": cipher.decrypt_json(plan["activities_enc"]),
        "topic_id": plan["topic_id"],
        "scheduled_at": plan["scheduled_at"],
        "roles": {str(uid): role for uid, role in get_roles(db, plan["id"]).items()},
        "version": plan["version"],
    }


def compute_change_flags(old: dict | None, new: dict) -> list[str]:
    if old is None:
        return ["created"]
    flags: list[str] = []
    if old.get("roles") != new.get("roles"):
        flags.append("roles")
    if any(old.get(k) != new.get(k) for k in ("title", "description", "topic_id", "scheduled_at", "activities")):
        flags.append("content")
    if old.get("boundaries") != new.get("boundaries"):
        flags.append("boundaries")
    if old.get("checklist") != new.get("checklist"):
        flags.append("checklist")
    return flags


def record_plan_event(
    db: sqlite3.Connection,
    plan: sqlite3.Row | dict,
    event_type: str,
    actor_id: int | None = None,
    meta: dict | None = None,
) -> None:
    db.execute(
        "INSERT INTO plan_events(plan_id, space_id, actor_id, type, version, created_at, meta) "
        "VALUES (?,?,?,?,?,?,?)",
        (
            plan["id"],
            plan["space_id"],
            actor_id,
            event_type,
            plan["version"],
            now_iso(),
            json.dumps(meta or {}, ensure_ascii=False),
        ),
    )


def new_plan_id() -> str:
    return "p_" + uuid.uuid4().hex[:12]


def serialize_plan_brief(db: sqlite3.Connection, cipher: Cipher, plan: sqlite3.Row, user_id: int) -> dict:
    members = members_of(db, plan["space_id"])
    ids = [m["id"] for m in members]
    state = plan_state(db, plan)
    rounds = get_current_confirmations(db, plan["id"], plan["version"])
    roles = get_roles(db, plan["id"])
    names = {m["id"]: m["display_name"] for m in members}
    review_row = db.execute(
        "SELECT status FROM reviews WHERE plan_id = ? AND user_id = ?", (plan["id"], user_id)
    ).fetchone()
    data = {
        "id": plan["id"],
        "title": cipher.decrypt_text(plan["title_enc"]),
        "description": cipher.decrypt_text(plan["description_enc"])[:240],
        "topic_id": plan["topic_id"],
        "scheduled_at": plan["scheduled_at"],
        "version": plan["version"],
        "state": state,
        "state_label": ("等待双方重新确认" if plan["version"] > 1 else STATE_LABELS["negotiating"])
        if state == "negotiating"
        else STATE_LABELS[state],
        "lifecycle": plan["lifecycle"],
        "started_at": plan["started_at"],
        "ended_at": plan["ended_at"],
        "paused_at": plan["paused_at"],
        "cancelled_at": plan["cancelled_at"],
        "created_at": plan["created_at"],
        "updated_at": plan["updated_at"],
        "created_by": plan["created_by"],
        "participants": [
            {"id": m["id"], "display_name": m["display_name"], "role": roles.get(m["id"]), "role_label": ROLE_LABELS.get(roles.get(m["id"], ""), "")}
            for m in members
        ],
        "my_role": roles.get(user_id),
        "my_role_label": ROLE_LABELS.get(roles.get(user_id, ""), ""),
        "my_confirmations": {"agree": user_id in rounds[1], "ready": user_id in rounds[2]},
        "partner_confirmations": {
            "agree": any(uid in rounds[1] for uid in ids if uid != user_id),
            "ready": any(uid in rounds[2] for uid in ids if uid != user_id),
        },
        "confirmations": {"agree": sorted(rounds[1]), "ready": sorted(rounds[2])},
        "my_review_status": review_row["status"] if review_row else None,
        "my_review_submitted": bool(review_row and review_row["status"] == "submitted"),
    }
    return data


def serialize_plan_detail(db: sqlite3.Connection, cipher: Cipher, plan: sqlite3.Row, user_id: int) -> dict:
    data = serialize_plan_brief(db, cipher, plan, user_id)
    snap = plan_snapshot(db, cipher, plan)
    data.update(
        {
            "title": snap["title"],
            "description": snap["description"],
            "boundaries": snap["boundaries"],
            "checklist": snap["checklist"],
            "activities": snap["activities"],
        }
    )
    # Version history: change flags and version numbers only.
    history = []
    for row in db.execute(
        "SELECT version, change_flags, created_at, created_by FROM plan_versions WHERE plan_id = ? ORDER BY version",
        (plan["id"],),
    ).fetchall():
        history.append(
            {
                "version": row["version"],
                "change_flags": jloads(row["change_flags"]),
                "created_at": row["created_at"],
                "created_by": row["created_by"],
            }
        )
    data["history"] = history
    data["events"] = [
        {
            "type": r["type"],
            "version": r["version"],
            "actor_id": r["actor_id"],
            "created_at": r["created_at"],
            "meta": jloads(r["meta"], {}),
        }
        for r in db.execute(
            "SELECT type, version, actor_id, created_at, meta FROM plan_events WHERE plan_id = ? ORDER BY id",
            (plan["id"],),
        ).fetchall()
    ]
    # Permissions and available actions for this viewer, so the UI can follow
    # server-enforced rules without guessing.
    state = data["state"]
    member_count = len(members_of(db, plan["space_id"]))
    data["can"] = {
        "edit": plan["lifecycle"] in ("active", "paused") and not plan["started_at"],
        "confirm_agree": plan["lifecycle"] == "active" and not plan["started_at"] and user_id not in get_current_confirmations(db, plan["id"], plan["version"])[1],
        "confirm_ready": state == "agreed" and user_id not in get_current_confirmations(db, plan["id"], plan["version"])[2],
        "withdraw_agree": plan["lifecycle"] == "active" and not plan["started_at"] and user_id in get_current_confirmations(db, plan["id"], plan["version"])[1],
        "withdraw_ready": plan["lifecycle"] == "active" and not plan["started_at"] and user_id in get_current_confirmations(db, plan["id"], plan["version"])[2],
        "start": state == "ready",
        "pause": plan["lifecycle"] == "active",
        "resume": plan["lifecycle"] == "paused",
        "cancel": plan["lifecycle"] in ("active", "paused"),
        "end": state == "in_progress",
        "review": plan["lifecycle"] == "ended",
        "complete_members": member_count == 2,
    }
    return data
