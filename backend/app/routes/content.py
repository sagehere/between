from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from ..deps import get_current_user, get_db
from ..library import get_visible_creative, get_visible_topic, visible_creative_rows, visible_topic_rows
from ..services import (
    serialize_creative,
    serialize_lesson,
    serialize_template,
    serialize_topic,
)
from ..utc import now_iso

router = APIRouter(tags=["content"])


class ProgressBody(BaseModel):
    status: str


@router.get("/lessons")
def list_lessons(
    user: sqlite3.Row = Depends(get_current_user), db: sqlite3.Connection = Depends(get_db)
) -> dict:
    rows = db.execute("SELECT * FROM lessons WHERE is_published = 1 ORDER BY sort_order, id").fetchall()
    progress = {
        r["lesson_id"]: r["status"]
        for r in db.execute("SELECT lesson_id, status FROM lesson_progress WHERE user_id = ?", (user["id"],)).fetchall()
    }
    items = []
    for row in rows:
        item = serialize_lesson(row)
        item["progress"] = progress.get(row["id"])
        items.append(item)
    categories = []
    for item in items:
        if item["category"] not in categories:
            categories.append(item["category"])
    return {"items": items, "categories": categories, "completed_count": sum(1 for row in rows if progress.get(row["id"]) == "completed")}


@router.get("/lessons/{lesson_id}")
def get_lesson(
    lesson_id: str,
    user: sqlite3.Row = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    row = db.execute("SELECT * FROM lessons WHERE id = ? AND is_published = 1", (lesson_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="课程不存在或已隐藏")
    item = serialize_lesson(row, include_content=True)
    prog = db.execute(
        "SELECT status, completed_at FROM lesson_progress WHERE user_id = ? AND lesson_id = ?",
        (user["id"], lesson_id),
    ).fetchone()
    item["progress"] = prog["status"] if prog else None
    item["completed_at"] = prog["completed_at"] if prog else None
    return item


@router.put("/lessons/{lesson_id}/progress")
def set_progress(
    lesson_id: str,
    body: ProgressBody,
    user: sqlite3.Row = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    if body.status not in ("started", "completed"):
        raise HTTPException(status_code=422, detail="学习状态只能是 started 或 completed")
    lesson = db.execute("SELECT id FROM lessons WHERE id = ? AND is_published = 1", (lesson_id,)).fetchone()
    if lesson is None:
        raise HTTPException(status_code=404, detail="课程不存在或已隐藏")
    ts = now_iso()
    existing = db.execute(
        "SELECT * FROM lesson_progress WHERE user_id = ? AND lesson_id = ?", (user["id"], lesson_id)
    ).fetchone()
    completed_at = ts if body.status == "completed" else None
    if existing:
        db.execute(
            "UPDATE lesson_progress SET status = ?, completed_at = ?, updated_at = ? WHERE user_id = ? AND lesson_id = ?",
            (body.status, completed_at, ts, user["id"], lesson_id),
        )
    else:
        db.execute(
            "INSERT INTO lesson_progress(user_id, lesson_id, status, started_at, completed_at, updated_at) VALUES (?,?,?,?,?,?)",
            (user["id"], lesson_id, body.status, ts, completed_at, ts),
        )
    db.commit()
    # Completing a course never changes preference choices or matching.
    return {"lesson_id": lesson_id, "status": body.status, "completed_at": completed_at}


@router.get("/creatives")
def list_creatives(
    q: str | None = Query(default=None, max_length=100),
    category: str | None = None,
    intensity: int | None = None,
    user: sqlite3.Row = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    rows = visible_creative_rows(db, user["space_id"])
    items = [serialize_creative(row) for row in rows]
    categories = []
    for item in items:
        if item["category"] not in categories:
            categories.append(item["category"])
    if q:
        needle = q.strip().lower()
        items = [
            item
            for item in items
            if needle in item["title"].lower()
            or needle in item["description"].lower()
            or any(needle in tag.lower() for tag in item["tags"])
        ]
    if category:
        items = [item for item in items if item["category"] == category]
    if intensity is not None:
        items = [item for item in items if item["intensity"] == intensity]
    return {"items": items, "categories": categories, "total": len(items)}


@router.get("/creatives/{creative_id}")
def get_creative(
    creative_id: str,
    user: dict = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    row = get_visible_creative(db, int(user["space_id"]), creative_id)
    if row is None:
        raise HTTPException(status_code=404, detail="创意不存在或已隐藏")
    return serialize_creative(row)


@router.get("/review-templates")
def list_templates(
    user: sqlite3.Row = Depends(get_current_user), db: sqlite3.Connection = Depends(get_db)
) -> dict:
    rows = db.execute(
        "SELECT * FROM review_templates WHERE is_published = 1 ORDER BY sort_order, id"
    ).fetchall()
    return {"items": [serialize_template(row) for row in rows]}


@router.get("/topics")
def list_topics(
    user: sqlite3.Row = Depends(get_current_user), db: sqlite3.Connection = Depends(get_db)
) -> dict:
    rows = visible_topic_rows(db, user["space_id"])
    items = [serialize_topic(row) for row in rows]
    categories = []
    for item in items:
        if item["category"] not in categories:
            categories.append(item["category"])
    return {"items": items, "categories": categories}


@router.get("/topics/{topic_id}")
def get_topic(
    topic_id: str,
    user: dict = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    row = get_visible_topic(db, int(user["space_id"]), topic_id)
    if row is None:
        raise HTTPException(status_code=404, detail="主题不存在或已隐藏")
    return serialize_topic(row)
