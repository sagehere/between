from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from .. import ai, ai_quota
from ..config import Settings
from ..crypto import Cipher
from ..deps import get_cipher, get_current_user, get_db, get_ai_settings
from ..services import jloads

router = APIRouter(prefix="/ai", tags=["ai"])


class ConsentBody(BaseModel):
    allowed: bool


class ChatBody(BaseModel):
    message: str
    prior_questions: list[str] = Field(default_factory=list, max_length=6)


class NoteBody(BaseModel):
    note: str = ""


class FocusBody(BaseModel):
    focus: str = ""


class PlanDraftBody(BaseModel):
    topic_id: str | None = None
    wishes: str = ""


def _raise_ai(exc: ai.AIUnavailable):
    if isinstance(exc, ai.AITimeout):
        raise HTTPException(status_code=504, detail=exc.message)
    if isinstance(exc, ai.AIBadResponse):
        raise HTTPException(status_code=502, detail=exc.message)
    raise HTTPException(status_code=503, detail=exc.message)


@router.get("/consents")
def get_consents(
    user: sqlite3.Row = Depends(get_current_user), db: sqlite3.Connection = Depends(get_db)
) -> dict:
    return ai.consent_overview(db, user)


@router.put("/consents/{category}")
def update_consent(
    category: str,
    body: ConsentBody,
    user: sqlite3.Row = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    if category not in ai.CATEGORY_MAP:
        raise HTTPException(status_code=404, detail="未知的授权类别")
    ai.set_consent(db, user["id"], user["space_id"], category, body.allowed)
    return ai.consent_overview(db, user)


@router.get("/status")
def ai_status(
    user: sqlite3.Row = Depends(get_current_user), settings: Settings = Depends(get_ai_settings),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    quota = ai_quota.quotas(db, settings.timezone, user["id"])[0]
    return {
        "quota": {"daily_limit": quota["daily_limit"], "remaining": max(0, quota["daily_limit"] - quota["used"]),
                  "timezone": settings.timezone},
        "configured": settings.ai_configured,
        "model": settings.ai_model if settings.ai_configured else None,
        "timeout_seconds": settings.ai_timeout,
        "message": "AI 接口已配置" if settings.ai_configured else "AI 接口未配置；所有不使用 AI 的功能均可正常使用。",
    }


@router.post("/chat")
def ai_chat(
    body: ChatBody,
    user: sqlite3.Row = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
    cipher: Cipher = Depends(get_cipher),
    settings: Settings = Depends(get_ai_settings),
) -> dict:
    message = (body.message or "").strip()
    if not message:
        raise HTTPException(status_code=422, detail="请输入想聊的内容")
    try:
        return ai.feature_chat(db, cipher, settings, user, message, body.prior_questions)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except ai.AIUnavailable as exc:
        _raise_ai(exc)


@router.post("/recommend")
def ai_recommend(
    body: NoteBody,
    user: sqlite3.Row = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
    cipher: Cipher = Depends(get_cipher),
    settings: Settings = Depends(get_ai_settings),
) -> dict:
    try:
        return ai.feature_recommend(db, cipher, settings, user, body.note or "")
    except ai.AIUnavailable as exc:
        _raise_ai(exc)


@router.post("/summary")
def ai_summary(
    body: FocusBody,
    user: sqlite3.Row = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
    cipher: Cipher = Depends(get_cipher),
    settings: Settings = Depends(get_ai_settings),
) -> dict:
    try:
        return ai.feature_summary(db, cipher, settings, user, body.focus or "")
    except ai.AIUnavailable as exc:
        _raise_ai(exc)


@router.post("/plan-draft")
def ai_plan_draft(
    body: PlanDraftBody,
    user: sqlite3.Row = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
    cipher: Cipher = Depends(get_cipher),
    settings: Settings = Depends(get_ai_settings),
) -> dict:
    try:
        return ai.feature_plan_draft(db, cipher, settings, user, body.model_dump())
    except ai.AIUnavailable as exc:
        _raise_ai(exc)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
