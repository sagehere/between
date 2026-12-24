from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

import httpx

from .config import Settings
from .crypto import Cipher
from .spaces_service import active_membership
from .utc import now_iso, now_utc, parse_dt, to_iso

WECHAT_OAUTH_AUTHORIZE = "https://open.weixin.qq.com/connect/oauth2/authorize"
WECHAT_API = "https://api.weixin.qq.com"

CATEGORIES: list[dict[str, str]] = [
    {
        "key": "plan_action",
        "label": "计划待确认",
        "description": "有新的计划、计划被修改，或有参与者撤回确认。",
    },
    {
        "key": "plan_status",
        "label": "计划状态变化",
        "description": "计划被暂停、恢复、开始、结束或取消。",
    },
    {
        "key": "plan_reminder",
        "label": "临近计划提醒",
        "description": "已安排的共同计划临近开始时提醒。",
    },
    {
        "key": "shared_record",
        "label": "共同记录更新",
        "description": "有人把日记片段主动分享到共同时间线。",
    },
    {
        "key": "membership",
        "label": "成员变化",
        "description": "有成员加入或离开你所在的空间。",
    },
]
CATEGORY_KEYS = {item["key"] for item in CATEGORIES}
EVENT_LABELS = {
    "plan_created": "有一份计划等待你查看和确认",
    "plan_updated": "计划有了新版本，需要重新确认",
    "plan_action_changed": "有参与者撤回了计划确认",
    "plan_started": "计划已经开始",
    "plan_ready": "计划已完成开始前确认",
    "plan_agreed": "计划已商定",
    "plan_paused": "计划已暂停",
    "plan_resumed": "计划已恢复",
    "plan_cancelled": "计划已取消",
    "plan_ended": "计划已结束",
    "plan_reminder": "你参与的计划即将开始",
    "snapshot_shared": "有人分享了新的共同记录",
    "member_joined": "有成员加入了空间",
    "member_left": "有成员离开了空间",
    "membership_changed": "计划参与者发生变化，需要重新确认",
    "push_test": "微信通知连接成功",
}

_TOKEN_CACHE: dict[str, tuple[str, float]] = {}


class PushError(Exception):
    def __init__(self, message: str, *, transient: bool = True):
        super().__init__(message)
        self.message = message
        self.transient = transient


def category_list() -> list[dict[str, str]]:
    return [dict(item) for item in CATEGORIES]


def _http(settings: Settings) -> httpx.Client:
    return httpx.Client(
        timeout=settings.wechat_timeout,
        transport=settings.wechat_transport,
    )


def get_access_token(settings: Settings) -> str:
    key = settings.wechat_app_id
    cached = _TOKEN_CACHE.get(key)
    if cached and cached[1] > time.time() + 60:
        return cached[0]
    try:
        with _http(settings) as client:
            response = client.get(
                WECHAT_API + "/cgi-bin/token",
                params={
                    "grant_type": "client_credential",
                    "appid": settings.wechat_app_id,
                    "secret": settings.wechat_app_secret,
                },
            )
        data = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise PushError("微信服务暂时无法连接") from exc
    if response.status_code >= 400 or not data.get("access_token"):
        code = data.get("errcode")
        raise PushError(f"微信令牌获取失败（{code or response.status_code}）")
    token = str(data["access_token"])
    expires_in = int(data.get("expires_in") or 7200)
    _TOKEN_CACHE[key] = (token, time.time() + expires_in)
    return token


