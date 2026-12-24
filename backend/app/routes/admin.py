from __future__ import annotations

import json
import sqlite3
from typing import Any, Literal

from fastapi import APIRouter, Body, Depends, HTTPException
from pydantic import BaseModel, Field

from .. import ai
from ..config import Settings
from ..content_admin import (
    CANDIDATE_KIND,
    KINDS,
    KIND_TABLE,
    ContentError,
    admin_serialize,
    editable_content,
    export_library,
    import_library,
    insert_content,
    normalize_content,
    validate_references,
)
from ..deps import get_db, get_settings, require_admin
from ..utc import now_iso

router = APIRouter(prefix="/api/admin", tags=["admin"])


class VisibilityBody(BaseModel):
    is_published: bool


class ImportBody(BaseModel):
    mode: str = "merge"
    data: dict[str, Any]


class CandidateGenerateBody(BaseModel):
    kind: str
    instructions: str = ""
    count: int = 3


class CandidateUpdateBody(BaseModel):
    payload: dict[str, Any]


class CandidateApproveBody(BaseModel):
    payload: dict[str, Any] | None = None
    note: str = ""


class CandidateRejectBody(BaseModel):
    note: str = ""


def _kind_or_404(kind: str) -> str:
    if kind not in KINDS:
        raise HTTPException(status_code=404, detail="未知的内容类型")
    return kind


def _candidate_payload(row: sqlite3.Row) -> dict:
    try:
        payload = json.loads(row["payload"])
    except (ValueError, TypeError):
        payload = {}
    return {
        "id": row["id"],
        "kind": row["kind"],
        "payload": payload,
        "status": row["status"],
        "batch": row["batch"],
        "created_at": row["created_at"],
        "reviewed_by": row["reviewed_by"],
        "reviewed_at": row["reviewed_at"],
        "review_note": row["review_note"],
    }


@router.get("/overview")
def admin_overview(
    admin: sqlite3.Row = Depends(require_admin),
    db: sqlite3.Connection = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    counts = {}
    for kind in KINDS:
        table = KIND_TABLE[kind]
        scope = " WHERE deleted_at IS NULL" + (" AND space_id IS NULL" if kind in ("topics", "creatives") else "")
        scope_and = " AND space_id IS NULL" if kind in ("topics", "creatives") else ""
        total = db.execute(f"SELECT COUNT(*) AS n FROM {table}{scope}").fetchone()["n"]
        published = db.execute(f"SELECT COUNT(*) AS n FROM {table} WHERE is_published = 1{scope_and}").fetchone()["n"]
        counts[kind] = {"total": total, "published": published, "hidden": total - published}
    pending = db.execute(
        "SELECT COUNT(*) AS n FROM content_candidates WHERE status = 'pending'"
    ).fetchone()["n"]
    return {
        "counts": counts,
        "pending_candidates": pending,
        "ai": {"configured": settings.ai_configured, "model": settings.ai_model if settings.ai_configured else None},
        "scope_note": "内容管理与导出仅涉及教学与创意素材，不包含个人日记、问卷答案或复盘记录。",
    }


@router.get("/content/{kind}")
def admin_list_content(
    kind: str,
    admin: sqlite3.Row = Depends(require_admin),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    kind = _kind_or_404(kind)
    scope = " WHERE deleted_at IS NULL" + (" AND space_id IS NULL" if kind in ("topics", "creatives") else "")
    rows = db.execute(f"SELECT * FROM {KIND_TABLE[kind]}{scope} ORDER BY sort_order, id").fetchall()
    return {"kind": kind, "items": [admin_serialize(kind, row) for row in rows]}


@router.post("/content/{kind}")
def admin_create_content(
    kind: str,
    payload: dict[str, Any] = Body(...),
    admin: sqlite3.Row = Depends(require_admin),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    kind = _kind_or_404(kind)
    try:
        data = normalize_content(kind, payload, None)
        validate_references(db, kind, data)
        item_id = insert_content(db, kind, data, admin["display_name"], is_builtin=0, sort_order=payload.get("sort_order") or None)
        db.commit()
    except ContentError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc))
    row = db.execute(f"SELECT * FROM {KIND_TABLE[kind]} WHERE id = ? AND deleted_at IS NULL", (item_id,)).fetchone()
    return admin_serialize(kind, row)


@router.put("/content/{kind}/{item_id}")
def admin_update_content(
    kind: str,
    item_id: str,
    payload: dict[str, Any] = Body(...),
    admin: sqlite3.Row = Depends(require_admin),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    kind = _kind_or_404(kind)
    row = db.execute(f"SELECT * FROM {KIND_TABLE[kind]} WHERE id = ? AND deleted_at IS NULL", (item_id,)).fetchone()
    if row is None or (kind in ("topics", "creatives") and row["space_id"] is not None):
        raise HTTPException(status_code=404, detail="内容不存在")
    try:
        existing = editable_content(kind, row)
        data = normalize_content(kind, payload, existing)
        validate_references(db, kind, data, previous=existing)
        from ..content_admin import update_content

        update_content(db, kind, item_id, data, admin["display_name"])
        db.commit()
    except ContentError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc))
    row = db.execute(f"SELECT * FROM {KIND_TABLE[kind]} WHERE id = ? AND deleted_at IS NULL", (item_id,)).fetchone()
    return admin_serialize(kind, row)


