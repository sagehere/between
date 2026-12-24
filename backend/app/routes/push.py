from __future__ import annotations

import sqlite3
import secrets
import time
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .. import channels
from ..channels import Channel, CHANNELS
from ..security import hash_token
from ..deps import (
    require_admin,
    get_cipher,
    get_current_account,
    get_current_user,
    get_db,
    get_settings,
    require_space_owner,
)
from ..push_service import (
    category_list,
    notification_settings,
    set_notification_settings,
    set_space_policy,
    set_user_preferences,
    space_policy,
    user_preferences,
)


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
    preferences: dict[Channel, dict[str, PreferenceValue]]


class PolicyValue(BaseModel):
    allowed: bool = True
    allow_title: bool = False


class PolicyBody(BaseModel):
    policies: dict[str, PolicyValue] = {}


class AdminConfig(BaseModel):
    mode: Literal["env", "admin", "off"]
    token: str = Field(default="", max_length=256)
    secret: str = Field(default="", max_length=512)


def cancel(db, channel, uid=None):
    db.execute("""UPDATE notification_outbox SET status='cancelled', title_enc=''
                  WHERE channel=? AND (? IS NULL OR user_id=?) AND status IN ('pending','sending')""",
               (channel, uid, uid))


@account_router.get("/admin")
def admin_status(admin=Depends(require_admin), db=Depends(get_db), settings=Depends(get_settings),
                 cipher=Depends(get_cipher)):
    result = {}
    for channel in CHANNELS:
        cfg = channels.resolve(db, settings, cipher, channel)
        result[channel] = {"mode": cfg.mode, "configured": cfg.ready}
    return result


@account_router.put("/admin/{channel}")
def configure(channel: Channel, body: AdminConfig, admin=Depends(require_admin), db=Depends(get_db),
              settings=Depends(get_settings), cipher=Depends(get_cipher)):
    previous = channels.resolve(db, settings, cipher, channel)
    if body.mode == "env":
        db.execute("DELETE FROM push_config WHERE channel=?", (channel,))
    else:
        values = {"token": body.token.strip(), "secret": body.secret.strip()} if body.mode == "admin" else {"token": ""}
        if body.mode == "admin" and not channels.Config(channel, body.mode, **values).ready:
            raise HTTPException(422, "请提供完整有效的渠道凭据")
        db.execute("INSERT OR REPLACE INTO push_config VALUES (?,?,?)",
                   (channel, body.mode, cipher.encrypt_json(values)))
    cfg = channels.resolve(db, settings, cipher, channel)
    if not cfg.ready or cfg.sender != previous.sender:
        cancel(db, channel)
        if not cfg.ready:
            db.execute("UPDATE push_bindings SET active=0 WHERE channel=?", (channel,))
        db.execute("DELETE FROM push_requests WHERE channel=?", (channel,))
        if cfg.ready:
            db.execute("DELETE FROM push_bindings WHERE channel=? AND sender<>?", (channel, cfg.sender))
    db.commit()
    return admin_status(admin, db, settings, cipher)


@account_router.post("/admin/{channel}/test")
def check_channel(channel: Channel, admin=Depends(require_admin), db=Depends(get_db),
                  settings=Depends(get_settings), cipher=Depends(get_cipher)):
    cfg = channels.resolve(db, settings, cipher, channel)
    if not cfg.ready:
        raise HTTPException(409, "渠道尚未配置或已停用")
    if channel == "telegram":
        channels.telegram(settings, cfg, "getMe")
        if channels.telegram(settings, cfg, "getWebhookInfo").get("url"):
            raise HTTPException(409, "机器人已设置 Webhook，请换用专用机器人")
    else:
        channels.access_key(settings, cfg, refresh=True)
    return {"ok": True}


@account_router.get("/status")
def push_status(account=Depends(get_current_account), db=Depends(get_db), settings=Depends(get_settings),
                cipher=Depends(get_cipher)):
    result = {}
    for channel in CHANNELS:
        cfg = channels.resolve(db, settings, cipher, channel)
        row = channels.binding(db, account["id"], channel, cfg, cipher)
        result[channel] = {"configured": cfg.ready, "bound": bool(row), "enabled": bool(row and row["active"])}
    return {"channels": result, "timezone": settings.timezone, "settings": notification_settings(db, account["id"])}


@account_router.post("/pushplus/callback")
def callback(body: dict | None = None, db=Depends(get_db), settings=Depends(get_settings), cipher=Depends(get_cipher)):
    if body and body.get("event") == "add_friend":
        cfg = channels.resolve(db, settings, cipher, "pushplus")
        info = body.get("friendInfo")
        if isinstance(info, dict) and isinstance(info.get("token"), str) and isinstance(body.get("qrCode"), str):
            channels.challenge(db, settings, cipher, cfg, body["qrCode"], info["token"])
    return {"code": 200, "msg": "success"}


class ExistingFriend(BaseModel):
    request_id: str = Field(pattern=r"^[a-f0-9]{12}$")
    friend_token: str = Field(pattern=r"^[A-Za-z0-9_-]{32}$")


@account_router.post("/admin/pushplus/friend")
def existing_friend(body: ExistingFriend, admin=Depends(require_admin), db=Depends(get_db),
                    settings=Depends(get_settings), cipher=Depends(get_cipher)):
    cfg = channels.resolve(db, settings, cipher, "pushplus")
    rows = db.execute(
        """SELECT state_hash FROM push_requests WHERE channel='pushplus' AND sender=?
           AND substr(state_hash,1,12)=? AND expires>? AND code_hash IS NULL""",
        (cfg.sender, body.request_id, time.time()),
    ).fetchall()
    if not cfg.ready or len(rows) != 1 or not channels.send_challenge(
        db, settings, cipher, cfg, rows[0]["state_hash"], body.friend_token
    ):
        raise HTTPException(409, "申请编号无效、已过期或验证码已发送，请核对当前绑定申请")
    return {"ok": True}


