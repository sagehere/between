from __future__ import annotations

import sqlite3
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from ..config import Settings
from ..crypto import Cipher
from ..deps import (
    _session_account,
    get_cipher,
    get_current_account,
    get_current_user,
    get_db,
    get_settings,
    require_space_owner,
)
from ..push_service import (
    PushError,
    category_list,
    enqueue_event,
    exchange_code,
    new_oauth_state,
    notification_settings,
    oauth_state_hash,
    oauth_url,
    send_template,
    set_notification_settings,
    set_space_policy,
    set_user_preferences,
    space_policy,
    user_preferences,
)
from ..utc import now_iso, now_utc, to_iso

account_router = APIRouter(prefix="/api/push", tags=["push"])
space_router = APIRouter(prefix="/notifications", tags=["notifications"])


class NotificationSettingsBody(BaseModel):
    quiet_enabled: bool = False
    quiet_start: str = "22:00"
    quiet_end: str = "08:00"


class PreferenceValue(BaseModel):
    enabled: bool = False
    include_title: bool = False


class PreferencesBody(BaseModel):
    preferences: dict[str, PreferenceValue] = {}


class PolicyValue(BaseModel):
    allowed: bool = True
    allow_title: bool = False


class PolicyBody(BaseModel):
    policies: dict[str, PolicyValue] = {}


def _bound(db: sqlite3.Connection, user_id: int) -> bool:
    return db.execute(
        "SELECT 1 FROM wechat_bindings WHERE user_id = ? AND active = 1", (user_id,)
    ).fetchone() is not None


