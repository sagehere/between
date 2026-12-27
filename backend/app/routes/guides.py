from __future__ import annotations

import json
import sqlite3

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .. import ai
from ..config import Settings
from ..crypto import Cipher
from ..deps import get_cipher, get_current_user, get_db, get_ai_settings
from ..guides_service import generate, target_preview
from ..library import get_visible_creative, get_visible_topic
from ..utc import now_iso, parse_dt

router = APIRouter(prefix="/guides", tags=["guides"])


class GenerateBody(BaseModel):
    target_kind: str
    target_id: str
    notes: str = Field(default="", max_length=1500)


def _row_or_404(
    db: sqlite3.Connection, user: dict, guide_id: str
) -> sqlite3.Row:
    row = db.execute("SELECT * FROM play_guides WHERE id = ?", (guide_id,)).fetchone()
    if row is None or int(row["space_id"]) != int(user["space_id"]):
        raise HTTPException(status_code=404, detail="指导不存在")
    joined = parse_dt(user["joined_at"])
    if int(row["created_by"]) == int(user["id"]):
        if parse_dt(row["created_at"]) < joined:
            raise HTTPException(status_code=404, detail="指导不存在")
    elif row["shared_at"] is None or parse_dt(row["shared_at"]) < joined:
        raise HTTPException(status_code=404, detail="指导不存在")
    return row


def _payload(cipher: Cipher, row: sqlite3.Row, user: dict, db: sqlite3.Connection) -> dict:
    body = cipher.decrypt_json(row["body_enc"])
    target = (
        get_visible_topic(db, int(user["space_id"]), row["target_id"])
        if row["target_kind"] == "topic"
        else get_visible_creative(db, int(user["space_id"]), row["target_id"])
    )
    return {
        "id": row["id"],
        "title": cipher.decrypt_text(row["title_enc"]),
        "target_kind": row["target_kind"],
        "target_id": row["target_id"],
        "target_title": cipher.decrypt_text(row["target_title_enc"]),
        "target_available": target is not None,
        "body": body,
        "ai_generated": True,
        "model": row["model"],
        "created_at": row["created_at"],
        "shared_at": row["shared_at"],
        "author_id": row["created_by"],
        "mine": int(row["created_by"]) == int(user["id"]),
        "disclaimer": "这是 AI 生成的参考，未经人工审核，不能保证安全，也不构成同意或计划确认。",
    }


@router.get("")
def list_guides(
    user: dict = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
    cipher: Cipher = Depends(get_cipher),
) -> dict:
    rows = db.execute(
        """
        SELECT g.*, u.display_name AS author_name
        FROM play_guides g JOIN users u ON u.id = g.created_by
        WHERE g.space_id = ?
          AND (
              (g.created_by = ? AND julianday(g.created_at) >= julianday(?))
              OR (g.shared_at IS NOT NULL AND julianday(g.shared_at) >= julianday(?))
          )
        ORDER BY g.created_at DESC
        """,
        (user["space_id"], user["id"], user["joined_at"], user["joined_at"]),
    ).fetchall()
    items = []
    for row in rows:
        body = cipher.decrypt_json(row["body_enc"])
        items.append(
            {
                "id": row["id"],
                "title": cipher.decrypt_text(row["title_enc"]),
                "summary": body.get("summary", ""),
                "target_kind": row["target_kind"],
                "target_id": row["target_id"],
                "target_title": cipher.decrypt_text(row["target_title_enc"]),
                "created_at": row["created_at"],
                "shared_at": row["shared_at"],
                "author_id": row["created_by"],
                "author_name": row["author_name"],
                "mine": int(row["created_by"]) == int(user["id"]),
                "ai_generated": True,
            }
        )
    return {
        "items": items,
        "note": "指导默认仅自己可见；只有你整篇分享后，分享时已在空间的其他成员才能看到。",
    }


@router.get("/preview")
def preview_target(
    target_kind: str,
    target_id: str,
    user: dict = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    try:
        return target_preview(db, user, target_kind, target_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("")
def create_guide(
    body: GenerateBody,
    user: dict = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
    cipher: Cipher = Depends(get_cipher),
    settings: Settings = Depends(get_ai_settings),
) -> dict:
    try:
        result = generate(
            db, cipher, settings, user,
            target_kind=body.target_kind, target_id=body.target_id, notes=body.notes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except ai.AITimeout as exc:
        raise HTTPException(status_code=504, detail=exc.message)
    except ai.AIBadResponse as exc:
        raise HTTPException(status_code=502, detail=exc.message)
    except ai.AIUnavailable as exc:
        raise HTTPException(status_code=503, detail=exc.message)
    return result


@router.get("/{guide_id}")
def get_guide(
    guide_id: str,
    user: dict = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
    cipher: Cipher = Depends(get_cipher),
) -> dict:
    row = _row_or_404(db, user, guide_id)
    data = _payload(cipher, row, user, db)
    author = db.execute("SELECT display_name FROM users WHERE id = ?", (row["created_by"],)).fetchone()
    data["author_name"] = author["display_name"] if author else ""
    return data


@router.post("/{guide_id}/share")
def share_guide(
    guide_id: str,
    user: dict = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    row = _row_or_404(db, user, guide_id)
    if int(row["created_by"]) != int(user["id"]):
        raise HTTPException(status_code=403, detail="只有作者可以分享这篇指导")
    ts = now_iso()
    db.execute("UPDATE play_guides SET shared_at = ? WHERE id = ?", (ts, guide_id))
    db.commit()
    return {"id": guide_id, "shared_at": ts}


@router.delete("/{guide_id}/share")
def unshare_guide(
    guide_id: str,
    user: dict = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    row = _row_or_404(db, user, guide_id)
    if int(row["created_by"]) != int(user["id"]):
        raise HTTPException(status_code=403, detail="只有作者可以撤回分享")
    db.execute("UPDATE play_guides SET shared_at = NULL WHERE id = ?", (guide_id,))
    db.commit()
    return {"ok": True}


@router.delete("/{guide_id}")
def delete_guide(
    guide_id: str,
    user: dict = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    row = _row_or_404(db, user, guide_id)
    if int(row["created_by"]) != int(user["id"]):
        raise HTTPException(status_code=403, detail="只有作者可以删除这篇指导")
    db.execute("DELETE FROM play_guides WHERE id = ?", (guide_id,))
    db.commit()
    return {"ok": True}