class BatchAction(BaseModel):
    action: Literal["show", "hide", "delete"]
    ids: list[str] = Field(min_length=1)


def _change_content(db, kind, action, ids):
    table = KIND_TABLE[_kind_or_404(kind)]
    db.execute("BEGIN IMMEDIATE")
    try:
        ids = list(dict.fromkeys(ids))
        for key in ids:
            row = db.execute(f"SELECT * FROM {table} WHERE id=? AND deleted_at IS NULL", (key,)).fetchone()
            if row is None or ("space_id" in row.keys() and row["space_id"] is not None):
                raise HTTPException(404, f"公共内容不存在：{key}")
            if kind == "lessons" and action == "show" and row["is_safety"]:
                if not row["safety_reviewed"] or not json.loads(row["sources"] or "[]"):
                    raise HTTPException(409, f"安全类课程尚未核验来源，不能发布：{key}")
        stamp = now_iso()
        db.executemany(f"UPDATE {table} SET deleted_at=?,is_published=?,updated_at=? WHERE id=?",
                       [(stamp if action == "delete" else None, action == "show", stamp, key) for key in ids])
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {"ok": True, "count": len(ids)}


@router.post("/content/{kind}/batch")
def batch_content(kind: str, body: BatchAction, admin=Depends(require_admin), db=Depends(get_db)):
    return _change_content(db, kind, body.action, body.ids)


@router.patch("/content/{kind}/{item_id}/visibility")
def admin_set_visibility(kind: str, item_id: str, body: VisibilityBody,
                         admin=Depends(require_admin), db=Depends(get_db)):
    _change_content(db, kind, "show" if body.is_published else "hide", [item_id])
    row = db.execute(f"SELECT * FROM {KIND_TABLE[kind]} WHERE id=?", (item_id,)).fetchone()
    return admin_serialize(kind, row)


@router.delete("/content/{kind}/{item_id}")
def admin_delete_content(kind: str, item_id: str, admin=Depends(require_admin), db=Depends(get_db)):
    return _change_content(db, kind, "delete", [item_id])


@router.get("/export")
def admin_export(
    admin: sqlite3.Row = Depends(require_admin),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    return export_library(db)


@router.post("/import")
def admin_import(
    body: ImportBody,
    admin: sqlite3.Row = Depends(require_admin),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    try:
        db.execute("BEGIN IMMEDIATE")
        return import_library(db, body.data, body.mode, admin["display_name"])
    except ContentError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc))