@account_router.get("/status")
def push_status(
    account: dict = Depends(get_current_account),
    db: sqlite3.Connection = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    return {
        "configured": settings.wechat_configured,
        "bound": _bound(db, int(account["id"])),
        "provider": "微信公众号服务号模板消息",
        "timezone": settings.timezone,
        "message": (
            "微信服务已配置，可授权绑定。"
            if settings.wechat_configured
            else "微信服务尚未配置；站内功能不受影响。"
        ),
        "settings": notification_settings(db, int(account["id"])),
    }


@account_router.post("/wechat/bind")
def wechat_bind_start(
    account: dict = Depends(get_current_account),
    db: sqlite3.Connection = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    if not settings.wechat_configured:
        raise HTTPException(status_code=503, detail="微信服务尚未配置")
    state = new_oauth_state()
    now = now_utc()
    db.execute(
        "INSERT INTO wechat_oauth_states(state_hash, user_id, created_at, expires_at) VALUES (?,?,?,?)",
        (
            oauth_state_hash(state), account["id"], now_iso(),
            to_iso(now + timedelta(minutes=10)),
        ),
    )
    db.commit()
    return {"authorize_url": oauth_url(settings, state)}


@account_router.get("/wechat/callback")
def wechat_bind_callback(
    request: Request,
    code: str = "",
    state: str = "",
    db: sqlite3.Connection = Depends(get_db),
    cipher: Cipher = Depends(get_cipher),
    settings: Settings = Depends(get_settings),
) -> RedirectResponse:
    base = settings.public_base_url.rstrip("/") or ""
    def redirect(result: str) -> RedirectResponse:
        return RedirectResponse(base + f"/account?wechat={result}", status_code=302)

    if not settings.wechat_configured:
        return redirect("unconfigured")
    browsing_account = _session_account(request)
    row = db.execute(
        "SELECT * FROM wechat_oauth_states WHERE state_hash = ?", (oauth_state_hash(state or ""),)
    ).fetchone()
    if (
        row is None
        or row["used_at"] is not None
        or row["expires_at"] <= now_iso()
        or browsing_account is None
        or int(browsing_account["id"]) != int(row["user_id"])
    ):
        return redirect("invalid")
    db.execute(
        "UPDATE wechat_oauth_states SET used_at = ? WHERE state_hash = ?",
        (now_iso(), row["state_hash"]),
    )
    db.commit()
    if not code:
        return redirect("cancelled")
    try:
        openid = exchange_code(settings, code)
    except PushError:
        return redirect("error")
    ts = now_iso()
    db.execute(
        """
        INSERT INTO wechat_bindings(user_id, openid_enc, active, bound_at, updated_at)
        VALUES (?,?,1,?,?)
        ON CONFLICT(user_id) DO UPDATE SET openid_enc = excluded.openid_enc, active = 1,
            bound_at = excluded.bound_at, updated_at = excluded.updated_at
        """,
        (row["user_id"], cipher.encrypt_text(openid), ts, ts),
    )
    db.commit()
    return redirect("bound")


@account_router.post("/wechat/unbind")
def wechat_unbind(
    account: dict = Depends(get_current_account),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    db.execute(
        "UPDATE wechat_bindings SET active = 0, updated_at = ? WHERE user_id = ?",
        (now_iso(), account["id"]),
    )
    db.execute(
        "UPDATE notification_outbox SET status = 'cancelled', title_enc = '', last_error = '已解绑微信' "
        "WHERE user_id = ? AND status IN ('pending', 'sending')",
        (account["id"],),
    )
    db.commit()
    return {"ok": True}


@account_router.post("/wechat/test")
def wechat_test(
    account: dict = Depends(get_current_account),
    db: sqlite3.Connection = Depends(get_db),
    cipher: Cipher = Depends(get_cipher),
    settings: Settings = Depends(get_settings),
) -> dict:
    if not settings.wechat_configured:
        raise HTTPException(status_code=503, detail="微信服务尚未配置")
    binding = db.execute(
        "SELECT * FROM wechat_bindings WHERE user_id = ? AND active = 1", (account["id"],)
    ).fetchone()
    if binding is None:
        raise HTTPException(status_code=409, detail="请先绑定微信")
    try:
        send_template(
            settings, cipher.decrypt_text(binding["openid_enc"]),
            category_label="之间通知测试", event_label="连接成功",
            url=(settings.public_base_url.rstrip("/") + "/me"),
        )
    except PushError as exc:
        raise HTTPException(status_code=503 if exc.transient else 422, detail=exc.message)
    return {"ok": True}


@account_router.put("/settings")
def update_notification_settings(
    body: NotificationSettingsBody,
    account: dict = Depends(get_current_account),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    try:
        result = set_notification_settings(
            db, int(account["id"]), quiet_enabled=body.quiet_enabled,
            quiet_start=body.quiet_start, quiet_end=body.quiet_end,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return result


@space_router.get("")
def get_notification_choices(
    user: dict = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    space_id = int(user["space_id"])
    policy = space_policy(db, space_id)
    prefs = user_preferences(db, space_id, int(user["id"]))
    categories = []
    for item in category_list():
        key = item["key"]
        categories.append(
            {
                **item,
                "owner_allowed": policy[key]["allowed"],
                "allow_title": policy[key]["allow_title"],
                "enabled": prefs[key]["enabled"],
                "include_title": prefs[key]["include_title"],
            }
        )
    return {
        "categories": categories,
        "quiet": notification_settings(db, int(user["id"])),
        "wechat_configured": settings.wechat_configured,
        "wechat_bound": _bound(db, int(user["id"])),
        "note": "推送默认关闭。通知只包含通用提示和进入站点的链接，不包含日记、复盘、偏好、指导正文或计划边界。",
    }


@space_router.put("/preferences")
def update_preferences(
    body: PreferencesBody,
    user: dict = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    values = {key: value.model_dump() for key, value in body.preferences.items()}
    set_user_preferences(db, int(user["space_id"]), int(user["id"]), values)
    db.commit()
    return get_notification_choices(user, db, settings)


@space_router.put("/policy")
def update_policy(
    body: PolicyBody,
    user: dict = Depends(require_space_owner),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    values = {key: value.model_dump() for key, value in body.policies.items()}
    set_space_policy(db, int(user["space_id"]), int(user["id"]), values)
    # A newly disallowed category also cancels unsent jobs rather than keeping
    # a queue of notifications the owner just revoked.
    for key, value in values.items():
        if not value.get("allowed", True):
            db.execute(
                "UPDATE notification_outbox SET status='cancelled', title_enc='', last_error='空间策略已关闭此类别' "
                "WHERE space_id = ? AND category = ? AND status IN ('pending', 'sending')",
                (user["space_id"], key),
            )
    db.commit()
    policy = space_policy(db, int(user["space_id"]))
    return {"policies": policy}
