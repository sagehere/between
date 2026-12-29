from __future__ import annotations

import json
import sqlite3
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..badges import evaluate_badges
from ..crypto import Cipher
from ..deps import get_cipher, get_current_user, get_db
from ..library import get_visible_creative, get_visible_topic
from ..push_service import notify_plan
from ..services import (
    ROLE_LABELS,
    STATE_LABELS,
    active_participant_ids,
    active_participants,
    compute_change_flags,
    get_current_confirmations,
    get_roles,
    jloads,
    members_of,
    new_plan_id,
    plan_snapshot,
    plan_state,
    record_plan_event,
    role_combo_valid,
    serialize_plan_brief,
    serialize_plan_detail,
    serialize_template,
    participant_joined_version,
)
from ..utc import normalize_optional_iso, now_iso, parse_dt

router = APIRouter(prefix="/plans", tags=["plans"])


class PlanActivity(BaseModel):
    creative_id: str | None = None
    title: str = ""


class PlanBody(BaseModel):
    title: str
    description: str = ""
    topic_id: str | None = None
    scheduled_at: str | None = None
    activities: list[PlanActivity] = Field(default_factory=list)
    boundaries: str = ""
    checklist: list[str] = Field(default_factory=list)
    roles: dict[str, str] = Field(default_factory=dict)
    participant_ids: list[int] | None = None


class PlanUpdate(PlanBody):
    version: int = Field(ge=1)


class ConfirmBody(BaseModel):
    version: int = Field(ge=1)
    round: int


class ReviewField(BaseModel):
    key: str
    value: object
    shared: bool = False


class ReviewSubmission(BaseModel):
    version: str


class ReviewBody(BaseModel):
    version: str | None = None
    template_id: str
    fields: list[ReviewField] = Field(default_factory=list)


def _get_plan(db: sqlite3.Connection, user: sqlite3.Row, plan_id: str) -> sqlite3.Row:
    plan = db.execute(
        """
        SELECT p.* FROM plans p
        JOIN plan_participants pp ON pp.plan_id = p.id
        WHERE p.id = ? AND p.space_id = ? AND pp.user_id = ? AND pp.left_at IS NULL
        """,
        (plan_id, user["space_id"], user["id"]),
    ).fetchone()
    if plan is None:
        raise HTTPException(status_code=404, detail="计划不存在")
    return plan


def _select_participants(
    db: sqlite3.Connection,
    user: sqlite3.Row,
    requested: list[int] | None,
    *,
    default_ids: list[int] | None = None,
) -> list[sqlite3.Row]:
    members = {m["id"]: m for m in members_of(db, user["space_id"])}
    if requested is None:
        ids = default_ids if default_ids is not None else (
            [user["id"]] + [mid for mid in members if mid != user["id"]]
        )
    else:
        ids = requested
    if len(ids) < 2:
        raise HTTPException(status_code=409, detail="计划至少需要两名当前成员参与")
    if len(set(ids)) != len(ids) or any(mid not in members for mid in ids):
        raise HTTPException(status_code=422, detail="计划参与者必须是当前空间的成员")
    if user["id"] not in ids:
        raise HTTPException(status_code=422, detail="计划创建者或修改人必须在参与者中")
    return [members[mid] for mid in ids]


def _parse_roles(raw_roles: dict[str, str], ids: list[int]) -> dict[int, str]:
    roles: dict[int, str] = {}
    for key, value in (raw_roles or {}).items():
        try:
            uid = int(key)
        except (TypeError, ValueError):
            raise HTTPException(status_code=422, detail="角色归属的用户不正确")
        roles[uid] = value
    if not role_combo_valid(roles, ids):
        raise HTTPException(
            status_code=422,
            detail="每份计划需为所有参与者选择角色：一人主导且其余配合，或全部共同策划",
        )
    return roles


