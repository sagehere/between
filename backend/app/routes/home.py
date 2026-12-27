from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from fastapi import APIRouter, Depends

from ..config import Settings
from ..crypto import Cipher
from ..deps import get_cipher, get_current_user, get_db, get_ai_settings
from ..library import visible_topic_rows
from ..matching import compute_matches
from ..services import (
    STATE_LABELS,
    get_current_confirmations,
    get_roles,
    members_of,
    plan_state,
    state_label_for,
)
from ..utc import local_now, now_utc, parse_dt

router = APIRouter(prefix="/home", tags=["home"])

WEEKDAYS = ["一", "二", "三", "四", "五", "六", "日"]


def _greeting(hour: int) -> tuple[str, str]:
    if hour < 5:
        return "夜深了", "如果还不困，先喝口水，慢慢来。"
    if hour < 9:
        return "早上好", "新的一天，从一个小小的问候开始。"
    if hour < 12:
        return "上午好", "把日光留给生活，也留一点时间给彼此。"
    if hour < 18:
        return "下午好", "忙里偷闲，看看属于你们的下一步。"
    if hour < 23:
        return "晚上好", "暮色落进湖面，今晚也可以慢一点。"
    return "夜深了", "夜深时不必做决定，先照顾好自己。"


@router.get("")
def home(
    user: sqlite3.Row = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
    cipher: Cipher = Depends(get_cipher),
    settings: Settings = Depends(get_ai_settings),
) -> dict:
    """Deterministic, AI-independent home feed. Ordering is personalised server-side."""
    uid = user["id"]
    now = now_utc()
    local = local_now(settings.timezone)
    greeting, subtitle = _greeting(local.hour)
    members = members_of(db, user["space_id"])
    others = [m for m in members if m["id"] != uid]
    other_word = "伴侣" if len(members) == 2 else "其他参与者"
    cards: list[dict] = []

    plans = db.execute(
        """
        SELECT p.* FROM plans p JOIN plan_participants pp ON pp.plan_id = p.id
        WHERE p.space_id = ? AND pp.user_id = ? AND pp.left_at IS NULL
        """,
        (user["space_id"], uid),
    ).fetchall()
    for plan in plans:
        lifecycle = plan["lifecycle"]
        if lifecycle not in ("active", "paused"):
            continue
        state = plan_state(db, plan)
        rounds = get_current_confirmations(db, plan["id"], plan["version"])
        title = cipher.decrypt_text(plan["title_enc"])
        roles = get_roles(db, plan["id"])
        my_role = roles.get(uid)
        urgency = 0
        reason = "尚未安排时间"
        if plan["scheduled_at"]:
            hours = (parse_dt(plan["scheduled_at"]) - now).total_seconds() / 3600.0
            if -24 <= hours <= 72:
                urgency = 30
                reason = "即将开始" if hours >= 0 else "已到计划时间"
            elif hours < -24:
                urgency = 12
                reason = "计划时间已过，可回看或调整"
            elif hours > 72:
                reason = "已安排在未来"
        if lifecycle == "paused":
            priority = 88
            action_label = "查看计划"
            note = "计划已暂停，任何参与者都可以决定是否恢复；恢复后需要重新进行开始前确认。"
            needed = False
        elif state == "in_progress":
            priority = 120
            action_label = "查看本次探索"
            note = "探索正在进行中。结束后，记得各自填写自己的复盘。"
            needed = False
        elif state == "ready":
            priority = 108 + urgency
            action_label = "查看计划"
            note = (
                "你已完成开始前再次确认，可以随时撤回；只有双方都确认后才会显示「双方当前愿意开始」。"
                if len(members) == 2
                else "你已完成开始前再次确认，可以随时撤回；只有其他参与者都确认后才会显示「所有参与者当前愿意开始」。"
            )
            needed = False
        elif state == "agreed":
            if uid not in rounds[2]:
                priority = 106 + urgency
                action_label = "开始前再次确认"
                note = "分工与内容已商定。此刻仍愿意参与吗？你可以确认，也可以先不确认。"
                needed = True
            else:
                priority = 70 + urgency
                action_label = "查看计划"
                note = f"你已确认此刻愿意开始，正在等待{other_word}做出自己的决定。"
                needed = False
        else:  # negotiating
            if uid not in rounds[1]:
                priority = 100 + urgency
                action_label = "确认分工与内容"
                if plan["version"] > 1:
                    note = (
                        "计划有新的版本，原有确认已失效，需要双方重新确认。"
                        if len(members) == 2
                        else "计划有新的版本，原有确认已失效，需要所有参与者重新确认。"
                    )
                else:
                    note = "请查看分工、活动与边界，确认你同意的是这一版计划。"
                needed = True
            else:
                priority = 65 + urgency
                action_label = "查看计划"
                note = f"你已确认这一版计划，正在等待{other_word}确认。"
                needed = False
        cards.append(
            {
                "type": "plan",
                "priority": priority,
                "needed": needed,
                "plan_id": plan["id"],
                "title": title,
                "state": state,
                "state_label": state_label_for(state, len(members), plan["version"]),
                "version": plan["version"],
                "scheduled_at": plan["scheduled_at"],
                "reason": reason,
                "my_role_label": {"lead": "主导方", "follow": "配合方", "co": "共同策划"}.get(my_role, ""),
                "partner_name": ("、".join(m["display_name"] for m in others) if others else None),
                "action_label": action_label,
                "note": note,
                "can_start": state == "ready",
            }
        )

    # Personal review status after a plan ends; never exposes the partner's unshared answers.
    for plan in plans:
        if plan["lifecycle"] != "ended":
            continue
        title = cipher.decrypt_text(plan["title_enc"])
        review = db.execute(
            "SELECT status, submitted_at FROM reviews WHERE plan_id = ? AND user_id = ?", (plan["id"], uid)
        ).fetchone()
        if review is None or review["status"] != "submitted":
            cards.append(
                {
                    "type": "review",
                    "priority": 80 - (0 if review is None else 0) + _recent_bonus(plan["ended_at"], now),
                    "needed": True,
                    "plan_id": plan["id"],
                    "title": title,
                    "status": "待填写" if review is None else "草稿未提交",
                    "action_label": "填写你的复盘",
                    "note": "计划已结束。先照顾自己，再独立写下你的感受，并逐项选择是否分享。",
                    "ended_at": plan["ended_at"],
                }
            )
        else:
            cards.append(
                {
                    "type": "review_done",
                    "priority": 22,
                    "needed": False,
                    "plan_id": plan["id"],
                    "title": title,
                    "status": "已完成复盘",
                    "action_label": "回看自己的记录",
                    "note": "你已完成本次复盘，可以回来看看自己的记录，或调整想分享的内容。",
                    "ended_at": plan["ended_at"],
                }
            )

    # Personal learning progress.
    lessons = db.execute(
        "SELECT id, title, category, summary, duration_min FROM lessons WHERE is_published = 1 ORDER BY sort_order, id"
    ).fetchall()
    progress = {
        r["lesson_id"]: r["status"]
        for r in db.execute("SELECT lesson_id, status FROM lesson_progress WHERE user_id = ?", (uid,)).fetchall()
    }
    next_lesson = next((lesson for lesson in lessons if progress.get(lesson["id"]) != "completed"), None)
    completed_lessons = sum(1 for row in lessons if progress.get(row["id"]) == "completed")
    if next_lesson is not None:
        started = progress.get(next_lesson["id"]) == "started"
        cards.append(
            {
                "type": "lesson",
                "priority": 42 if started else 40,
                "needed": False,
                "lesson_id": next_lesson["id"],
                "title": next_lesson["title"],
                "category": next_lesson["category"],
                "summary": next_lesson["summary"],
                "duration_min": next_lesson["duration_min"],
                "action_label": "继续学习" if started else "开始学习",
                "note": f"按你的学习进度，这是第 {completed_lessons + 1} / {len(lessons)} 节入门课。",
                "progress": progress.get(next_lesson["id"]),
            }
        )

    # Shared interests, already filtered by the matching rules: safe to show to both.
    matches = compute_matches(db, cipher, user["space_id"])
    for item in matches[:3]:
        topic = item["topic"]
        is_creative = item["level"] == "creative"
        cards.append(
            {
                "type": "match",
                "priority": 34 if is_creative else 36,
                "needed": False,
                "topic_id": topic["id"],
                "title": topic["title"],
                "category": topic["category"],
                "level": item["level"],
                "level_label": item["level_label"],
                "action_label": "看看创意" if is_creative else "一起了解",
                "note": item["note"],
                "creative_titles": [c["title"] for c in item.get("creatives", [])[:3]] if is_creative else [],
                "discussion": item["discussion"],
            }
        )

    visible_topics = visible_topic_rows(db, user["space_id"])
    visible_ids = {row["id"] for row in visible_topics}
    my_answered = sum(
        1
        for row in db.execute(
            "SELECT topic_id FROM preferences WHERE user_id = ? AND space_id = ?",
            (uid, user["space_id"]),
        ).fetchall()
        if row["topic_id"] in visible_ids
    )
    total_topics = len(visible_topics)
    if my_answered < total_topics:
        cards.append(
            {
                "type": "preferences",
                "priority": 26,
                "needed": False,
                "title": "继续填写偏好卡",
                "action_label": "去探索",
                "note": f"你已经回答了 {my_answered} / {total_topics} 张卡片。每次只出现一张，不确定可以选「可以了解」或「暂不考虑」。",
            }
        )
    if not matches:
        cards.append(
            {
                "type": "browse",
                "priority": 24,
                "needed": False,
                "title": "自由逛逛创意库",
                "action_label": "打开创意库",
                "note": "目前还没有所有参与者都明确同意的匹配主题。创意库可以自由浏览，看到创意不代表同意实践。",
            }
        )

    cards.sort(key=lambda c: (-c["priority"], c.get("scheduled_at") or "", c.get("title") or ""))
    return {
        "greeting": greeting,
        "subtitle": subtitle,
        "date_label": f"{local.month}月{local.day}日 · 星期{WEEKDAYS[local.weekday()]}",
        "today": local.date().isoformat(),
        "timezone": settings.timezone,
        "cards": cards[:12],
        "stats": {
            "lessons_completed": completed_lessons,
            "lessons_total": len(lessons),
            "matches_count": len(matches),
        },
        "partner_name": ("、".join(m["display_name"] for m in others) if others else None),
        "partner_present": bool(others),
        "member_count": len(members),
        "ai_configured": settings.ai_configured,
    }


def _recent_bonus(ended_at: str | None, now: datetime) -> int:
    if not ended_at:
        return 0
    try:
        days = (now - parse_dt(ended_at)).total_seconds() / 86400.0
    except ValueError:
        return 0
    if days <= 2:
        return 6
    if days <= 7:
        return 3
    return 0