@router.get("/candidates")
def admin_list_candidates(
    status: str | None = None,
    admin: sqlite3.Row = Depends(require_admin),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    if status:
        rows = db.execute(
            "SELECT * FROM content_candidates WHERE status = ? ORDER BY id DESC", (status,)
        ).fetchall()
    else:
        rows = db.execute("SELECT * FROM content_candidates ORDER BY id DESC").fetchall()
    return {"items": [_candidate_payload(row) for row in rows]}


@router.post("/candidates/generate")
def admin_generate(
    body: CandidateGenerateBody,
    admin: sqlite3.Row = Depends(require_admin),
    db: sqlite3.Connection = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    if body.kind not in CANDIDATE_KIND:
        raise HTTPException(status_code=422, detail="候选稿类型只能是 lesson / creative / topic / template")
    if not settings.ai_configured:
        raise HTTPException(status_code=503, detail="AI 接口尚未配置，无法生成候选稿。内置内容仍可正常使用。")
    try:
        ids = ai.admin_generate_candidates(db, settings, admin, body.kind, body.instructions or "", body.count)
    except ai.AITimeout as exc:
        raise HTTPException(status_code=504, detail=exc.message)
    except ai.AIBadResponse as exc:
        raise HTTPException(status_code=502, detail=exc.message)
    except ai.AIUnavailable as exc:
        raise HTTPException(status_code=503, detail=exc.message)
    rows = db.execute(
        f"SELECT * FROM content_candidates WHERE id IN ({','.join('?' for _ in ids)}) ORDER BY id",
        ids,
    ).fetchall() if ids else []
    return {
        "ids": ids,
        "items": [_candidate_payload(row) for row in rows],
        "note": "候选稿已进入待审核列表，尚未进入正式内容库。请预览、修改并人工确认后再收录。",
    }


@router.put("/candidates/{candidate_id}")
def admin_update_candidate(
    candidate_id: int,
    body: CandidateUpdateBody,
    admin: sqlite3.Row = Depends(require_admin),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    row = db.execute("SELECT * FROM content_candidates WHERE id = ?", (candidate_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="候选稿不存在")
    if row["status"] != "pending":
        raise HTTPException(status_code=409, detail="只有待审核的候选稿可以修改")
    db.execute(
        "UPDATE content_candidates SET payload = ? WHERE id = ?",
        (json.dumps(body.payload, ensure_ascii=False), candidate_id),
    )
    db.commit()
    row = db.execute("SELECT * FROM content_candidates WHERE id = ?", (candidate_id,)).fetchone()
    return _candidate_payload(row)


@router.post("/candidates/{candidate_id}/approve")
def admin_approve_candidate(
    candidate_id: int,
    body: CandidateApproveBody | None = None,
    admin: sqlite3.Row = Depends(require_admin),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    row = db.execute("SELECT * FROM content_candidates WHERE id = ?", (candidate_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="候选稿不存在")
    if row["status"] != "pending":
        raise HTTPException(status_code=409, detail="该候选稿已被处理")
    kind = CANDIDATE_KIND.get(row["kind"])
    if kind is None:
        raise HTTPException(status_code=422, detail="候选稿类型无法识别")
    try:
        payload = json.loads(row["payload"])
    except ValueError:
        raise HTTPException(status_code=422, detail="候选稿内容损坏")
    if body and body.payload is not None:
        payload = body.payload
    payload = dict(payload)
    if kind == "lessons":
        payload["ai_assisted"] = True
        payload.setdefault("is_published", True)
    elif kind == "creatives":
        payload["ai_assisted"] = True
        payload.setdefault("is_published", True)
    elif kind == "topics":
        payload["ai_assisted"] = True
        payload.setdefault("is_published", True)
    else:
        payload.setdefault("is_published", True)
    try:
        data = normalize_content(kind, payload, None)
        validate_references(db, kind, data)
        item_id = insert_content(db, kind, data, admin["display_name"], is_builtin=0)
        ts = now_iso()
        db.execute(
            "UPDATE content_candidates SET status = 'approved', payload = ?, reviewed_by = ?, reviewed_at = ?, review_note = ? WHERE id = ?",
            (json.dumps(payload, ensure_ascii=False), admin["id"], ts, (body.note if body else "") or "", candidate_id),
        )
        db.commit()
    except ContentError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc))
    created = db.execute(f"SELECT * FROM {KIND_TABLE[kind]} WHERE id = ? AND deleted_at IS NULL", (item_id,)).fetchone()
    return {"approved": True, "item": admin_serialize(kind, created), "candidate": _candidate_payload(db.execute("SELECT * FROM content_candidates WHERE id = ?", (candidate_id,)).fetchone())}


@router.post("/candidates/{candidate_id}/reject")
def admin_reject_candidate(
    candidate_id: int,
    body: CandidateRejectBody | None = None,
    admin: sqlite3.Row = Depends(require_admin),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    row = db.execute("SELECT * FROM content_candidates WHERE id = ?", (candidate_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="候选稿不存在")
    if row["status"] != "pending":
        raise HTTPException(status_code=409, detail="该候选稿已被处理")
    db.execute(
        "UPDATE content_candidates SET status = 'rejected', reviewed_by = ?, reviewed_at = ?, review_note = ? WHERE id = ?",
        (admin["id"], now_iso(), (body.note if body else "") or "", candidate_id),
    )
    db.commit()
    return {"rejected": True, "candidate": _candidate_payload(db.execute("SELECT * FROM content_candidates WHERE id = ?", (candidate_id,)).fetchone())}