def _validate_plan_body(
    db: sqlite3.Connection, body: PlanBody, members: list[sqlite3.Row], space_id: int, previous: dict | None = None
) -> dict:
    title = (body.title or "").strip()
    if not title or len(title) > 100:
        raise HTTPException(status_code=422, detail="计划标题需为 1–100 个字符")
    description = (body.description or "").strip()
    if len(description) > 3000:
        raise HTTPException(status_code=422, detail="计划说明过长")
    boundaries = (body.boundaries or "").strip()
    if len(boundaries) > 6000:
        raise HTTPException(status_code=422, detail="边界说明过长")
    checklist = []
    for item in body.checklist:
        s = str(item).strip()
        if s:
            if len(s) > 200:
                raise HTTPException(status_code=422, detail="准备清单条目过长")
            checklist.append(s)
    if len(checklist) > 30:
        raise HTTPException(status_code=422, detail="准备清单最多 30 项")
    topic_id = body.topic_id or None
    if topic_id is not None and (not previous or previous["topic_id"] != topic_id):
        row = get_visible_topic(db, space_id, topic_id)
        if row is None:
            raise HTTPException(status_code=422, detail="所选主题不存在或已隐藏")
    try:
        scheduled_at = normalize_optional_iso(body.scheduled_at)
    except ValueError:
        raise HTTPException(status_code=422, detail="计划时间格式不正确")
    activities = []
    seen_creative = set()
    seen_title = set()
    if len(body.activities) > 30:
        raise HTTPException(status_code=422, detail="活动最多 30 项")
    for act in body.activities:
        cid = (act.creative_id or "").strip() or None
        title_text = (act.title or "").strip()
        if cid:
            row = get_visible_creative(db, space_id, cid)
            if row is None and previous:
                row = next((a for a in previous["activities"] if a.get("creative_id") == cid), None)
            if row is None:
                raise HTTPException(status_code=422, detail="所选创意不存在或已隐藏")
            if cid in seen_creative:
                continue
            seen_creative.add(cid)
            title_text = row["title"]
            activities.append({"creative_id": cid, "title": title_text})
        else:
            if not title_text or title_text in seen_title:
                continue
            if len(title_text) > 100:
                raise HTTPException(status_code=422, detail="活动名称过长")
            seen_title.add(title_text)
            activities.append({"title": title_text})
    ids = [m["id"] for m in members]
    roles = _parse_roles(body.roles, ids)
    return {
        "title": title,
        "description": description,
        "boundaries": boundaries,
        "checklist": checklist,
        "activities": activities,
        "topic_id": topic_id,
        "scheduled_at": scheduled_at,
        "roles": roles,
        "participant_ids": [m["id"] for m in members],
    }


def _write_plan_fields(db: sqlite3.Connection, cipher: Cipher, plan_id: str, data: dict) -> None:
    db.execute(
        """
        UPDATE plans SET title_enc=?, description_enc=?, boundaries_enc=?, checklist_enc=?, activities_enc=?,
            topic_id=?, scheduled_at=?, updated_at=? WHERE id=?
        """,
        (
            cipher.encrypt_text(data["title"]),
            cipher.encrypt_text(data["description"]),
            cipher.encrypt_text(data["boundaries"]),
            cipher.encrypt_json(data["checklist"]),
            cipher.encrypt_json(data["activities"]),
            data["topic_id"],
            data["scheduled_at"],
            now_iso(),
            plan_id,
        ),
    )
    db.execute("DELETE FROM plan_roles WHERE plan_id = ?", (plan_id,))
    for uid, role in data["roles"].items():
        db.execute("INSERT INTO plan_roles(plan_id, user_id, role) VALUES (?,?,?)", (plan_id, uid, role))


@router.get("")
def list_plans(
    user: sqlite3.Row = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
    cipher: Cipher = Depends(get_cipher),
) -> dict:
    rows = db.execute(
        """
        SELECT p.* FROM plans p JOIN plan_participants pp ON pp.plan_id = p.id
        WHERE p.space_id = ? AND pp.user_id = ? AND pp.left_at IS NULL
        """,
        (user["space_id"], user["id"]),
    ).fetchall()
    items = [serialize_plan_brief(db, cipher, row, user["id"]) for row in rows]
    order = {"ready": 0, "in_progress": 0, "agreed": 1, "negotiating": 2, "paused": 3, "ended": 4, "cancelled": 5}

    def sort_key(item: dict):
        return (
            order.get(item["state"], 9),
            item["scheduled_at"] or "9999",
            item["created_at"],
        )

    items.sort(key=sort_key)
    return {"items": items, "member_count": len(members_of(db, user["space_id"]))}