def send_template(
    settings: Settings,
    openid: str,
    *,
    category_label: str,
    event_label: str,
    url: str = "",
    title: str = "",
) -> None:
    if not settings.wechat_configured:
        raise PushError("微信服务尚未配置", transient=False)
    if not openid:
        raise PushError("没有微信绑定", transient=False)
    token = get_access_token(settings)

    def payload(access_token: str) -> httpx.Response:
        thing2 = (title.strip() if title.strip() else event_label)
        data = {
            "thing1": {"value": category_label[:20]},
            "thing2": {"value": thing2[:20]},
            "time3": {"value": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")},
        }
        body = {
            "touser": openid,
            "template_id": settings.wechat_template_id,
            "data": data,
        }
        if url:
            body["url"] = url
        with _http(settings) as client:
            return client.post(
                WECHAT_API + "/cgi-bin/message/template/send",
                params={"access_token": access_token},
                json=body,
            )

    try:
        response = payload(token)
        data = response.json()
        if data.get("errcode") in (40001, 42001):
            _TOKEN_CACHE.pop(settings.wechat_app_id, None)
            response = payload(get_access_token(settings))
            data = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise PushError("微信服务暂时无法连接") from exc
    if response.status_code >= 500 or data.get("errcode") in (-1, 45009, 45011):
        raise PushError("微信服务暂时不可用")
    if response.status_code >= 400 or data.get("errcode", 0) != 0:
        raise PushError(
            f"微信拒绝了这条通知（{data.get('errcode') or response.status_code}）",
            transient=False,
        )


def space_policy(db: sqlite3.Connection, space_id: int) -> dict[str, dict]:
    rows = {
        row["category"]: row
        for row in db.execute(
            "SELECT * FROM space_push_policies WHERE space_id = ?", (space_id,)
        ).fetchall()
    }
    return {
        item["key"]: {
            "allowed": bool(rows[item["key"]]["allowed"]) if item["key"] in rows else True,
            "allow_title": bool(rows[item["key"]]["allow_title"]) if item["key"] in rows else False,
        }
        for item in CATEGORIES
    }


def set_space_policy(
    db: sqlite3.Connection, space_id: int, user_id: int, values: dict[str, dict]
) -> None:
    ts = now_iso()
    current = space_policy(db, space_id)
    for category in CATEGORY_KEYS:
        value = values.get(category) if category in values else current[category]
        value = value or {}
        allowed = bool(value.get("allowed", True))
        allow_title = bool(value.get("allow_title", False)) and allowed
        db.execute(
            """
            INSERT INTO space_push_policies
                (space_id, category, allowed, allow_title, updated_by, updated_at)
            VALUES (?,?,?,?,?,?)
            ON CONFLICT(space_id, category) DO UPDATE SET
                allowed = excluded.allowed, allow_title = excluded.allow_title,
                updated_by = excluded.updated_by, updated_at = excluded.updated_at
            """,
            (space_id, category, 1 if allowed else 0, 1 if allow_title else 0, user_id, ts),
        )


def user_preferences(db: sqlite3.Connection, space_id: int, user_id: int) -> dict[str, dict]:
    rows = {
        row["category"]: row
        for row in db.execute(
            "SELECT * FROM user_push_preferences WHERE space_id = ? AND user_id = ?",
            (space_id, user_id),
        ).fetchall()
    }
    return {
        item["key"]: {
            "enabled": bool(rows[item["key"]]["enabled"]) if item["key"] in rows else False,
            "include_title": bool(rows[item["key"]]["include_title"]) if item["key"] in rows else False,
        }
        for item in CATEGORIES
    }


def set_user_preferences(
    db: sqlite3.Connection, space_id: int, user_id: int, values: dict[str, dict]
) -> None:
    ts = now_iso()
    current = user_preferences(db, space_id, user_id)
    for category in CATEGORY_KEYS:
        value = values.get(category) if category in values else current[category]
        value = value or {}
        enabled = bool(value.get("enabled", False))
        include_title = bool(value.get("include_title", False)) and enabled
        db.execute(
            """
            INSERT INTO user_push_preferences
                (space_id, user_id, category, enabled, include_title, updated_at)
            VALUES (?,?,?,?,?,?)
            ON CONFLICT(space_id, user_id, category) DO UPDATE SET
                enabled = excluded.enabled, include_title = excluded.include_title,
                updated_at = excluded.updated_at
            """,
            (space_id, user_id, category, 1 if enabled else 0, 1 if include_title else 0, ts),
        )


def notification_settings(db: sqlite3.Connection, user_id: int) -> dict:
    row = db.execute("SELECT * FROM notification_settings WHERE user_id = ?", (user_id,)).fetchone()
    return {
        "quiet_enabled": bool(row["quiet_enabled"]) if row else False,
        "quiet_start": row["quiet_start"] if row else "22:00",
        "quiet_end": row["quiet_end"] if row else "08:00",
    }


def set_notification_settings(
    db: sqlite3.Connection, user_id: int, *, quiet_enabled: bool, quiet_start: str, quiet_end: str
) -> dict:
    for value in (quiet_start, quiet_end):
        try:
            hour, minute = value.split(":")
            if not (0 <= int(hour) <= 23 and 0 <= int(minute) <= 59):
                raise ValueError
        except (ValueError, AttributeError):
            raise ValueError("免打扰时间格式应为 HH:MM")
    db.execute(
        """
        INSERT INTO notification_settings(user_id, quiet_enabled, quiet_start, quiet_end, updated_at)
        VALUES (?,?,?,?,?)
        ON CONFLICT(user_id) DO UPDATE SET quiet_enabled=excluded.quiet_enabled,
            quiet_start=excluded.quiet_start, quiet_end=excluded.quiet_end, updated_at=excluded.updated_at
        """,
        (user_id, 1 if quiet_enabled else 0, quiet_start, quiet_end, now_iso()),
    )
    db.commit()
    return notification_settings(db, user_id)


def _binding(db: sqlite3.Connection, user_id: int) -> sqlite3.Row | None:
    return db.execute(
        "SELECT * FROM wechat_bindings WHERE user_id = ? AND active = 1", (user_id,)
    ).fetchone()


def enqueue_event(
    db: sqlite3.Connection,
    cipher: Cipher,
    *,
    space_id: int,
    event_type: str,
    category: str,
    actor_id: int | None = None,
    resource_type: str = "",
    resource_id: str = "",
    title: str = "",
    dedupe_key: str,
    recipients: list[int] | None = None,
) -> int:
    if category not in CATEGORY_KEYS:
        return 0
    policy = space_policy(db, space_id)[category]
    if not policy["allowed"]:
        return 0
    recipients = recipients if recipients is not None else [
        row["user_id"]
        for row in db.execute(
            "SELECT user_id FROM space_memberships WHERE space_id = ? AND left_at IS NULL",
            (space_id,),
        ).fetchall()
    ]
    now = now_iso()
    created = 0
    for user_id in recipients:
        if actor_id is not None and int(user_id) == int(actor_id):
            continue
        if active_membership(db, space_id, int(user_id)) is None:
            continue
        pref = db.execute(
            "SELECT enabled, include_title FROM user_push_preferences WHERE space_id = ? AND user_id = ? AND category = ?",
            (space_id, user_id, category),
        ).fetchone()
        if pref is None or not pref["enabled"]:
            continue
        if _binding(db, int(user_id)) is None:
            continue
        stored_title = (
            cipher.encrypt_text(title[:120])
            if title and pref["include_title"] and policy["allow_title"]
            else ""
        )
        cur = db.execute(
            """
            INSERT OR IGNORE INTO notification_outbox
                (dedupe_key, space_id, user_id, event_type, category, resource_type, resource_id,
                 title_enc, status, next_attempt_at, created_at)
            VALUES (?,?,?,?,?,?,?,?, 'pending', ?, ?)
            """,
            (
                f"{dedupe_key}:{user_id}", space_id, user_id, event_type, category,
                resource_type, resource_id, stored_title, now, now,
            ),
        )
        created += cur.rowcount
    return created


def notify_plan(
    db: sqlite3.Connection,
    cipher: Cipher,
    plan: sqlite3.Row,
    event_type: str,
    category: str,
    actor_id: int | None,
    *,
    title: str = "",
    extra: str = "",
) -> int:
    participants = [
        row["user_id"]
        for row in db.execute(
            "SELECT user_id FROM plan_participants WHERE plan_id = ? AND left_at IS NULL",
            (plan["id"],),
        ).fetchall()
    ]
    return enqueue_event(
        db, cipher, space_id=int(plan["space_id"]), event_type=event_type,
        category=category, actor_id=actor_id, resource_type="plan",
        resource_id=plan["id"], title=title, recipients=participants,
        dedupe_key=f"{event_type}:{plan['id']}:{plan['version']}{(':' + extra) if extra else ''}",
    )


def _link(settings: Settings, row: sqlite3.Row) -> str:
    base = settings.public_base_url.rstrip("/")
    space = row["space_id"]
    if row["event_type"] == "push_test":
        return base + "/"
    if row["resource_type"] == "plan":
        return f"{base}/s/{space}/plans/{row['resource_id']}"
    if row["resource_type"] == "guide":
        return f"{base}/s/{space}/guides"
    if row["resource_type"] == "settings":
        return f"{base}/s/{space}/settings"
    if row["resource_type"] == "record":
        return f"{base}/s/{space}/records?tab=timeline"
    return f"{base}/s/{space}"


def _quiet_now(db: sqlite3.Connection, user_id: int, settings: Settings) -> bool:
    ns = notification_settings(db, user_id)
    if not ns["quiet_enabled"]:
        return False
    try:
        hour, minute = (int(part) for part in ns["quiet_start"].split(":"))
        end_hour, end_minute = (int(part) for part in ns["quiet_end"].split(":"))
    except ValueError:
        return False
    local = datetime.now(ZoneInfo(settings.timezone)).time()
    start_minutes = hour * 60 + minute
    end_minutes = end_hour * 60 + end_minute
    current = local.hour * 60 + local.minute
    if start_minutes == end_minutes:
        return False
    if start_minutes < end_minutes:
        return start_minutes <= current < end_minutes
    return current >= start_minutes or current < end_minutes


def _claim(db: sqlite3.Connection, now: str) -> list[sqlite3.Row]:
    db.execute("BEGIN IMMEDIATE")
    try:
        rows = db.execute(
            """
            SELECT * FROM notification_outbox
            WHERE status IN ('pending', 'sending') AND next_attempt_at <= ?
              AND (locked_until IS NULL OR locked_until <= ?)
            ORDER BY id LIMIT 20
            """,
            (now, now),
        ).fetchall()
        lock = to_iso(now_utc() + timedelta(minutes=3))
        for row in rows:
            db.execute(
                "UPDATE notification_outbox SET status = 'sending', locked_until = ? WHERE id = ?",
                (lock, row["id"]),
            )
        db.commit()
        return rows
    except Exception:
        db.rollback()
        raise


def _cancel(db: sqlite3.Connection, row_id: int, reason: str) -> None:
    db.execute(
        "UPDATE notification_outbox SET status='cancelled', last_error=?, title_enc='' WHERE id=?",
        (reason[:200], row_id),
    )


def dispatch_pending(
    db: sqlite3.Connection,
    settings: Settings,
    cipher: Cipher,
    *,
    limit_batches: int = 3,
) -> dict:
    if not settings.wechat_configured:
        return {"configured": False, "sent": 0, "failed": 0, "cancelled": 0}
    sent = failed = cancelled = 0
    for _ in range(limit_batches):
        rows = _claim(db, now_iso())
        if not rows:
            break
        for row in rows:
            space_id = int(row["space_id"])
            user_id = int(row["user_id"])
            pref = db.execute(
                "SELECT enabled, include_title FROM user_push_preferences WHERE space_id=? AND user_id=? AND category=?",
                (space_id, user_id, row["category"]),
            ).fetchone()
            policy = space_policy(db, space_id)[row["category"]]
            binding = _binding(db, user_id)
            if (
                active_membership(db, space_id, user_id) is None
                or not policy["allowed"]
                or pref is None or not pref["enabled"]
                or binding is None
            ):
                _cancel(db, row["id"], "接收条件已撤回")
                cancelled += 1
                continue
            if _quiet_now(db, user_id, settings):
                db.execute(
                    "UPDATE notification_outbox SET status='pending', next_attempt_at=?, locked_until=NULL WHERE id=?",
                    (to_iso(now_utc() + timedelta(minutes=30)), row["id"]),
                )
                cancelled += 1
                continue
            title = (
                cipher.decrypt_text(row["title_enc"])
                if row["title_enc"] and pref["include_title"] and policy["allow_title"]
                else ""
            )
            label = next((c["label"] for c in CATEGORIES if c["key"] == row["category"]), "空间通知")
            try:
                openid = cipher.decrypt_text(binding["openid_enc"])
                send_template(
                    settings, openid, category_label=label,
                    event_label=EVENT_LABELS.get(row["event_type"], "有新的空间动态"),
                    url=_link(settings, row), title=title,
                )
            except PushError as exc:
                attempts = int(row["attempts"]) + 1
                permanent = (not exc.transient) or attempts >= 5
                if permanent:
                    db.execute(
                        "UPDATE notification_outbox SET status='failed', attempts=?, locked_until=NULL, title_enc='', last_error=? WHERE id=?",
                        (attempts, exc.message[:200], row["id"]),
                    )
                    failed += 1
                else:
                    backoff = min(3600, 60 * (2 ** (attempts - 1)))
                    db.execute(
                        "UPDATE notification_outbox SET status='pending', attempts=?, next_attempt_at=?, locked_until=NULL, last_error=? WHERE id=?",
                        (attempts, to_iso(now_utc() + timedelta(seconds=backoff)), exc.message[:200], row["id"]),
                    )
                continue
            db.execute(
                "UPDATE notification_outbox SET status='sent', attempts=attempts+1, sent_at=?, locked_until=NULL, title_enc='', last_error='' WHERE id=?",
                (now_iso(), row["id"]),
            )
            sent += 1
        db.commit()
    return {"configured": True, "sent": sent, "failed": failed, "cancelled": cancelled}


def enqueue_due_reminders(db: sqlite3.Connection, cipher: Cipher, settings: Settings) -> int:
    now = now_utc()
    end = now + timedelta(hours=1)
    rows = db.execute(
        """
        SELECT p.* FROM plans p
        WHERE p.lifecycle = 'active' AND p.started_at IS NULL
          AND p.scheduled_at IS NOT NULL AND p.scheduled_at >= ? AND p.scheduled_at <= ?
        """,
        (to_iso(now), to_iso(end)),
    ).fetchall()
    created = 0
    for plan in rows:
        try:
            title = cipher.decrypt_text(plan["title_enc"])
        except Exception:
            title = ""
        created += enqueue_event(
            db, cipher, space_id=int(plan["space_id"]), event_type="plan_reminder",
            category="plan_reminder", resource_type="plan", resource_id=plan["id"],
            title=title, dedupe_key=f"plan_reminder:{plan['id']}:{plan['version']}:{plan['scheduled_at']}",
        )
    db.commit()
    return created


def notification_tick(settings: Settings) -> dict:
    from .db import connect

    db = connect(settings.db_path)
    try:
        cipher = Cipher(settings.encryption_key)
        enqueue_due_reminders(db, cipher, settings)
        return dispatch_pending(db, settings, cipher)
    finally:
        db.close()


def new_oauth_state() -> str:
    return secrets.token_urlsafe(32)


def oauth_state_hash(state: str) -> str:
    return hashlib.sha256(state.encode()).hexdigest()


def oauth_url(settings: Settings, state: str) -> str:
    query = urlencode(
        {
            "appid": settings.wechat_app_id,
            "redirect_uri": settings.wechat_redirect_uri,
            "response_type": "code",
            "scope": "snsapi_base",
            "state": state,
        }
    )
    return f"{WECHAT_OAUTH_AUTHORIZE}?{query}#wechat_redirect"


def exchange_code(settings: Settings, code: str) -> str:
    try:
        with _http(settings) as client:
            response = client.get(
                WECHAT_API + "/sns/oauth2/access_token",
                params={
                    "appid": settings.wechat_app_id,
                    "secret": settings.wechat_app_secret,
                    "code": code,
                    "grant_type": "authorization_code",
                },
            )
        data = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise PushError("无法完成微信授权") from exc
    if not data.get("openid"):
        raise PushError("微信授权未返回身份，请重试", transient=False)
    return str(data["openid"])
