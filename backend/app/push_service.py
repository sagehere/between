from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from . import channels
from .channels import PushError
from .config import Settings
from .crypto import Cipher
from .services import active_participant_ids
from .spaces_service import active_membership
from .utc import now_iso, now_utc, to_iso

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
        "description": "收到日记分享、评论或回复。",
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
    "diary_comment": "你的日记收到新评论",
    "diary_reply": "日记评论有新回复",
    "snapshot_shared": "有人分享了新的共同记录",
    "member_joined": "有成员加入了空间",
    "member_left": "有成员离开了空间",
    "membership_changed": "计划参与者发生变化，需要重新确认",
    "push_test": "通知连接成功",
}

def category_list() -> list[dict[str, str]]:
    return [dict(item) for item in CATEGORIES]


def space_policy(db: sqlite3.Connection, space_id: int) -> dict[str, dict]:
    rows = {
        row["category"]: row
        for row in db.execute(
            "SELECT * FROM space_push_policies WHERE space_id = ?", (space_id,)
        ).fetchall()
    }
    return {
        item["key"]: {
            "detail": rows[item["key"]]["detail"] if item["key"] in rows else 0,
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
        detail = value["detail"] if value.get("detail") is not None else current[category]["detail"]
        allowed = bool(value.get("allowed", True))
        allow_title = bool(value.get("allow_title", False)) and allowed
        db.execute(
            """
            INSERT INTO space_push_policies
                (space_id, category, allowed, allow_title, updated_by, updated_at, detail)
            VALUES (?,?,?,?,?,?,?)
            ON CONFLICT(space_id, category) DO UPDATE SET
                allowed = excluded.allowed, allow_title = excluded.allow_title, detail=excluded.detail,
                updated_by = excluded.updated_by, updated_at = excluded.updated_at
            """,
            (space_id, category, 1 if allowed else 0, 1 if allow_title else 0, user_id, ts, detail),
        )


def user_preferences(db: sqlite3.Connection, space_id: int, user_id: int, channel: str) -> dict[str, dict]:
    rows = {
        row["category"]: row
        for row in db.execute(
            "SELECT * FROM user_push_preferences WHERE space_id = ? AND user_id = ? AND channel = ?",
            (space_id, user_id, channel),
        ).fetchall()
    }
    return {
        item["key"]: {
            "detail": rows[item["key"]]["detail"] if item["key"] in rows else 0,
            "enabled": bool(rows[item["key"]]["enabled"]) if item["key"] in rows else False,
            "include_title": bool(rows[item["key"]]["include_title"]) if item["key"] in rows else False,
        }
        for item in CATEGORIES
    }


def set_user_preferences(
    db: sqlite3.Connection, space_id: int, user_id: int, channel: str, values: dict[str, dict]
) -> None:
    ts = now_iso()
    current = user_preferences(db, space_id, user_id, channel)
    for category in CATEGORY_KEYS:
        value = values.get(category) if category in values else current[category]
        value = value or {}
        detail = value["detail"] if value.get("detail") is not None else current[category]["detail"]
        enabled = bool(value.get("enabled", False))
        include_title = bool(value.get("include_title", False)) and enabled and category.startswith("plan_")
        if not enabled and current[category]["enabled"]:
            db.execute("""UPDATE notification_outbox SET status='cancelled', title_enc=''
                          WHERE space_id=? AND user_id=? AND channel=? AND category=?
                          AND status IN ('pending','sending')""", (space_id, user_id, channel, category))
        db.execute(
            """
            INSERT INTO user_push_preferences
                (space_id, user_id, category, enabled, include_title, updated_at, channel, detail)
            VALUES (?,?,?,?,?,?,?,?)
            ON CONFLICT(space_id, user_id, category, channel) DO UPDATE SET
                enabled = excluded.enabled, include_title = excluded.include_title, detail=excluded.detail,
                updated_at = excluded.updated_at
            """,
            (space_id, user_id, category, 1 if enabled else 0, 1 if include_title else 0, ts, channel, detail),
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
    comment_id: int | None = None,
    recipients: list[int] | None = None,
) -> int:
    if category not in CATEGORY_KEYS:
        return 0
    policy = space_policy(db, space_id)[category]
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
        db.execute("""INSERT OR IGNORE INTO inbox
            (space_id,user_id,event_key,event_type,resource_type,resource_id,comment_id,created_at)
            VALUES (?,?,?,?,?,?,?,?)""",
            (space_id,user_id,dedupe_key,event_type,resource_type,resource_id,comment_id,now))
        if not policy["allowed"]:
            continue
        prefs = db.execute(
            """SELECT p.* FROM user_push_preferences p JOIN push_bindings b USING(user_id, channel)
               WHERE space_id=? AND user_id=? AND category=? AND enabled=1 AND active=1""",
            (space_id, user_id, category),
        ).fetchall()
        for pref in prefs:
            channel = pref["channel"]
            stored_title = (
                cipher.encrypt_text(title[:120])
                if title and pref["include_title"] and policy["allow_title"]
                else ""
            )
            cur = db.execute(
                """
                INSERT OR IGNORE INTO notification_outbox
                    (channel, dedupe_key, space_id, user_id, event_type, category, resource_type, resource_id,
                     title_enc, status, next_attempt_at, created_at, detail, comment_id)
                VALUES (?,?,?,?,?,?,?,?,?, 'pending', ?, ?, ?, ?)
                """,
                (
                    channel, f"{dedupe_key}:{user_id}:{channel}", space_id, user_id, event_type, category,
                    resource_type, resource_id, stored_title, now, now, min(policy["detail"],pref["detail"]), comment_id,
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
    event = db.execute("SELECT MAX(id) FROM plan_events WHERE plan_id=?", (plan["id"],)).fetchone()[0]

    return enqueue_event(
        db, cipher, space_id=int(plan["space_id"]), event_type=event_type,
        category=category, actor_id=actor_id, resource_type="plan",
        resource_id=plan["id"], title=title, recipients=participants,
        dedupe_key=f"{event_type}:{plan['id']}:{plan['version']}:{event}:{extra}",
    )


def notification_path(row: sqlite3.Row) -> str:
    space = row["space_id"]
    if row["event_type"] == "push_test":
        return "/"
    if row["resource_type"] == "plan":
        return f"/s/{space}/plans/{row['resource_id']}"
    if row["resource_type"] == "guide":
        return f"/s/{space}/guides"
    if row["resource_type"] == "settings":
        return f"/s/{space}/settings"
    if row["resource_type"] == "record":
        suffix = f"&comment={row['comment_id']}" if row['comment_id'] else ""
        return f"/s/{space}/records?tab=timeline&snapshot={row['resource_id']}{suffix}"
    return f"/s/{space}/home"


def shared_body(db, cipher, row):
    if row["comment_id"]:
        source = db.execute("SELECT body FROM comments WHERE id=? AND snapshot=?",
                            (row["comment_id"], row["resource_id"])).fetchone()
    elif row["event_type"] == "snapshot_shared":
        source = db.execute("SELECT text_enc FROM shared_snapshots WHERE id=? AND space_id=? AND revoked_at IS NULL",
                            (row["resource_id"], row["space_id"])).fetchone()
    else:
        return ""
    return cipher.decrypt_text(source[0]).strip() if source else ""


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
    sent = failed = cancelled = deferred = 0
    for _ in range(limit_batches):
        rows = _claim(db, now_iso())
        if not rows:
            break
        for row in rows:
            channel = row["channel"]
            if not db.execute("SELECT 1 FROM notification_outbox WHERE id=? AND status='sending'", (row["id"],)).fetchone():
                continue
            space_id = int(row["space_id"])
            user_id = int(row["user_id"])
            pref = db.execute(
                "SELECT enabled, include_title, detail FROM user_push_preferences WHERE space_id=? AND user_id=? AND category=? AND channel=?",
                (space_id, user_id, row["category"], channel),
            ).fetchone()
            policy = space_policy(db, space_id)[row["category"]]
            config = channels.resolve(db, settings, cipher, channel)
            binding = channels.binding(db, user_id, channel, config, cipher)
            if (
                active_membership(db, space_id, user_id) is None
                or not policy["allowed"]
                or pref is None or not pref["enabled"]
                or not binding or not binding["active"]
                or (row["resource_type"] == "record" and row["resource_id"] and not db.execute(
                    """SELECT 1 FROM shared_snapshots s JOIN space_memberships m ON m.space_id=s.space_id
                       WHERE s.id=? AND s.space_id=? AND m.user_id=? AND m.left_at IS NULL
                       AND s.revoked_at IS NULL AND s.created_at>=m.joined_at""",
                    (row["resource_id"], space_id, user_id)).fetchone())
                or (row["comment_id"] and not db.execute(
                    "SELECT 1 FROM comments WHERE id=? AND snapshot=?", (row["comment_id"], row["resource_id"])).fetchone())
                or (row["resource_type"] == "plan" and user_id not in active_participant_ids(db, row["resource_id"]))
            ):
                _cancel(db, row["id"], "接收条件已撤回")
                db.commit()
                cancelled += 1
                continue
            if _quiet_now(db, user_id, settings):
                db.execute(
                    "UPDATE notification_outbox SET status='pending', next_attempt_at=?, locked_until=NULL WHERE id=? AND status='sending'",
                    (to_iso(now_utc() + timedelta(minutes=30)), row["id"]),
                )
                db.commit()
                deferred += 1
                continue
            title = (
                cipher.decrypt_text(row["title_enc"])
                if row["title_enc"] and pref["include_title"] and policy["allow_title"]
                else ""
            )
            label = next((c["label"] for c in CATEGORIES if c["key"] == row["category"]), "空间通知")
            try:
                parts = [EVENT_LABELS.get(row["event_type"], "有新的空间动态"), title]
                link = settings.public_base_url.rstrip("/") + notification_path(row) if settings.public_base_url else ""
                detail = min(row["detail"], policy["detail"], pref["detail"])
                if detail and row["resource_type"] == "record":
                    text = shared_body(db, cipher, row)
                    # Leave room for the event label, truncation notice and URL.
                    limit = 120 if detail == 1 else (3800 if channel == "telegram" else 1800)
                    limit = max(0, limit - (len(link) if detail == 2 else 0))
                    if len(text) > limit:
                        text = text[:limit] + "…（已截断）"
                        link = "查看全文 " + link if link else "请进入空间查看全文"
                    parts.append(text)
                if link:
                    parts.append(link)
                channels.send(settings, config, cipher.decrypt_text(binding["target_enc"]), label,
                              "\n".join(filter(None, parts)))
            except PushError as exc:
                attempts = int(row["attempts"]) + 1
                permanent = (not exc.transient) or attempts >= 5
                if permanent:
                    db.execute(
                        "UPDATE notification_outbox SET status='failed', attempts=?, locked_until=NULL, title_enc='', last_error=? WHERE id=? AND status='sending'",
                        (attempts, exc.message[:200], row["id"]),
                    )
                    failed += 1
                else:
                    backoff = max(exc.retry_after, min(3600, 60 * (2 ** (attempts - 1))))
                    db.execute(
                        "UPDATE notification_outbox SET status='pending', attempts=?, next_attempt_at=?, locked_until=NULL, last_error=? WHERE id=? AND status='sending'",
                        (attempts, to_iso(now_utc() + timedelta(seconds=backoff)), exc.message[:200], row["id"]),
                    )
                db.commit()
                continue
            db.execute(
                "UPDATE notification_outbox SET status='sent', attempts=attempts+1, sent_at=?, locked_until=NULL, title_enc='', last_error='' WHERE id=?",
                (now_iso(), row["id"]),
            )
            db.commit()
            sent += 1
    return {"configured": True, "sent": sent, "failed": failed, "cancelled": cancelled, "deferred": deferred}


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
            recipients=list(active_participant_ids(db, plan["id"])),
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
        return dispatch_pending(db, settings, cipher) if settings.notification_worker_enabled else {}
    finally:
        db.close()