@router.post("")
def create_plan(
    body: PlanBody,
    user: sqlite3.Row = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
    cipher: Cipher = Depends(get_cipher),
) -> dict:
    members = _select_participants(db, user, body.participant_ids)
    data = _validate_plan_body(db, body, members, user["space_id"])
    plan_id = new_plan_id()
    ts = now_iso()
    db.execute(
        """
        INSERT INTO plans(id, space_id, title_enc, description_enc, boundaries_enc, checklist_enc, activities_enc,
            topic_id, scheduled_at, version, lifecycle, created_by, created_at, updated_at)
        VALUES (?,?,?,?,?,?,?,?,?,1,'active',?,?,?)
        """,
        (
            plan_id, user["space_id"], cipher.encrypt_text(data["title"]), cipher.encrypt_text(data["description"]),
            cipher.encrypt_text(data["boundaries"]), cipher.encrypt_json(data["checklist"]),
            cipher.encrypt_json(data["activities"]), data["topic_id"], data["scheduled_at"], user["id"], ts, ts,
        ),
    )
    _write_plan_fields(db, cipher, plan_id, data)
    for member in members:
        db.execute(
            "INSERT INTO plan_participants(plan_id, user_id, joined_version, joined_at) VALUES (?,?,1,?)",
            (plan_id, member["id"], ts),
        )
    snapshot = {**data, "roles": {str(k): v for k, v in data["roles"].items()}, "version": 1}
    db.execute(
        "INSERT INTO plan_versions(plan_id, version, snapshot_enc, change_flags, created_at, created_by) VALUES (?,?,?,?,?,?)",
        (plan_id, 1, cipher.encrypt_json(snapshot), json.dumps(["created"]), ts, user["id"]),
    )
    plan = db.execute("SELECT * FROM plans WHERE id = ?", (plan_id,)).fetchone()
    record_plan_event(db, plan, "plan_created", user["id"])
    notify_plan(db, cipher, plan, "plan_created", "plan_action", user["id"], title=data["title"])
    evaluate_badges(db, user["space_id"])
    db.commit()
    return serialize_plan_detail(db, cipher, plan, user["id"])


@router.get("/{plan_id}")
def get_plan(
    plan_id: str,
    user: sqlite3.Row = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
    cipher: Cipher = Depends(get_cipher),
) -> dict:
    plan = _get_plan(db, user, plan_id)
    return serialize_plan_detail(db, cipher, plan, user["id"])


@router.put("/{plan_id}")
def update_plan(
    plan_id: str,
    body: PlanUpdate,
    user: sqlite3.Row = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
    cipher: Cipher = Depends(get_cipher),
) -> dict:
    db.execute("BEGIN IMMEDIATE")
    plan = _get_plan(db, user, plan_id)
    if body.version != plan["version"]:
        raise HTTPException(status_code=409, detail="计划已有新版本，本次未保存。请刷新页面核对最新内容后再修改。")
    if plan["lifecycle"] in ("ended", "cancelled"):
        raise HTTPException(status_code=409, detail="已结束或已取消的计划不能再修改")
    if plan["started_at"]:
        raise HTTPException(status_code=409, detail="计划已经开始，如需调整请先暂停")
    old_participant_ids = sorted(active_participant_ids(db, plan_id))
    members = _select_participants(
        db, user, body.participant_ids, default_ids=old_participant_ids
    )
    old_snapshot = plan_snapshot(db, cipher, plan)
    data = _validate_plan_body(db, body, members, user["space_id"], old_snapshot)
    old_roles = get_roles(db, plan_id)
    new_snapshot = {
        "title": data["title"], "description": data["description"], "boundaries": data["boundaries"],
        "checklist": data["checklist"], "activities": data["activities"], "topic_id": data["topic_id"],
        "scheduled_at": data["scheduled_at"],
        "roles": {str(k): v for k, v in data["roles"].items()},
        "participant_ids": sorted(data["participant_ids"]),
        "version": plan["version"] + 1,
    }
    if (
        old_snapshot["title"] == new_snapshot["title"]
        and old_snapshot["description"] == new_snapshot["description"]
        and old_snapshot["boundaries"] == new_snapshot["boundaries"]
        and old_snapshot["checklist"] == new_snapshot["checklist"]
        and old_snapshot["activities"] == new_snapshot["activities"]
        and old_snapshot["topic_id"] == new_snapshot["topic_id"]
        and old_snapshot["scheduled_at"] == new_snapshot["scheduled_at"]
        and old_snapshot["roles"] == new_snapshot["roles"]
        and sorted(old_snapshot.get("participant_ids", [])) == new_snapshot["participant_ids"]
    ):
        return serialize_plan_detail(db, cipher, plan, user["id"])
    flags = compute_change_flags(old_snapshot, new_snapshot)
    if sorted(old_snapshot.get("participant_ids", [])) != new_snapshot["participant_ids"]:
        flags.append("participants")
    new_version = plan["version"] + 1
    new_snapshot["version"] = new_version
    ts = now_iso()
    db.execute("UPDATE plans SET version = ?, updated_at = ? WHERE id = ?", (new_version, ts, plan_id))
    if plan["lifecycle"] == "paused":
        # A modified paused plan returns to negotiation: all confirmations for the
        # previous version are already invalid because the version changed.
        db.execute(
            "UPDATE plans SET lifecycle = 'active', paused_at = NULL, paused_by = NULL WHERE id = ?", (plan_id,)
        )
    _write_plan_fields(db, cipher, plan_id, data)
    old_set = set(old_participant_ids)
    new_set = set(data["participant_ids"])
    for uid in sorted(old_set - new_set):
        db.execute(
            "UPDATE plan_participants SET left_at = ? WHERE plan_id = ? AND user_id = ? AND left_at IS NULL",
            (ts, plan_id, uid),
        )
    for uid in sorted(new_set - old_set):
        db.execute(
            """
            INSERT INTO plan_participants(plan_id, user_id, joined_version, joined_at, left_at)
            VALUES (?,?,?,?,NULL)
            ON CONFLICT(plan_id, user_id) DO UPDATE SET
                joined_version = excluded.joined_version,
                joined_at = excluded.joined_at,
                left_at = NULL
            """,
            (plan_id, uid, new_version, ts),
        )
    db.execute(
        "INSERT INTO plan_versions(plan_id, version, snapshot_enc, change_flags, created_at, created_by) VALUES (?,?,?,?,?,?)",
        (plan_id, new_version, cipher.encrypt_json(new_snapshot), json.dumps(flags, ensure_ascii=False), ts, user["id"]),
    )
    plan = db.execute("SELECT * FROM plans WHERE id = ?", (plan_id,)).fetchone()
    record_plan_event(
        db, plan, "plan_updated", user["id"],
        {"flags": flags, "from_version": plan["version"] - 1, "to_version": new_version,
         "roles_changed": "roles" in flags},
    )
    notify_plan(db, cipher, plan, "plan_updated", "plan_action", user["id"], title=new_snapshot["title"])
    db.commit()
    return serialize_plan_detail(db, cipher, plan, user["id"])