@account_router.post("/{channel}/bind")
def start(channel: Channel, existing: bool = False, owner: bool = False,
          account=Depends(get_current_account), db=Depends(get_db),
          settings=Depends(get_settings), cipher=Depends(get_cipher)):
    if owner:
        require_admin(account)
        if channel != "pushplus" or existing:
            raise HTTPException(422, "本人绑定仅支持 PushPlus，不能与好友绑定同时使用")
    cfg = channels.resolve(db, settings, cipher, channel)
    uid = account["id"]
    if not cfg.ready or channels.binding(db, uid, channel, cfg, cipher):
        raise HTTPException(409, "渠道未配置或已经绑定")
    state = secrets.token_hex(16)
    now = int(time.time())
    changed = db.execute("""INSERT INTO push_requests(user_id,channel,sender,state_hash,expires)
        VALUES(?,?,?,?,?) ON CONFLICT(user_id,channel) DO UPDATE SET
        sender=excluded.sender,state_hash=excluded.state_hash,expires=excluded.expires,
        target_enc=NULL,code_hash=NULL,attempts=0 WHERE expires<=?""",
        (uid, channel, cfg.sender, hash_token(state), now+600, now+570)).rowcount
    if not changed:
        raise HTTPException(429, "请间隔 30 秒再申请绑定")
    db.commit()
    if owner:
        if not channels.send_challenge(db, settings, cipher, cfg, hash_token(state), channels.OWNER):
            raise HTTPException(409, "申请已失效，请重新绑定")
        return {"owner": True}
    if channel == "pushplus":
        return {"request_id": hash_token(state)[:12],
                "url": "" if existing else channels.bind_url(settings, cfg, state)}
    return {"url": channels.bind_url(settings, cfg, state)}


class Verification(BaseModel):
    code: str = Field(pattern=r"^[0-9]{6}$")


@account_router.post("/{channel}/verify")
def verify(channel: Channel, body: Verification, account=Depends(get_current_account), db=Depends(get_db),
           settings=Depends(get_settings), cipher=Depends(get_cipher)):
    uid = account["id"]
    db.execute("BEGIN IMMEDIATE")
    cfg = channels.resolve(db, settings, cipher, channel)
    row = db.execute("""SELECT * FROM push_requests WHERE user_id=? AND channel=? AND sender=?
                        AND expires>? AND attempts<5 AND code_hash IS NOT NULL""",
                     (uid, channel, cfg.sender, time.time())).fetchone()
    if not cfg.ready or not row:
        raise HTTPException(409, "请先获取验证码，过期后请重新绑定")
    if channel == "pushplus" and cipher.decrypt_text(row["target_enc"]) == channels.OWNER:
        require_admin(account)
    if not secrets.compare_digest(row["code_hash"], hash_token(row["state_hash"] + body.code)):
        db.execute("UPDATE push_requests SET attempts=attempts+1 WHERE state_hash=?", (row["state_hash"],))
        db.commit()
        raise HTTPException(422, "验证码错误")
    if channels.binding(db, uid, channel, cfg, cipher):
        raise HTTPException(409, "请先解除原绑定")
    cancel(db, channel, uid)
    db.execute("INSERT OR REPLACE INTO push_bindings VALUES (?,?,?,?,1)",
               (uid, channel, cfg.sender, row["target_enc"]))
    db.execute("DELETE FROM push_requests WHERE state_hash=?", (row["state_hash"],))
    db.commit()
    return {"ok": True}


@account_router.post("/{channel}/{action}")
def manage(channel: Channel, action: Literal["enable", "disable", "unbind", "test"],
           account=Depends(get_current_account), db=Depends(get_db),
           settings=Depends(get_settings), cipher=Depends(get_cipher)):
    uid = account["id"]
    cfg = channels.resolve(db, settings, cipher, channel)
    row = channels.binding(db, uid, channel, cfg, cipher)
    if action == "unbind":
        db.execute("DELETE FROM push_bindings WHERE user_id=? AND channel=?", (uid, channel))
        db.execute("DELETE FROM push_requests WHERE user_id=? AND channel=?", (uid, channel))
    elif not row:
        raise HTTPException(409, "请先绑定渠道")
    elif action == "test":
        channels.send(settings, cfg, cipher.decrypt_text(row["target_enc"]), "通知测试", "连接成功")
    else:
        db.execute("UPDATE push_bindings SET active=? WHERE user_id=? AND channel=?",
                   (action == "enable", uid, channel))
    if action in ("unbind", "disable"):
        cancel(db, channel, uid)
    db.commit()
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
) -> dict:
    space_id = int(user["space_id"])
    policy = space_policy(db, space_id)
    categories = []
    for item in category_list():
        key = item["key"]
        categories.append(
            {
                **item,
                "owner_allowed": policy[key]["allowed"],
                "allow_title": policy[key]["allow_title"],
            }
        )
    return {
        "categories": categories,
        "quiet": notification_settings(db, int(user["id"])),
        "preferences": {c: user_preferences(db, space_id, int(user["id"]), c) for c in CHANNELS},
        "note": "推送默认关闭。通知只包含通用提示和进入站点的链接，不包含日记、复盘、偏好、指导正文或计划边界。",
    }


@space_router.put("/preferences")
def update_preferences(
    body: PreferencesBody,
    user: dict = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    for channel, prefs in body.preferences.items():
        values = {key: value.model_dump() for key, value in prefs.items()}
        set_user_preferences(db, int(user["space_id"]), int(user["id"]), channel, values)
    db.commit()
    return get_notification_choices(user, db)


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
