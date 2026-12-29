from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from . import journal, moments
from ..badges import evaluate_badges
from ..crypto import Cipher
from ..deps import get_cipher, get_current_user, get_db
from ..push_service import enqueue_event
from ..services import jloads, members_of, plan_snapshot
from ..utc import now_iso

router = APIRouter(tags=["records"])
router.include_router(journal.router)
router.include_router(moments.router)


class DiaryBody(BaseModel):
    title: str = ""
    content: str
    extra: journal.Details | None = None
    version: str | None = None


class PreviewBody(BaseModel):
    photos: list[int] = Field(default_factory=list, max_length=100)
    fields: list[str] = Field(default_factory=list, max_length=4)
    discussion: bool = False
    version: str | None = None
    mode: str = "excerpt"
    text: str | None = None


def _own_entry(db: sqlite3.Connection, user: sqlite3.Row, entry_id: int) -> sqlite3.Row:
    row = db.execute(
        """
        SELECT * FROM diary_entries
        WHERE id = ? AND user_id = ? AND space_id = ?
          AND julianday(created_at) >= julianday(?)
        """,
        (entry_id, user["id"], user["space_id"], user["joined_at"]),
    ).fetchone()
    if row is None:
        # 404 rather than 403 so the existence of a partner's private entry is not revealed.
        raise HTTPException(status_code=404, detail="日记不存在")
    return row