@router.post("/{plan_id}/confirmations")
def confirm_plan(
    plan_id: str,
    body: ConfirmBody,
    user: sqlite3.Row = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
    cipher: Cipher = Depends(get_cipher),
) -> dict:
    if body.round not in (1, 2):
        raise HTTPException(status_code=422, detail="确认轮次只能是 1（商定计划）或 2（开始前再确认）")
    db.execute("BEGIN IMMEDIATE")
    plan = _get_plan(db, user, plan_id)
    if body.version != plan["version"]:
        raise HTTPException(status_code=409, detail="计划已更改，请重新查看内容后再确认")
    if plan["lifecycle"] == "paused":
        raise HTTPException(status_code=409, detail="计划已暂停，请先恢复后再确认")
    if plan["lifecycle"] != "active":
        raise HTTPException(status_code=409, detail="当前计划状态不能确认")
    if plan["started_at"]:
        raise HTTPException(status_code=409, detail="探索已经开始，当前无需再次确认")
    ids = active_participant_ids(db, plan_id)
    if len(ids) < 2 or not role_combo_valid(get_roles(db, plan_id), list(ids)):
        raise HTTPException(status_code=409, detail="参与者或角色已变动，请先编辑计划重新分配角色")
    version = plan["version"]
    rounds = get_current_confirmations(db, plan_id, version)
    if body.round == 2 and not ids.issubset(rounds[1]):
        raise HTTPException(status_code=409, detail="需要所有参与者先确认商定当前版本计划，才能进行开始前的再次确认")
    ts = now_iso()
    cur = db.execute(
        "INSERT OR IGNORE INTO plan_confirmations(plan_id, version, user_id, round, confirmed_at) VALUES (?,?,?,?,?)",
        (plan_id, version, user["id"], body.round, ts),
    )
    if cur.rowcount:
        db.execute("UPDATE plans SET updated_at = ? WHERE id = ?", (ts, plan_id))
    rounds = get_current_confirmations(db, plan_id, version)
    if ids.issubset(rounds[body.round]):
        event_type = "plan_agreed" if body.round == 1 else "plan_ready"
        exists = db.execute(
            "SELECT 1 FROM plan_events WHERE plan_id = ? AND version = ? AND type = ?",
            (plan_id, version, event_type),
        ).fetchone()
        if not exists and cur.rowcount:
            plan = db.execute("SELECT * FROM plans WHERE id = ?", (plan_id,)).fetchone()
            record_plan_event(db, plan, event_type, user["id"])
            notify_plan(
                db, cipher, plan, event_type, "plan_status", user["id"],
                title=cipher.decrypt_text(plan["title_enc"]),
            )
        evaluate_badges(db, user["space_id"])
    db.commit()
    plan = db.execute("SELECT * FROM plans WHERE id = ?", (plan_id,)).fetchone()
    return serialize_plan_detail(db, cipher, plan, user["id"])


@router.delete("/{plan_id}/confirmations/{round_no}")
def withdraw_confirmation(
    plan_id: str,
    round_no: int,
    user: sqlite3.Row = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
    cipher: Cipher = Depends(get_cipher),
) -> dict:
    if round_no not in (1, 2):
        raise HTTPException(status_code=422, detail="确认轮次只能是 1 或 2")
    db.execute("BEGIN IMMEDIATE")
    plan = _get_plan(db, user, plan_id)
    if plan["lifecycle"] != "active" or plan["started_at"]:
        raise HTTPException(status_code=409, detail="当前状态不能撤回确认；您可以直接暂停或取消计划")
    version = plan["version"]
    ts = now_iso()
    cur = db.execute(
        "DELETE FROM plan_confirmations WHERE plan_id = ? AND version = ? AND user_id = ? AND round = ?",
        (plan_id, version, user["id"], round_no),
    )
    if round_no == 1:
        # Without a valid first-round agreement, both second-round confirmations are void.
        db.execute(
            "DELETE FROM plan_confirmations WHERE plan_id = ? AND version = ? AND round = 2", (plan_id, version)
        )
    if cur.rowcount:
        record_plan_event(
            db, plan, "confirmation_withdrawn", user["id"], {"round": round_no, "version": version}
        )
        notify_plan(
            db, cipher, plan, "plan_action_changed", "plan_action", user["id"],
            title=cipher.decrypt_text(plan["title_enc"]), extra=f"withdraw-{round_no}",
        )
        db.execute("UPDATE plans SET updated_at = ? WHERE id = ?", (ts, plan_id))
    db.commit()
    plan = db.execute("SELECT * FROM plans WHERE id = ?", (plan_id,)).fetchone()
    return serialize_plan_detail(db, cipher, plan, user["id"])


@router.post("/{plan_id}/pause")
def pause_plan(
    plan_id: str,
    user: sqlite3.Row = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
    cipher: Cipher = Depends(get_cipher),
) -> dict:
    db.execute("BEGIN IMMEDIATE")
    plan = _get_plan(db, user, plan_id)
    if plan["lifecycle"] != "active":
        raise HTTPException(status_code=409, detail="只有进行中的计划可以暂停")
    ts = now_iso()
    db.execute(
        "UPDATE plans SET lifecycle = 'paused', paused_at = ?, paused_by = ?, started_at = NULL, updated_at = ? WHERE id = ?",
        (ts, user["id"], ts, plan_id),
    )
    db.execute("DELETE FROM plan_confirmations WHERE plan_id = ? AND version = ? AND round = 2", (plan_id, plan["version"]))
    plan = db.execute("SELECT * FROM plans WHERE id = ?", (plan_id,)).fetchone()
    record_plan_event(db, plan, "plan_paused", user["id"])
    notify_plan(db, cipher, plan, "plan_paused", "plan_status", user["id"], title=cipher.decrypt_text(plan["title_enc"]))
    db.commit()
    return serialize_plan_detail(db, cipher, plan, user["id"])


@router.post("/{plan_id}/resume")
def resume_plan(
    plan_id: str,
    user: sqlite3.Row = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
    cipher: Cipher = Depends(get_cipher),
) -> dict:
    db.execute("BEGIN IMMEDIATE")
    plan = _get_plan(db, user, plan_id)
    if plan["lifecycle"] != "paused":
        raise HTTPException(status_code=409, detail="只有暂停中的计划可以恢复")
    ids = active_participant_ids(db, plan_id)
    if len(ids) < 2 or not role_combo_valid(get_roles(db, plan_id), list(ids)):
        raise HTTPException(status_code=409, detail="参与者或角色已变动，请先编辑计划重新分配角色")
    ts = now_iso()
    db.execute(
        "UPDATE plans SET lifecycle = 'active', paused_at = NULL, paused_by = NULL, updated_at = ? WHERE id = ?",
        (ts, plan_id),
    )
    # Second-round confirmations were cleared on pause; both must confirm readiness again.
    db.execute("DELETE FROM plan_confirmations WHERE plan_id = ? AND version = ? AND round = 2", (plan_id, plan["version"]))
    plan = db.execute("SELECT * FROM plans WHERE id = ?", (plan_id,)).fetchone()
    record_plan_event(db, plan, "plan_resumed", user["id"])
    notify_plan(db, cipher, plan, "plan_resumed", "plan_status", user["id"], title=cipher.decrypt_text(plan["title_enc"]))
    db.commit()
    return serialize_plan_detail(db, cipher, plan, user["id"])