def _entry_payload(cipher: Cipher, row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "title": cipher.decrypt_text(row["title_enc"]),
        "content": cipher.decrypt_text(row["content_enc"]),
        "extra": journal.extra(row,cipher),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _snapshot_text(title: str, content: str, mode: str, excerpt: str | None) -> str:
    if mode == "full":
        return (f"《{title}》\n\n{content}" if title.strip() else content).strip()
    if mode != "excerpt":
        raise HTTPException(status_code=422, detail="分享方式只能是整篇（full）或选中的片段（excerpt）")
    if not excerpt or not excerpt.strip():
        raise HTTPException(status_code=422, detail="请先选中要分享的文字")
    cleaned = excerpt.strip()
    if len(cleaned) > 5000:
        raise HTTPException(status_code=422, detail="分享片段不能超过 5000 字")
    if cleaned not in content:
        raise HTTPException(status_code=422, detail="所选文字必须来自这篇日记的当前内容")
    return cleaned


@router.get("/diary")
def list_diary(
    user: sqlite3.Row = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
    cipher: Cipher = Depends(get_cipher),
) -> dict:
    rows = db.execute(
        """
        SELECT * FROM diary_entries
        WHERE user_id = ? AND space_id = ? AND julianday(created_at) >= julianday(?)
        ORDER BY updated_at DESC, id DESC
        """,
        (user["id"], user["space_id"], user["joined_at"]),
    ).fetchall()
    return {"items": [_entry_payload(cipher, row) for row in rows], "note": "个人日记默认仅本人可见。"}


@router.post("/diary")
def create_diary(
    body: DiaryBody,
    user: sqlite3.Row = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
    cipher: Cipher = Depends(get_cipher),
) -> dict:
    title = (body.title or "").strip()
    content = (body.content or "").strip()
    if not content and not (body.extra and body.extra.photos):
        raise HTTPException(status_code=422, detail="日记内容不能为空")
    if len(title) > 100 or len(content) > 30000:
        raise HTTPException(status_code=422, detail="日记内容过长")
    db.execute("BEGIN IMMEDIATE")
    ts = now_iso()
    cur = db.execute(
        "INSERT INTO diary_entries(user_id, space_id, title_enc, content_enc, created_at, updated_at, extra_enc) VALUES (?,?,?,?,?,?,?)",
        (user["id"], user["space_id"], cipher.encrypt_text(title), cipher.encrypt_text(content), ts, ts,
         cipher.encrypt_json(journal.checked(body.extra,db,user)) if body.extra else None),
    )
    db.commit()
    row = db.execute("SELECT * FROM diary_entries WHERE id = ?", (cur.lastrowid,)).fetchone()
    return _entry_payload(cipher, row)


@router.get("/diary/{entry_id}")
def get_diary(
    entry_id: int,
    user: sqlite3.Row = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
    cipher: Cipher = Depends(get_cipher),
) -> dict:
    return _entry_payload(cipher, _own_entry(db, user, entry_id))


@router.put("/diary/{entry_id}")
def update_diary(
    entry_id: int,
    body: DiaryBody,
    user: sqlite3.Row = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
    cipher: Cipher = Depends(get_cipher),
) -> dict:
    db.execute("BEGIN IMMEDIATE")
    old = _own_entry(db, user, entry_id)
    if (body.version or old["extra_enc"]) and body.version != old["updated_at"]:
        raise HTTPException(409,"日记已在其他页面修改，请保留草稿并重新打开")
    title = (body.title or "").strip()
    content = (body.content or "").strip()
    if not content and not (body.extra and body.extra.photos):
        raise HTTPException(status_code=422, detail="日记内容不能为空")
    if len(title) > 100 or len(content) > 30000:
        raise HTTPException(status_code=422, detail="日记内容过长")
    ts = now_iso()
    db.execute(
        "UPDATE diary_entries SET title_enc = ?, content_enc = ?, updated_at = ?, extra_enc=? WHERE id = ?",
        (cipher.encrypt_text(title), cipher.encrypt_text(content), ts,
         cipher.encrypt_json(journal.checked(body.extra,db,user)) if body.extra else None, entry_id),
    )
    journal.collect_photos(db, user, cipher)
    db.commit()
    row = db.execute("SELECT * FROM diary_entries WHERE id = ?", (entry_id,)).fetchone()
    return _entry_payload(cipher, row)


@router.delete("/diary/{entry_id}")
def delete_diary(
    entry_id: int,
    cipher: Cipher = Depends(get_cipher),
    user: sqlite3.Row = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    db.execute("BEGIN IMMEDIATE")
    _own_entry(db, user, entry_id)
    # Shared snapshots keep their own copy and survive deletion of the original entry.
    db.execute("DELETE FROM diary_drafts WHERE entry=? AND owner=?", (entry_id,user["id"]))
    db.execute("DELETE FROM diary_entries WHERE id = ?", (entry_id,))
    journal.collect_photos(db,user,cipher)
    db.commit()
    return {"ok": True}


@router.post("/diary/{entry_id}/share/preview")
def preview_share(
    entry_id: int,
    body: PreviewBody,
    user: sqlite3.Row = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
    cipher: Cipher = Depends(get_cipher),
) -> dict:
    row = _own_entry(db, user, entry_id)
    title = cipher.decrypt_text(row["title_enc"])
    content = cipher.decrypt_text(row["content_enc"])
    text = _snapshot_text(title, content, body.mode, body.text)
    return {"mode": body.mode, "text": text, "note": "确认后，这段文字会以当时的副本分享给当前空间成员；此后修改原文不会改变它。"}


@router.post("/diary/{entry_id}/share")
def share_diary(
    entry_id: int,
    body: PreviewBody,
    user: sqlite3.Row = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
    cipher: Cipher = Depends(get_cipher),
) -> dict:
    db.execute("BEGIN IMMEDIATE")
    row = _own_entry(db, user, entry_id)
    title = cipher.decrypt_text(row["title_enc"])
    content = cipher.decrypt_text(row["content_enc"])
    text = _snapshot_text(title, content, body.mode, body.text)
    if body.mode == "full" and body.text != text:
        raise HTTPException(status_code=409, detail="日记与预览内容不一致，未分享。请重新预览后确认。")
    meta = journal.extra(row,cipher)
    if (body.version or body.photos or body.fields or meta) and body.version != row["updated_at"]:
        raise HTTPException(409, "日记已修改，请重新预览")
    shared = {k: meta[k] for k in ("mood","weather","tags","date") if k in body.fields and k in meta}
    shared["photos"] = [p for p in meta.get("photos",[]) if p["id"] in body.photos]
    if len(shared["photos"]) != len(body.photos):
        raise HTTPException(422,"照片不属于此日记")
    if body.mode == "full" and meta.get("html"):
        shared.update(html=journal.shared_html(meta["html"], body.photos), title=title)
    if not text.strip() and not shared["photos"]:
        raise HTTPException(422, "请选择至少一张照片")
    ts = now_iso()
    kind = "diary_full" if body.mode == "full" else "diary_excerpt"
    cur = db.execute(
        "INSERT INTO shared_snapshots(space_id, author_id, source_entry_id, kind, text_enc, created_at, extra_enc, discussion) VALUES (?,?,?,?,?,?,?,?)",
        (user["space_id"], user["id"], entry_id, kind, cipher.encrypt_text(text), ts, cipher.encrypt_json(shared),body.discussion),
    )
    enqueue_event(
        db, cipher, space_id=int(user["space_id"]), event_type="snapshot_shared",
        category="shared_record", actor_id=int(user["id"]), resource_type="record", resource_id=str(cur.lastrowid),
        dedupe_key=f"snapshot_shared:{cur.lastrowid}",
    )
    evaluate_badges(db, user["space_id"])
    db.commit()
    return {
        "id": cur.lastrowid,
        "kind": kind,
        "text": text,
        "author_id": user["id"],
        "created_at": ts,
        "note": "已复制到共同时间线。分享给当前成员不会自动授权 AI。",
    }


@router.get("/snapshots")
def list_snapshots(
    user: sqlite3.Row = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
    cipher: Cipher = Depends(get_cipher),
) -> dict:
    rows = db.execute(
        """
        SELECT s.*, u.display_name FROM shared_snapshots s JOIN users u ON u.id = s.author_id
        WHERE s.space_id = ? AND s.revoked_at IS NULL AND s.created_at >= ?
        ORDER BY s.created_at DESC, s.id DESC
        """,
        (user["space_id"], user["joined_at"]),
    ).fetchall()
    return {
        "items": [
            {
                "id": row["id"],
                "author_id": row["author_id"],
                "author_name": row["display_name"],
                "kind": row["kind"],
                "text": cipher.decrypt_text(row["text_enc"]),
                "created_at": row["created_at"],
                "extra": journal.extra(row,cipher), "snapshot_id": row["id"], "discussion": bool(row["discussion"]),
                "can_revoke": row["author_id"] == user["id"],
            }
            for row in rows
        ]
    }


@router.delete("/snapshots/{snapshot_id}")
def revoke_snapshot(
    snapshot_id: int,
    cipher: Cipher = Depends(get_cipher),
    user: sqlite3.Row = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    row = db.execute("SELECT * FROM shared_snapshots WHERE id = ?", (snapshot_id,)).fetchone()
    if row is None or row["space_id"] != user["space_id"]:
        raise HTTPException(status_code=404, detail="分享不存在")
    if row["author_id"] != user["id"]:
        raise HTTPException(status_code=403, detail="只有作者可以撤回这条分享")
    if row["revoked_at"] is None:
        db.execute("UPDATE shared_snapshots SET revoked_at = ? WHERE id = ?", (now_iso(), snapshot_id))
        db.execute(
            "UPDATE notification_outbox SET status='cancelled', title_enc='', last_error='分享已撤回' "
            "WHERE space_id = ? AND resource_type = 'record' AND resource_id=? AND status IN ('pending', 'sending')",
            (user["space_id"],str(snapshot_id)),
        )
        journal.collect_photos(db,user,cipher)
        db.commit()
    return {"ok": True}


PLAN_EVENT_LABELS = {
    "plan_created": "创建了计划",
    "plan_updated": "更新了计划",
    "plan_agreed": "所有参与者商定了计划",
    "plan_ready": "所有参与者再次确认，此刻愿意开始",
    "plan_started": "开始了探索",
    "plan_ended": "结束了探索",
    "plan_paused": "暂停了计划",
    "plan_resumed": "恢复了计划",
    "plan_cancelled": "取消了计划",
    "confirmation_withdrawn": "撤回了一次确认",
    "membership_changed": "成员关系变化，计划需要重新确认",
}
FLAG_LABELS = {"roles": "分工变化", "content": "活动内容变化", "boundaries": "边界变化", "checklist": "准备清单变化", "created": "新建计划"}


@router.get("/timeline")
def timeline(
    recent: bool = False,
    snapshot: int | None = None,
    user: sqlite3.Row = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
    cipher: Cipher = Depends(get_cipher),
) -> dict:
    """Shared timeline. Never includes unshared reviews, private diaries or partner choices."""
    space_id = user["space_id"]
    members = members_of(db, space_id)
    names = {m["id"]: m["display_name"] for m in members}
    items: list[dict] = []

    plans = {
        row["id"]: row
        for row in db.execute(
            """
            SELECT p.* FROM plans p JOIN plan_participants pp ON pp.plan_id = p.id
            WHERE p.space_id = ? AND pp.user_id = ? AND pp.left_at IS NULL
            """,
            (space_id, user["id"]),
        ).fetchall()
    }
    joined_versions = {
        row["plan_id"]: row["joined_version"]
        for row in db.execute(
            "SELECT plan_id, joined_version FROM plan_participants WHERE user_id = ? AND left_at IS NULL",
            (user["id"],),
        ).fetchall()
    }
    for row in db.execute(
        "SELECT * FROM plan_events WHERE space_id = ? ORDER BY created_at DESC, id DESC", (space_id,)
    ).fetchall():
        plan = plans.get(row["plan_id"])
        if plan is None:
            continue
        if int(row["version"]) < int(joined_versions.get(plan["id"], 1)):
            continue
        meta = jloads(row["meta"], {})
        title = cipher.decrypt_text(plan["title_enc"])
        actor = names.get(row["actor_id"], "你们")
        event_label = PLAN_EVENT_LABELS.get(row["type"], row["type"])
        if row["type"] in ("plan_agreed", "plan_ready"):
            actor_label = "你们"
        elif row["type"] in ("plan_created", "plan_updated"):
            actor_label = actor
        else:
            actor_label = actor
        detail = ""
        if row["type"] == "plan_updated":
            flags = meta.get("flags", [])
            detail = "、".join(FLAG_LABELS.get(flag, flag) for flag in flags)
        items.append(
            {
                "id": f"event-{row['id']}",
                "type": "plan_event",
                "event": row["type"],
                "date": row["created_at"],
                "plan_id": plan["id"],
                "plan_title": title,
                "version": row["version"],
                "actor_name": actor_label,
                "actor_id": row["actor_id"],
                "label": f"{actor_label}{event_label}《{title}》",
                "detail": detail,
                "meta": meta,
            }
        )

    for row in db.execute(
        """
        SELECT s.*, u.display_name FROM shared_snapshots s JOIN users u ON u.id = s.author_id
        WHERE s.space_id = ? AND s.revoked_at IS NULL AND s.created_at >= ?
        ORDER BY s.created_at DESC, s.id DESC
        """,
        (space_id, user["joined_at"]),
    ).fetchall():
        items.append(
            {
                "id": f"snapshot-{row['id']}",
                "type": "snapshot",
                "date": row["created_at"],
                "author_id": row["author_id"],
                "author_name": row["display_name"],
                "kind": row["kind"],
                "text": cipher.decrypt_text(row["text_enc"]),
                "label": f"{row['display_name']} 分享了一则{'日记' if row['kind'] == 'diary_full' else '日记片段'}",
                "extra": journal.extra(row,cipher), "snapshot_id": row["id"], "discussion": bool(row["discussion"]),
                "can_revoke": row["author_id"] == user["id"],
            }
        )

    # Shared review items: only submitted reviews with shared = 1, grouped per author/plan.
    review_rows = db.execute(
        """
        SELECT r.id AS review_id, r.plan_id, r.user_id, r.template_id, r.submitted_at,
               p.title_enc AS plan_title_enc, u.display_name
        FROM reviews r JOIN plans p ON p.id = r.plan_id JOIN users u ON u.id = r.user_id
        WHERE p.space_id = ? AND r.status = 'submitted'
          AND EXISTS (
              SELECT 1 FROM plan_participants pp
              WHERE pp.plan_id = p.id AND pp.user_id = ? AND pp.left_at IS NULL
                AND (r.submitted_at IS NULL OR julianday(r.submitted_at) >= julianday(pp.joined_at))
          )
        """,
        (space_id, user["id"]),
    ).fetchall()
    for review in review_rows:
        template = db.execute("SELECT items FROM review_templates WHERE id = ?", (review["template_id"],)).fetchone()
        labels = {item["key"]: item for item in (jloads(template["items"]) if template else [])}
        rows = db.execute(
            "SELECT * FROM review_values WHERE review_id = ? AND shared = 1 ORDER BY field_key", (review["review_id"],)
        ).fetchall()
        shared_entries = []
        latest = ""
        for row in rows:
            meta = labels.get(row["field_key"])
            if meta is None:
                continue
            value = cipher.decrypt_json(row["value_enc"])
            if value in ("", None):
                continue
            shared_entries.append(
                {"key": row["field_key"], "label": meta["label"], "type": meta["type"], "value": value}
            )
            latest = max(latest, row["updated_at"])
        if not shared_entries:
            continue
        title = cipher.decrypt_text(review["plan_title_enc"])
        items.append(
            {
                "id": f"review-{review['review_id']}",
                "type": "shared_review",
                "date": latest or review["submitted_at"],
                "plan_id": review["plan_id"],
                "plan_title": title,
                "author_id": review["user_id"],
                "author_name": review["display_name"],
                "entries": shared_entries,
                "label": f"{review['display_name']} 在复盘中主动分享了《{title}》的部分内容",
            }
        )

    for row in db.execute(
        "SELECT sb.code, sb.awarded_at, b.name, b.description, b.icon FROM space_badges sb "
        "JOIN badges b ON b.code = sb.code WHERE sb.space_id = ? AND julianday(sb.awarded_at) >= julianday(?) ORDER BY sb.awarded_at DESC",
        (space_id, user["joined_at"]),
    ).fetchall():
        items.append(
            {
                "id": f"badge-{row['code']}",
                "type": "badge",
                "date": row["awarded_at"],
                "code": row["code"],
                "name": row["name"],
                "icon": row["icon"],
                "description": row["description"],
                "label": f"获得纪念徽章「{row['name']}」",
            }
        )

    for moment in moments.visible(db,user,cipher)[1]:
        if moment["scope"] != "private":
            items.append({"type":"moment", "id":f"moment-{moment['id']}", "date":moment["day"],
                          "label":moment["title"], "description":moment["content"]})
    items.sort(key=lambda item: item["date"], reverse=True)
    if recent:
        return {"items":[{k:item[k] for k in ("id","label","date","type")} for item in items[:3]]}
    visible = items[:200]
    if snapshot:
        # A deep link can target an older share outside the recent window.
        target = next((i for i in items[200:] if i.get("snapshot_id") == snapshot), None)
        if target:
            visible.append(target)
    return {"items": visible, "note": "共同时间线只展示你参与的共同经历、加入空间后已分享的内容；未分享的复盘字段、私人日记和单项偏好不会出现在这里。"}


@router.get("/milestones")
def milestones(
    user: sqlite3.Row = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    evaluate_badges(db, user["space_id"])
    db.commit()
    rows = db.execute(
        """
        SELECT b.*, sb.awarded_at FROM badges b LEFT JOIN space_badges sb
        ON sb.code = b.code AND sb.space_id = ? AND julianday(sb.awarded_at) >= julianday(?) ORDER BY b.sort_order
        """,
        (user["space_id"], user["joined_at"]),
    ).fetchall()
    ended_plans = db.execute(
        "SELECT COUNT(*) AS n FROM plans p JOIN plan_participants pp ON pp.plan_id = p.id "
        "WHERE p.space_id = ? AND pp.user_id = ? AND pp.left_at IS NULL AND p.lifecycle = 'ended'",
        (user["space_id"], user["id"]),
    ).fetchone()["n"]
    shared_snapshots = db.execute(
        "SELECT COUNT(*) AS n FROM shared_snapshots WHERE space_id = ? AND revoked_at IS NULL AND julianday(created_at) >= julianday(?)",
        (user["space_id"], user["joined_at"]),
    ).fetchone()["n"]
    shared_review_items = db.execute(
        """
        SELECT COUNT(*) AS n FROM review_values rv JOIN reviews r ON r.id = rv.review_id JOIN plans p ON p.id = r.plan_id
        WHERE p.space_id = ? AND r.status = 'submitted' AND rv.shared = 1
          AND EXISTS (
              SELECT 1 FROM plan_participants pp
              WHERE pp.plan_id = p.id AND pp.user_id = ? AND pp.left_at IS NULL
          )
        """,
        (user["space_id"], user["id"]),
    ).fetchone()["n"]
    items = [
        {
            "code": row["code"],
            "name": row["name"],
            "description": row["description"],
            "icon": row["icon"],
            "awarded": row["awarded_at"] is not None,
            "awarded_at": row["awarded_at"],
        }
        for row in rows
    ]
    return {
        "items": items,
        "stats": {
            "ended_plans": ended_plans,
            "shared_snapshots": shared_snapshots,
            "shared_review_items": shared_review_items,
        },
        "earned_count": sum(1 for item in items if item["awarded"]),
        "total_count": len(items),
    }