@router.post("/{plan_id}/cancel")
def cancel_plan(
    plan_id: str,
    user: sqlite3.Row = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
    cipher: Cipher = Depends(get_cipher),
) -> dict:
    db.execute("BEGIN IMMEDIATE")
    plan = _get_plan(db, user, plan_id)
    if plan["lifecycle"] in ("ended", "cancelled"):
        raise HTTPException(status_code=409, detail="该计划已经结束或取消")
    ts = now_iso()
    db.execute(
        "UPDATE plans SET lifecycle = 'cancelled', cancelled_at = ?, cancelled_by = ?, updated_at = ? WHERE id = ?",
        (ts, user["id"], ts, plan_id),
    )
    plan = db.execute("SELECT * FROM plans WHERE id = ?", (plan_id,)).fetchone()
    record_plan_event(db, plan, "plan_cancelled", user["id"])
    notify_plan(db, cipher, plan, "plan_cancelled", "plan_status", user["id"], title=cipher.decrypt_text(plan["title_enc"]))
    db.commit()
    return serialize_plan_detail(db, cipher, plan, user["id"])


@router.post("/{plan_id}/start")
def start_plan(
    plan_id: str,
    user: sqlite3.Row = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
    cipher: Cipher = Depends(get_cipher),
) -> dict:
    db.execute("BEGIN IMMEDIATE")
    plan = _get_plan(db, user, plan_id)
    state = plan_state(db, plan)
    if state != "ready":
        raise HTTPException(status_code=409, detail="只有所有参与者都完成开始前再次确认后，才能开始探索")
    ts = now_iso()
    db.execute("UPDATE plans SET started_at = ?, updated_at = ? WHERE id = ?", (ts, ts, plan_id))
    plan = db.execute("SELECT * FROM plans WHERE id = ?", (plan_id,)).fetchone()
    record_plan_event(db, plan, "plan_started", user["id"])
    notify_plan(db, cipher, plan, "plan_started", "plan_status", user["id"], title=cipher.decrypt_text(plan["title_enc"]))
    db.commit()
    return serialize_plan_detail(db, cipher, plan, user["id"])


@router.post("/{plan_id}/end")
def end_plan(
    plan_id: str,
    user: sqlite3.Row = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
    cipher: Cipher = Depends(get_cipher),
) -> dict:
    db.execute("BEGIN IMMEDIATE")
    plan = _get_plan(db, user, plan_id)
    state = plan_state(db, plan)
    if state != "in_progress":
        raise HTTPException(status_code=409, detail="只有已经开始探索的计划可以结束")
    ts = now_iso()
    db.execute("UPDATE plans SET lifecycle = 'ended', ended_at = ?, updated_at = ? WHERE id = ?", (ts, ts, plan_id))
    plan = db.execute("SELECT * FROM plans WHERE id = ?", (plan_id,)).fetchone()
    record_plan_event(db, plan, "plan_ended", user["id"])
    notify_plan(db, cipher, plan, "plan_ended", "plan_status", user["id"], title=cipher.decrypt_text(plan["title_enc"]))
    evaluate_badges(db, user["space_id"])
    db.commit()
    return serialize_plan_detail(db, cipher, plan, user["id"])


# ---------------------------------------------------------------------------
# Reviews (independent per person; item-level selective sharing)
# ---------------------------------------------------------------------------

def _review_template(db: sqlite3.Connection, template_id: str) -> sqlite3.Row:
    row = db.execute("SELECT * FROM review_templates WHERE id = ?", (template_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="复盘模板不存在")
    return row


def _validate_field_value(item: dict, value):
    if item["type"] == "scale":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise HTTPException(status_code=422, detail=f"「{item['label']}」需要选择一个评分")
        low, high = item.get("min", 1), item.get("max", 5)
        if value < low or value > high:
            raise HTTPException(status_code=422, detail=f"「{item['label']}」评分需在 {low}–{high} 之间")
        return int(value) if float(value).is_integer() else float(value)
    if not isinstance(value, str):
        raise HTTPException(status_code=422, detail=f"「{item['label']}」需要填写文字")
    if len(value) > 5000:
        raise HTTPException(status_code=422, detail=f"「{item['label']}」文字过长")
    return value.strip()


def _collect_review(db: sqlite3.Connection, cipher: Cipher, plan_id: str, user_id: int) -> dict | None:
    review = db.execute("SELECT * FROM reviews WHERE plan_id = ? AND user_id = ?", (plan_id, user_id)).fetchone()
    if review is None:
        return None
    template = db.execute("SELECT name, items FROM review_templates WHERE id = ?", (review["template_id"],)).fetchone()
    items = jloads(template["items"]) if template else []
    values = {
        r["field_key"]: r
        for r in db.execute("SELECT * FROM review_values WHERE review_id = ?", (review["id"],)).fetchall()
    }
    fields = []
    for item in items:
        row = values.get(item["key"])
        fields.append(
            {
                "key": item["key"],
                "label": item["label"],
                "type": item["type"],
                "hint": item.get("hint", ""),
                "min": item.get("min"),
                "max": item.get("max"),
                "value": cipher.decrypt_json(row["value_enc"]) if row else None,
                "shared": bool(row["shared"]) if row else False,
                "answered": row is not None,
                "updated_at": row["updated_at"] if row else None,
            }
        )
    return {
        "id": review["id"],
        "plan_id": plan_id,
        "template_id": review["template_id"],
        "template_name": template["name"] if template else review["template_id"],
        "status": review["status"],
        "submitted": review["status"] == "submitted",
        "submitted_at": review["submitted_at"],
        "updated_at": review["updated_at"],
        "fields": fields,
    }


def _review_payload(db: sqlite3.Connection, cipher: Cipher, plan: sqlite3.Row, user: sqlite3.Row) -> dict:
    members = active_participants(db, plan["id"])
    others = [m for m in members if m["id"] != user["id"]]
    viewer = db.execute(
        "SELECT joined_at FROM plan_participants WHERE plan_id = ? AND user_id = ? AND left_at IS NULL",
        (plan["id"], user["id"]),
    ).fetchone()
    joined_at = parse_dt(viewer["joined_at"]) if viewer else None
    mine = _collect_review(db, cipher, plan["id"], user["id"])
    partner_shared: list[dict] = []
    participants_shared: list[dict] = []
    shared_numeric: dict[str, list[float]] = {}
    field_meta: dict[str, dict] = {}
    for member in members:
        review = db.execute(
                "SELECT * FROM reviews WHERE plan_id = ? AND user_id = ?", (plan["id"], member["id"])
            ).fetchone()
        if review is None or review["status"] != "submitted":
            continue
        if (
            member["id"] != user["id"]
            and joined_at is not None
            and review["submitted_at"]
            and parse_dt(review["submitted_at"]) < joined_at
        ):
            continue
        template = db.execute("SELECT items FROM review_templates WHERE id = ?", (review["template_id"],)).fetchone()
        items = jloads(template["items"]) if template else []
        labels = {item["key"]: item for item in items}
        rows = db.execute(
            "SELECT * FROM review_values WHERE review_id = ? AND shared = 1", (review["id"],)
        ).fetchall()
        for row in rows:
            value = cipher.decrypt_json(row["value_enc"])
            meta = labels.get(row["field_key"])
            if meta is None:
                continue
            field_meta[row["field_key"]] = meta
            if meta["type"] == "scale" and isinstance(value, (int, float)) and not isinstance(value, bool):
                shared_numeric.setdefault(row["field_key"], []).append(float(value))
            if member["id"] != user["id"]:
                # Only shared fields of other participants' submitted reviews are visible.
                partner_shared.append(
                    {
                        "key": row["field_key"],
                        "label": meta["label"],
                        "type": meta["type"],
                        "value": value,
                        "shared": True,
                    }
                )
                participants_shared.append({
                    "author_id": member["id"],
                    "author_name": member["display_name"],
                    "key": row["field_key"],
                    "label": meta["label"],
                    "type": meta["type"],
                    "value": value,
                    "shared": True,
                })
    averages = []
    for key, values in shared_numeric.items():
        meta = field_meta[key]
        averages.append(
            {
                "key": key,
                "label": meta["label"],
                "count": len(values),
                "average": round(sum(values) / len(values), 2),
                "min": meta.get("min", 1),
                "max": meta.get("max", 5),
            }
        )
    return {
        "plan_id": plan["id"],
        "can_review": plan["lifecycle"] == "ended",
        "my_review": mine,
        "partner_name": ("、".join(m["display_name"] for m in others) if others else None),
        "partner_shared": partner_shared,
        "participants_shared": participants_shared,
        "shared_averages": averages,
        "privacy_note": "未勾选分享的字段只有作者本人可见，不进入其他参与者、共同时间线、徽章统计或平均分。分享仅限计划参与者，不会自动授权 AI。",
    }


@router.get("/{plan_id}/reviews")
def get_reviews(
    plan_id: str,
    user: sqlite3.Row = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
    cipher: Cipher = Depends(get_cipher),
) -> dict:
    db.execute("BEGIN")
    plan = _get_plan(db, user, plan_id)
    return _review_payload(db, cipher, plan, user)


@router.put("/{plan_id}/reviews")
def save_review(
    plan_id: str,
    body: ReviewBody,
    user: sqlite3.Row = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
    cipher: Cipher = Depends(get_cipher),
) -> dict:
    db.execute("BEGIN IMMEDIATE")
    plan = _get_plan(db, user, plan_id)
    if plan["lifecycle"] != "ended":
        raise HTTPException(status_code=409, detail="计划结束后才可以填写复盘")
    template = _review_template(db, body.template_id)
    items = jloads(template["items"])
    item_map = {item["key"]: item for item in items}
    existing = db.execute(
        "SELECT * FROM reviews WHERE plan_id = ? AND user_id = ?", (plan_id, user["id"])
    ).fetchone()
    if body.version != (existing["updated_at"] if existing else None):
        raise HTTPException(409, "复盘已在其他页面修改，请核对最新内容和分享设置后再保存")
    if existing and existing["template_id"] != body.template_id:
        raise HTTPException(status_code=409, detail="这份复盘已经选定模板，不能更换")
    ts = now_iso()
    if existing is None:
        if not template["is_published"]:
            raise HTTPException(409, "该复盘模板已下架")
        cur = db.execute(
            "INSERT INTO reviews(plan_id, user_id, template_id, status, created_at, updated_at) VALUES (?,?,?,'draft',?,?)",
            (plan_id, user["id"], body.template_id, ts, ts),
        )
        review_id = int(cur.lastrowid)
    else:
        review_id = existing["id"]
        db.execute("UPDATE reviews SET updated_at = ? WHERE id = ?", (ts, review_id))
    for field in body.fields:
        item = item_map.get(field.key)
        if item is None:
            raise HTTPException(status_code=422, detail=f"模板中没有字段：{field.key}")
        # Treat an omitted/empty text as not yet answered; still allow saving other fields.
        if field.value is None or (item["type"] == "text" and field.value == ""):
            # Store the explicit empty draft value only if provided; sharing an empty value leaks nothing.
            value = "" if item["type"] == "text" and field.value == "" else None
            if value is None:
                continue
        else:
            value = _validate_field_value(item, field.value)
        db.execute(
            """
            INSERT INTO review_values(review_id, field_key, value_enc, shared, updated_at) VALUES (?,?,?,?,?)
            ON CONFLICT(review_id, field_key) DO UPDATE SET value_enc = excluded.value_enc, shared = excluded.shared,
                updated_at = excluded.updated_at
            """,
            (review_id, field.key, cipher.encrypt_json(value), 1 if field.shared else 0, ts),
        )
    evaluate_badges(db, user["space_id"])
    result = _review_payload(db, cipher, plan, user)
    db.commit()
    return result


@router.post("/{plan_id}/reviews/submit")
def submit_review(
    plan_id: str,
    body: ReviewSubmission,
    user: sqlite3.Row = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
    cipher: Cipher = Depends(get_cipher),
) -> dict:
    db.execute("BEGIN IMMEDIATE")
    plan = _get_plan(db, user, plan_id)
    if plan["lifecycle"] != "ended":
        raise HTTPException(status_code=409, detail="计划结束后才可以提交复盘")
    review = db.execute("SELECT * FROM reviews WHERE plan_id = ? AND user_id = ?", (plan_id, user["id"])).fetchone()
    if review is None:
        raise HTTPException(status_code=409, detail="请先选择模板并填写复盘")
    if body.version != review["updated_at"]:
        raise HTTPException(409, "复盘已在其他页面修改，请核对最新内容和分享设置后再提交")
    template = _review_template(db, review["template_id"])
    items = jloads(template["items"])
    values = {
        r["field_key"]
        for r in db.execute("SELECT field_key FROM review_values WHERE review_id = ?", (review["id"],)).fetchall()
    }
    missing = [item["label"] for item in items if item["key"] not in values]
    if missing:
        raise HTTPException(status_code=422, detail="请先完成所有题目：" + "、".join(missing))
    ts = now_iso()
    db.execute(
        "UPDATE reviews SET status = 'submitted', submitted_at = COALESCE(submitted_at, ?), updated_at = ? WHERE id = ?",
        (ts, ts, review["id"]),
    )
    evaluate_badges(db, user["space_id"])
    result = _review_payload(db, cipher, plan, user)
    db.commit()
    return result
