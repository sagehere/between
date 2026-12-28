from __future__ import annotations

import json
import re
import sqlite3
import time
import uuid
from collections import Counter
from threading import Lock
from typing import Any

import httpx

from . import ai_quota
from .config import Settings
from .content_admin import ContentError, normalize_content, validate_references
from .crypto import Cipher
from .library import get_visible_topic
from .matching import compute_matches
from .services import (
    ROLE_LABELS,
    get_current_confirmations,
    get_roles,
    jloads,
    members_of,
    plan_snapshot,
    plan_state,
)
from .utc import now_iso, parse_dt

AI_CATEGORIES: list[dict[str, str]] = [
    {
        "key": "common_interests",
        "label": "共同兴趣",
        "scope": "joint",
        "description": "两人匹配后可供参考的主题、课程与创意（不包含未匹配的单方选择）。",
    },
    {
        "key": "plans",
        "label": "计划与边界",
        "scope": "joint",
        "description": "共同计划的标题、时间、角色、内容、边界与当前状态。",
    },
    {
        "key": "shared_reviews",
        "label": "已分享的复盘",
        "scope": "joint",
        "description": "复盘中由作者明确勾选分享的评分与文字；未分享内容永不包含。",
    },
    {
        "key": "shared_diary",
        "label": "已分享的日记片段",
        "scope": "joint",
        "description": "仅发送主动分享的摘选文字（每条最多 120 字）。整篇分享只统计篇数。",
    },
    {
        "key": "milestones",
        "label": "共同里程碑",
        "scope": "joint",
        "description": "你们共同获得的纪念徽章与达成时间。",
    },
    {
        "key": "learning_progress",
        "label": "我的学习进度",
        "scope": "personal",
        "description": "你自己已完成与正在学习的课程（仅本人授权即可，不会分享给伴侣）。",
    },
]
CATEGORY_KEYS = [c["key"] for c in AI_CATEGORIES]
CATEGORY_MAP = {c["key"]: c for c in AI_CATEGORIES}


class AIUnavailable(Exception):
    def __init__(self, message: str = "AI 助手暂时不可用，你仍然可以浏览课程、匹配偏好、编排计划和记录体验。"):
        super().__init__(message)
        self.message = message


class AITimeout(AIUnavailable):
    pass


class AIBadResponse(AIUnavailable):
    pass


def get_consents(
    db: sqlite3.Connection, user_id: int, space_id: int
) -> dict[str, bool]:
    rows = db.execute(
        "SELECT category, allowed FROM ai_consents WHERE user_id = ? AND space_id = ?",
        (user_id, space_id),
    ).fetchall()
    stored = {r["category"]: bool(r["allowed"]) for r in rows}
    return {key: stored.get(key, False) for key in CATEGORY_KEYS}


def set_consent(
    db: sqlite3.Connection, user_id: int, space_id: int, category: str, allowed: bool
) -> None:
    if category not in CATEGORY_MAP:
        raise ValueError("未知的授权类别")
    db.execute(
        """
        INSERT INTO ai_consents(space_id, user_id, category, allowed, updated_at) VALUES (?,?,?,?,?)
        ON CONFLICT(space_id, user_id, category) DO UPDATE SET allowed = excluded.allowed, updated_at = excluded.updated_at
        """,
        (space_id, user_id, category, 1 if allowed else 0, now_iso()),
    )
    db.commit()


def consent_overview(db: sqlite3.Connection, user: sqlite3.Row) -> dict:
    members = members_of(db, user["space_id"])
    mine = get_consents(db, user["id"], user["space_id"])
    others = [m for m in members if m["id"] != user["id"]]
    other_consents = [
        get_consents(db, m["id"], user["space_id"]) for m in others
    ]
    partner = others[0] if others else None
    categories = []
    for cat in AI_CATEGORIES:
        key = cat["key"]
        if cat["scope"] == "joint":
            partner_allowed: bool | None = (
                all(item[key] for item in other_consents) if other_consents else None
            )
            usable = mine[key] and bool(other_consents) and all(
                item[key] for item in other_consents
            )
        else:
            usable = mine[key]
            partner_allowed = None
        categories.append(
            {
                "key": key,
                "label": cat["label"],
                "scope": cat["scope"],
                "description": cat["description"],
                "allowed": mine[key],
                "partner_allowed": partner_allowed,
                "usable": usable,
            }
        )
    return {
        "categories": categories,
        "partner_present": partner is not None,
        "other_member_count": len(others),
        "note": "只有你主动开启且（共同类别）所有其他相关成员也开启时，才会把该类别的必要摘要发送给 AI。每次请求都按当前授权重新整理，不缓存旧摘要。",
    }


def _public_knowledge(db: sqlite3.Connection, query: str = "") -> str:
    categories = [
        r["category"]
        for r in db.execute(
            "SELECT DISTINCT category FROM lessons WHERE is_published = 1 ORDER BY sort_order"
        ).fetchall()
    ]
    lesson_titles = [
        r["title"]
        for r in db.execute(
            "SELECT title FROM lessons WHERE is_published = 1 ORDER BY sort_order"
        ).fetchall()
    ]
    if len(lesson_titles) > 80:
        # Keep relevant public titles first, with stable catalog order for ties.
        terms = {query[i:i+2] for i in range(len(query)-1)}
        lesson_titles.sort(key=lambda t: -sum(t[i:i+2] in terms for i in range(len(t)-1)))
        lesson_titles = lesson_titles[:80]
    creative_categories = [
        r["category"]
        for r in db.execute(
            "SELECT DISTINCT category FROM creatives WHERE is_published = 1 AND space_id IS NULL ORDER BY sort_order"
        ).fetchall()
    ]
    return (
        "【内置公共知识库概览（非个人数据）】\n"
        f"课程类别：{'、'.join(categories)}。\n"
        f"课程标题：{'；'.join(lesson_titles)}。\n"
        f"创意类别：{'、'.join(creative_categories)}。\n"
    )


def _context_interests(db: sqlite3.Connection, cipher: Cipher, space_id: int) -> str | None:
    matches = compute_matches(db, cipher, space_id)
    if not matches:
        return "目前没有双方已匹配的共同兴趣主题。"
    lines = ["【共同兴趣（只包含双方匹配结果）】"]
    for item in matches:
        topic = item["topic"]
        line = f"- {topic['title']}（{topic['category']}）：{item['level_label']}。简介：{topic['intro']}"
        if item["level"] == "creative":
            titles = "、".join(c["title"] for c in item.get("creatives", [])[:6])
            line += f" 可参考的创意：{titles}。"
        else:
            line += " 目前只适合一起学习课程和讨论。"
        line += f" 讨论问题：{item['discussion']}"
        lines.append(line)
    return "\n".join(lines)


def _context_plans(
    db: sqlite3.Connection, cipher: Cipher, space_id: int, user_id: int
) -> str | None:
    members = members_of(db, space_id)
    names = {m["id"]: f"成员{i}" for i, m in enumerate(members, 1)}
    plans = db.execute(
        """
        SELECT p.* FROM plans p JOIN plan_participants pp ON pp.plan_id = p.id
        WHERE p.space_id = ? AND pp.user_id = ? AND pp.left_at IS NULL
        ORDER BY COALESCE(p.updated_at, p.created_at) DESC LIMIT 8
        """,
        (space_id, user_id),
    ).fetchall()
    if not plans:
        return "目前还没有共同计划。"
    lines = ["【共同计划与边界】"]
    for plan in plans:
        snap = plan_snapshot(db, cipher, plan)
        state = plan_state(db, plan)
        roles = get_roles(db, plan["id"])
        role_text = "，".join(
            f"{names.get(uid, '成员')}：{ROLE_LABELS.get(role, role)}" for uid, role in roles.items()
        )
        lines.append(
            f"- 《{snap['title']}》 v{plan['version']}，状态：{state}，计划时间：{plan['scheduled_at'] or '未定'}，角色：{role_text}。"
            f"说明：{snap['description'][:300]}。活动：{'、'.join(a.get('title', '') for a in snap['activities'])[:300] or '未列'}。"
            f"边界：{snap['boundaries'][:500] or '未填写'}。准备清单：{('；'.join(snap['checklist']))[:300] or '无'}。"
        )
    return "\n".join(lines)


def _context_shared_reviews(
    db: sqlite3.Connection, cipher: Cipher, space_id: int, user_id: int
) -> str | None:
    members = members_of(db, space_id)
    names = {m["id"]: f"成员{i}" for i, m in enumerate(members, 1)}
    plans = db.execute(
        """
        SELECT p.* FROM plans p JOIN plan_participants pp ON pp.plan_id = p.id
        WHERE p.space_id = ? AND p.lifecycle = 'ended' AND pp.user_id = ? AND pp.left_at IS NULL
        ORDER BY p.ended_at DESC LIMIT 6
        """,
        (space_id, user_id),
    ).fetchall()
    lines: list[str] = ["【已明确分享的复盘内容（未分享字段绝不在内）】"]
    found = False
    for plan in plans:
        plan_lines = []
        viewer_join = db.execute(
            "SELECT joined_at FROM plan_participants WHERE plan_id = ? AND user_id = ? AND left_at IS NULL",
            (plan["id"], user_id),
        ).fetchone()
        joined = parse_dt(viewer_join["joined_at"]) if viewer_join else None
        for review in db.execute(
            "SELECT r.* FROM reviews r WHERE r.plan_id = ? AND r.status = 'submitted'",
            (plan["id"],),
        ).fetchall():
            if (
                review["user_id"] != user_id
                and joined is not None
                and review["submitted_at"]
                and parse_dt(review["submitted_at"]) < joined
            ):
                continue
            template = db.execute(
                "SELECT items FROM review_templates WHERE id = ?", (review["template_id"],)
            ).fetchone()
            labels = {i["key"]: i["label"] for i in jloads(template["items"])} if template else {}
            shared_values = []
            for val in db.execute(
                "SELECT field_key, value_enc FROM review_values WHERE review_id = ? AND shared = 1",
                (review["id"],),
            ).fetchall():
                value = cipher.decrypt_json(val["value_enc"])
                if value in ("", None, []):
                    continue
                shared_values.append(f"{labels.get(val['field_key'], val['field_key'])}={value}")
            if shared_values:
                found = True
                plan_lines.append(f"  {names[review['user_id']]} 主动分享：{'；'.join(shared_values)}")
        if plan_lines:
            lines.append("- 共同复盘")
            lines.extend(plan_lines)
    return "\n".join(lines) if found else "目前没有当前用户可见的已分享复盘内容。"


def _context_shared_diary(
    db: sqlite3.Connection, cipher: Cipher, space_id: int, joined_at: str
) -> str | None:
    snaps = db.execute(
        """
        SELECT s.kind, s.text_enc FROM shared_snapshots s
        WHERE s.space_id = ? AND s.revoked_at IS NULL AND julianday(s.created_at) >= julianday(?)
        ORDER BY s.created_at DESC LIMIT 10
        """,
        (space_id, joined_at),
    ).fetchall()
    if not snaps:
        return "目前没有已分享到共同时间线的日记片段。"
    lines = ["【主动分享到共同时间线的日记片段（不是日记原文全文库）】"]
    for snap in snaps:
        if snap["kind"] == "diary_excerpt":
            lines.append("- " + cipher.decrypt_text(snap["text_enc"])[:120])
    lines.append(f"整篇分享数：{sum(s['kind'] == 'diary_full' for s in snaps)}")
    return "\n".join(lines)


def _context_milestones(
    db: sqlite3.Connection, space_id: int, joined_at: str
) -> str | None:
    rows = db.execute(
        """
        SELECT b.name, b.description, sb.awarded_at FROM space_badges sb JOIN badges b ON b.code = sb.code
        WHERE sb.space_id = ? AND julianday(sb.awarded_at) >= julianday(?) ORDER BY sb.awarded_at
        """,
        (space_id, joined_at),
    ).fetchall()
    if not rows:
        return "目前还没有获得纪念徽章。"
    lines = ["【共同里程碑】"]
    for row in rows:
        lines.append(f"- {row['name']}：{row['description']}（{row['awarded_at']}）")
    return "\n".join(lines)


def _context_learning(db: sqlite3.Connection, user_id: int) -> str | None:
    rows = db.execute(
        """
        SELECT l.title, l.category, lp.status, lp.completed_at FROM lesson_progress lp
        JOIN lessons l ON l.id = lp.lesson_id WHERE lp.user_id = ? ORDER BY lp.updated_at DESC LIMIT 20
        """,
        (user_id,),
    ).fetchall()
    if not rows:
        return "当前用户还没有开始任何课程。"
    lines = ["【当前用户自己的学习进度】"]
    for row in rows:
        state = "已完成" if row["status"] == "completed" else "已开始未完成"
        lines.append(f"- {row['title']}（{row['category']}）— {state}")
    return "\n".join(lines)


def build_authorized_context(
    db: sqlite3.Connection, cipher: Cipher, user: sqlite3.Row
) -> tuple[str, list[str]]:
    """Build the fresh, per-request summary. No summary is cached across calls."""
    space_id = user["space_id"]
    members = members_of(db, space_id)
    others = [m for m in members if m["id"] != user["id"]]
    mine = get_consents(db, user["id"], space_id)
    other_consents = [get_consents(db, m["id"], space_id) for m in others]
    parts: list[str] = []
    used: list[str] = []

    def joint_allowed(key: str) -> bool:
        return mine[key] and bool(other_consents) and all(item[key] for item in other_consents)

    if joint_allowed("common_interests"):
        text = _context_interests(db, cipher, space_id)
        if text:
            parts.append(text)
            used.append("common_interests")
    if joint_allowed("plans"):
        text = _context_plans(db, cipher, space_id, user["id"])
        if text:
            parts.append(text)
            used.append("plans")
    if joint_allowed("shared_reviews"):
        text = _context_shared_reviews(db, cipher, space_id, user["id"])
        if text:
            parts.append(text)
            used.append("shared_reviews")
    if joint_allowed("shared_diary"):
        text = _context_shared_diary(db, cipher, space_id, user.get("joined_at", ""))
        if text:
            parts.append(text)
            used.append("shared_diary")
    if joint_allowed("milestones"):
        text = _context_milestones(db, space_id, user.get("joined_at", ""))
        if text:
            parts.append(text)
            used.append("milestones")
    if mine["learning_progress"]:
        text = _context_learning(db, user["id"])
        if text:
            parts.append(text)
            used.append("learning_progress")
    if not parts:
        return "（本次没有获得任何可用的授权摘要。请不要假设任何个人情况，只提供通用、非个性化的入门建议。）", used
    return "\n\n".join(parts), used


SYSTEM_GUARDRAILS = (
    "你是「之间」内置的亲密关系探索助手，服务成年人在私密空间里的共同探索。语气温和、尊重、清晰、简洁，不说教。\n"
    "必须遵守：\n"
    "1. 只有<授权摘要>里的事实才可以当作关于这些成员的具体信息；摘要没有提到的内容不要编造或猜测。信息不足时坦诚说明，并给通用的入门建议。\n"
    "2. 始终强调知情同意、安全词、持续确认和随时可停止；你无权替任何一方确认、同意或改变网站中计划的状态，也不能声称自己已操作了网站。\n"
    "3. 不提供医疗诊断、用药或法律意见；涉及健康或安全风险时建议咨询专业人员。\n"
    "4. 不生成露骨色情内容；侧重沟通、仪式、感官与低风险探索，不推荐颈部压迫、呼吸限制、悬吊、出血等高危玩法。\n"
    "5. 推荐时区分入门课程、讨论话题和创意；提醒「看到创意不代表同意实践」。尊重任何一方的拒绝与未授权。\n"
    "6. 用中文回答，篇幅适中，可用小标题与要点。"
)


def _messages_for(system: str, context: str, user_content: str) -> list[dict[str, str]]:
    # Many OpenAI-compatible endpoints accept only one system message and return
    # HTTP 400 for several, so merge all instructions into a single system turn.
    merged_system = "\n\n".join([system, SYSTEM_GUARDRAILS, "<授权摘要>\n" + context + "\n</授权摘要>"])
    return [
        {"role": "system", "content": merged_system},
        {"role": "user", "content": user_content},
    ]


def _upstream_detail(response: httpx.Response, limit: int = 500) -> str:
    """Best-effort, bounded excerpt of an upstream error body for diagnostics."""
    try:
        text = response.text or ""
    except Exception:
        return ""
    return " ".join(text.split())[:limit]


_stats = Counter()
_stats_lock = Lock()


def record(**values):
    with _stats_lock:
        _stats.update(values)


def stats_snapshot():
    with _stats_lock:
        return dict(_stats)


class AIContextError(AIBadResponse):
    pass


class AIOutputLimit(AIContextError):
    pass


class AIBlocked(AIBadResponse):
    pass


def output_budget(settings, messages, requested):
    # Conservative UTF-8 byte bound for byte-based tokenizers plus chat framing.
    size = sum(len(m["content"].encode()) + 16 for m in messages) + 32
    return min(requested, settings.ai_max_tokens or 32768, int(settings.ai_context_window * .9) - size)


def chat_completion(
    settings: Settings,
    messages: list[dict[str, str]],
    *,
    temperature: float = 0.5,
    max_tokens: int | None = None,
    json_object: bool = False,
) -> str:
    if not settings.ai_configured:
        raise AIUnavailable("AI 接口尚未配置。核心功能不受影响，你仍然可以浏览课程、匹配、计划和记录。")
    started = time.monotonic()
    record(requests=1)
    try:
        for attempt in range(2):
            budget = output_budget(settings, messages, max_tokens or 16384)
            try:
                if budget < min(512, max_tokens or 16384, settings.ai_max_tokens or 16384):
                    raise AIContextError("输入超过模型上下文预算，请缩短输入或检查上下文设置。")
                result = _request(settings, messages, temperature, budget, json_object)
                record(success=1)
                return result
            except AIOutputLimit:
                # Some compatible gateways enforce smaller per-response caps.
                if attempt or budget <= 1024:
                    raise
                max_tokens = min(4096, budget // 2)
                record(retries=1)
            except AIContextError:
                # Remove optional material only. Keep instructions and authorization boundaries intact.
                reduced = [dict(m) for m in messages if m.get("role") != "user" or m is messages[-1]]
                for m in reduced:
                    if m["role"] == "system":
                        m["content"] = re.sub(r"(?m)^课程标题：[^\n]*", "", m["content"], count=1)
                if attempt or (reduced == messages and budget <= 1024):
                    raise
                max_tokens = max(1, budget // 2)
                messages = reduced
                record(retries=1)
    finally:
        record(duration_ms=int(1000 * (time.monotonic() - started)))


def _request(settings, messages, temperature, max_tokens, json_object):
    base = settings.ai_base_url.rstrip("/")
    url = base if base.endswith("/chat/completions") else base + "/chat/completions"
    headers = {"Content-Type": "application/json"}
    if settings.ai_api_key:
        headers["Authorization"] = f"Bearer {settings.ai_api_key}"
    body: dict[str, Any] = {
        "model": settings.ai_model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if json_object:
        body["response_format"] = {"type": "json_object"}
    try:
        with httpx.Client(timeout=settings.ai_timeout, transport=settings.ai_transport) as client:
            rate_retries = 0
            while True:
                response = client.post(url, headers=headers, json=body)
                detail = _upstream_detail(response) if response.status_code >= 400 else ""
                error = detail.lower()
                if response.status_code == 429 and rate_retries < 2:
                    wait = response.headers.get("Retry-After", str(2 ** rate_retries))
                    if wait.isdecimal() and len(wait) <= 2 and int(wait) <= 10:
                        time.sleep(int(wait))
                        rate_retries += 1
                        record(retries=1)
                        continue
                if response.status_code in (401, 403):
                    raise AIUnavailable("AI 服务拒绝访问，请管理员核对密钥及模型权限。")
                if response.status_code == 429:
                    raise AIUnavailable("AI 服务限流，请稍后再试或检查上游配额。")
                if response.status_code == 400 and any(k in error for k in ("content_filter", "content_policy")):
                    raise AIBlocked("AI 服务拒绝生成，请调整要求。")
                if response.status_code in (400, 422) and any(
                    name in error for name in ("max_tokens", "max_completion_tokens")
                ) and any(key in error for key in ("too large", "at most", "must be less", "exceeds", "maximum allowed")):
                    raise AIOutputLimit("最大输出超过模型限制，请调低最大输出 Token。")
                if response.status_code in (400, 413, 422) and any(
                    key in error for key in ("context_length", "context length", "context window", "too many tokens", "上下文")
                ):
                    raise AIContextError("上游模型上下文不足，请核对上下文窗口和最大输出设置。")
                if response.status_code not in (400, 422):
                    break
                if "response_format" in body and ("response_format" in error or "json_object" in error):
                    del body["response_format"]
                elif response.status_code == 400 and "max_tokens" in body and any(
                    key in error for key in ("max_tokens", "max_completion_tokens", "temperature")
                ):
                    body["max_completion_tokens"] = body.pop("max_tokens")
                    del body["temperature"]
                else:
                    break
            if response.status_code >= 400:
                message = f"AI 服务返回错误（HTTP {response.status_code}）"
                if detail:
                    if settings.ai_api_key:
                        detail = detail.replace(settings.ai_api_key, "[已隐藏]")
                    message += f"：{detail}"
                raise AIUnavailable(message + "，请稍后再试。")
            data = response.json()
    except httpx.ReadTimeout as exc:
        raise AITimeout(f"AI 服务响应超时（{settings.ai_timeout:g} 秒）。请减少生成数量或联系管理员调高 AI 服务超时时间。") from exc
    except httpx.TimeoutException as exc:
        raise AITimeout("AI 服务响应超时，请稍后再试。其他功能不受影响。") from exc
    except httpx.HTTPError as exc:
        raise AIUnavailable("无法连接到 AI 服务，请稍后再试。其他功能不受影响。") from exc
    except ValueError as exc:
        raise AIBadResponse("AI 服务返回了无法解析的内容，请稍后再试。") from exc
    try:
        usage = data.get("usage") if isinstance(data, dict) else None
        if isinstance(usage, dict):
            prompt, completion = usage.get("prompt_tokens"), usage.get("completion_tokens")
            if type(prompt) is int and type(completion) is int:
                record(measured=1, input_tokens=prompt, output_tokens=completion,
                       utilization=(prompt + completion) / settings.ai_context_window)
        choice = data["choices"][0]
        if not isinstance(choice, dict):
            raise ValueError("invalid choice")
        if choice.get("finish_reason") == "length":
            record(truncated=1)
            raise AIBadResponse(f"AI 输出达到 {max_tokens} Token 上限，回答不完整。请缩短要求、调高输出上限或换用非推理模型。")
        if choice.get("finish_reason") == "content_filter":
            raise AIBlocked("AI 服务过滤了这次回答，请调整提问内容。")
        message = choice["message"]
        if not isinstance(message, dict):
            raise ValueError("invalid message")
        content = message.get("content")
        if isinstance(content, list):
            content = "".join(part.get("text", "") for part in content
                              if isinstance(part, dict) and part.get("type", "text") in ("text", "output_text"))
        if isinstance(content, str):
            content = re.sub(r"<think>.*?(?:</think>|$)", "", content, flags=re.S | re.I).strip()
            if content:
                return content
        if message.get("reasoning_content") or message.get("reasoning"):
            raise AIBadResponse("AI 只返回了推理过程，没有最终回答。请调高输出上限或换用非推理模型。")
        raise AIBadResponse("AI 服务没有返回回答正文，请检查模型是否支持对话。")
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise AIBadResponse("AI 服务返回了无法识别的格式，请稍后再试。") from exc


def extract_json(text: str) -> Any:
    cleaned = text.strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", cleaned, re.S | re.I)
    if fenced:
        cleaned = fenced.group(1).strip()
    try:
        return json.loads(cleaned)
    except ValueError:
        pass
    # Decode the outer value before any nested arrays, even with surrounding prose.
    start = re.search(r'[\[{]', cleaned)
    if start:
        try:
            return json.JSONDecoder().raw_decode(cleaned, start.start())[0]
        except ValueError:
            pass
    raise AIBadResponse("AI 返回的内容不是有效的结构化数据，请重试。")


def log_ai_usage(
    db: sqlite3.Connection,
    user: sqlite3.Row,
    kind: str,
    used: list[str],
    sent_chars: int,
    status: str,
    detail: str = "",
) -> None:
    try:
        db.execute(
            "INSERT INTO ai_usage_logs(user_id, space_id, kind, used_categories, sent_chars, status, detail, created_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (
                user["id"],
                user["space_id"],
                kind,
                json.dumps(used, ensure_ascii=False),
                sent_chars,
                status,
                "AI 调用失败" if detail else "",
                now_iso(),
            ),
        )
        db.commit()
    except sqlite3.Error:
        db.rollback()


def feature_chat(
    db: sqlite3.Connection, cipher: Cipher, settings: Settings, user: sqlite3.Row,
    message: str, prior_questions: list[str] | None = None,
) -> dict:
    if len(message) > 1000000:
        raise ValueError("提问过长，请分段发送。")
    context, used = build_authorized_context(db, cipher, user)
    system = (
        "你正在与当前用户进行一对一对话。只基于<授权摘要>和公共知识库回答。"
        "如果用户的问题需要未被授权的信息，请说明你无法看到，并建议在「我的 → AI 授权」中调整或直接询问伴侣。\n"
        + _public_knowledge(db, message)
    )
    messages = _messages_for(system, context, message)
    if output_budget(settings, messages, 16384) < min(512, settings.ai_max_tokens or 512):
        messages[0]["content"] = re.sub(r"(?m)^课程标题：[^\n]*", "", messages[0]["content"], count=1)
        if output_budget(settings, messages, 16384) < min(512, settings.ai_max_tokens or 512):
            raise ValueError("当前问题和授权摘要超过上下文预算，请分段提问或调大模型窗口。")
    for question in reversed(prior_questions or []):
        if len(question) > 4000:
            question = question[:2000] + "…（中段已省略）…" + question[-2000:]
        turn = {"role": "user", "content": question}
        if output_budget(settings, [*messages, turn], 16384) < min(16384, settings.ai_max_tokens or 16384):
            break
        messages.insert(1, turn)
    if settings.ai_configured:
        ai_quota.reserve(db, user["id"], settings.timezone)
    sent_chars = sum(len(m["content"]) for m in messages)
    try:
        text = chat_completion(settings, messages)
    except AIUnavailable as exc:
        log_ai_usage(db, user, "chat", used, sent_chars, "error", exc.message)
        raise
    log_ai_usage(db, user, "chat", used, sent_chars, "ok")
    return {"reply": text, "used_categories": used, "ai_generated": True}


def feature_recommend(
    db: sqlite3.Connection, cipher: Cipher, settings: Settings, user: sqlite3.Row, note: str = ""
) -> dict:
    context, used = build_authorized_context(db, cipher, user)
    system = (
        "请以「下一步探索建议」为主题，结合授权摘要里的共同兴趣、计划推进情况与公共知识库，给出 2–4 条具体、低风险、循序渐进的建议。"
        "每条请说明它来自哪个已授权信息；若摘要没有共同兴趣，就推荐通用的入门课程主题，不要假装知道他们的偏好。"
        "不要替他们做决定，不要输出任何未授权的私人信息。\n" + _public_knowledge(db)
    )
    prompt = "请给我们下一步的建议。" + (("\n用户的补充说明：" + note[:1000]) if note else "")
    messages = _messages_for(system, context, prompt)
    if settings.ai_configured:
        ai_quota.reserve(db, user["id"], settings.timezone)
    sent_chars = sum(len(m["content"]) for m in messages)
    try:
        text = chat_completion(settings, messages, temperature=0.6, max_tokens=8192)
    except AIUnavailable as exc:
        log_ai_usage(db, user, "recommend", used, sent_chars, "error", exc.message)
        raise
    log_ai_usage(db, user, "recommend", used, sent_chars, "ok")
    return {"reply": text, "used_categories": used, "ai_generated": True}


def feature_summary(
    db: sqlite3.Connection, cipher: Cipher, settings: Settings, user: sqlite3.Row, focus: str = ""
) -> dict:
    context, used = build_authorized_context(db, cipher, user)
    system = (
        "请写一份温和、客观的「阶段总结」：回顾你们共同的变化、值得肯定的连接时刻，并提出 1–3 个下一阶段的低风险建议。"
        "只能使用授权摘要中明确出现的内容；未出现或未授权的日记、评分与感受一律不要推测、不要虚构。"
        "如果授权摘要不足以总结，就诚实说明目前可用的信息有限，并改为给通用建议。\n" + _public_knowledge(db)
    )
    prompt = "请根据当前已授权且已分享的信息，写一份阶段总结。" + (("\n希望重点关注：" + focus[:500]) if focus else "")
    messages = _messages_for(system, context, prompt)
    if settings.ai_configured:
        ai_quota.reserve(db, user["id"], settings.timezone)
    sent_chars = sum(len(m["content"]) for m in messages)
    try:
        text = chat_completion(settings, messages, temperature=0.45)
    except AIUnavailable as exc:
        log_ai_usage(db, user, "summary", used, sent_chars, "error", exc.message)
        raise
    log_ai_usage(db, user, "summary", used, sent_chars, "ok")
    return {"reply": text, "used_categories": used, "ai_generated": True}


def _clean_str(value: Any, max_len: int = 2000) -> str:
    if value is None:
        return ""
    if not isinstance(value, (str, int, float)):
        return ""
    return str(value).strip()[:max_len]


def feature_plan_draft(
    db: sqlite3.Connection, cipher: Cipher, settings: Settings, user: sqlite3.Row, payload: dict
) -> dict:
    context, used = build_authorized_context(db, cipher, user)
    topic = None
    topic_id = payload.get("topic_id")
    if topic_id:
        row = get_visible_topic(db, user["space_id"], topic_id)
        if row:
            topic = {"id": row["id"], "title": row["title"], "intro": row["intro"], "caution": row["caution"]}
    wishes = _clean_str(payload.get("wishes"), 1000)

    def eligible_creatives() -> dict[str, dict]:
        if "common_interests" not in used:
            return {}
        return {
            card["id"]: card
            for match in compute_matches(db, cipher, user["space_id"])
            if not topic_id or match["topic"]["id"] == topic_id
            for card in match.get("creatives", [])
            if card["intensity"] <= 2
        }

    creatives = eligible_creatives()
    creative_lines = "\n".join(
        f"- {r['id']}｜{r['title']}｜{r['category']}｜强度{r['intensity']}｜{r['description'][:80]}"
        for r in creatives.values()
    )
    messages = _messages_for(
        (
            "你是计划草案助手。请只输出一个 JSON 对象，不要输出 Markdown 代码块或解释。格式："
            '{"title": "简短中文标题", "description": "一段活动说明", "boundaries": ["边界1","边界2"], "checklist": ["准备1","准备2"], '
            '"activities": [{"creative_id": "必须是下方列表中存在的 id"}], "note": "给两人的一句提醒"}。'
            "草案只能是建议，不能代表任何一方确认或同意；边界要包含安全词、随时暂停与低风险原则；不要包含高危玩法。"
            + _public_knowledge(db)
            + "\n仅可从下列创意选择活动，最多 30 项。列表为空时 activities 返回空数组，只起草沟通和准备事项。\n"
            + creative_lines
        ),
        context,
        (
            "请为我们起草一份探索计划草案。"
            + (f"\n希望围绕主题：{topic['title']}——{topic['intro']} 注意：{topic['caution']}" if topic else "")
            + (f"\n我们的补充想法：{wishes}" if wishes else "")
            + "\n请只给出草案，不要声称已保存或已获确认。"
        ),
    )
    if settings.ai_configured:
        ai_quota.reserve(db, user["id"], settings.timezone)
    sent_chars = sum(len(m["content"]) for m in messages)
    try:
        raw = chat_completion(settings, messages, temperature=0.4, json_object=True)
        data = extract_json(raw)
        if isinstance(data, list) and len(data) == 1:
            data = data[0]
        if not isinstance(data, dict) or not data.keys() & {"title", "description", "boundaries", "checklist", "activities", "note"}:
            raise AIBadResponse("AI 返回的计划草案格式不正确，请重试。")
    except AIUnavailable as exc:
        log_ai_usage(db, user, "plan_draft", used, sent_chars, "error", exc.message)
        raise
    # Preferences can change while the model is responding.
    allowed_ids = creatives.keys() & eligible_creatives().keys()
    activities = []
    for item in data.get("activities", []) if isinstance(data.get("activities"), list) else []:
        if not isinstance(item, dict):
            continue
        cid = item.get("creative_id")
        if isinstance(cid, str) and cid in allowed_ids and all(a["creative_id"] != cid for a in activities):
            activities.append({"creative_id": cid, "title": creatives[cid]["title"]})
            if len(activities) == 30:
                break

    def str_list(value: Any, limit: int = 10) -> list[str]:
        if not isinstance(value, list):
            return []
        result = []
        for v in value:
            s = _clean_str(v, 300)
            if s and s not in result:
                result.append(s)
            if len(result) >= limit:
                break
        return result
    draft = {
        "title": _clean_str(data.get("title"), 80) or (topic["title"] if topic else "我们的探索草案"),
        "description": _clean_str(data.get("description"), 1200),
        "boundaries": str_list(data.get("boundaries")),
        "checklist": str_list(data.get("checklist")),
        "activities": activities,
        "note": _clean_str(data.get("note"), 300),
    }
    log_ai_usage(db, user, "plan_draft", used, sent_chars, "ok")
    return {"draft": draft, "used_categories": used, "ai_generated": True,
            "disclaimer": "这是 AI 生成的草案，仅供你们参考。保存后仍需双方分别确认为同一版本，并在开始前再次确认。"}


def admin_generate_candidates(
    db: sqlite3.Connection, settings: Settings, admin: sqlite3.Row, kind: str,
    instructions: str, count: int, batch: str | None = None,
) -> list[int]:
    """Generate candidate drafts only. Nothing becomes official until an admin approves it."""
    count = max(1, min(count, 5))
    if kind not in ("lesson", "creative", "topic", "template"):
        raise ValueError("不支持的内容类型")
    titles = []
    if kind == "lesson":
        rows = db.execute("SELECT title FROM lessons WHERE is_published = 1").fetchall()
        titles = [r["title"] for r in rows]
        topic_rows = db.execute("SELECT id, title, category FROM topics WHERE is_published = 1 AND space_id IS NULL").fetchall()
        extra = "主题可选主题：" + "；".join(f"{r['id']}={r['title']}" for r in topic_rows)
        schema = (
            '{"title":"课程标题","category":"入门认知|信任与沟通|角色探索|心理与情绪|氛围与仪式感|用品知识|安全教育|结束关怀",'
            '"summary":"一句话摘要","content":"正文，使用简体中文，约 300–600 字，用 \\n\\n 分段","discussion_prompt":"讨论问题",'
            '"safety_note":"安全提示（没有可留空）","is_safety":false,"level":1,"duration_min":6,"sources":[]}'
        )
    elif kind == "creative":
        rows = db.execute("SELECT title FROM creatives WHERE is_published = 1 AND space_id IS NULL").fetchall()
        titles = [r["title"] for r in rows]
        topic_rows = db.execute("SELECT id, title FROM topics WHERE is_published = 1 AND space_id IS NULL").fetchall()
        extra = "关联主题必须从以下 ID 中选择（1–3 个）：" + "；".join(f"{r['id']}={r['title']}" for r in topic_rows)
        schema = (
            '{"title":"创意标题","description":"温和、非露骨的具体描述","category":"沟通与仪式|氛围与感官|角色与游戏|身体与关怀",'
            '"intensity":1,"caution":"安全与同意提示","tags":["标签"],"topic_ids":["t001"]}'
        )
    elif kind == "topic":
        rows = db.execute("SELECT title FROM topics WHERE is_published = 1 AND space_id IS NULL").fetchall()
        titles = [r["title"] for r in rows]
        extra = "偏好主题应简短、非露骨、适合卡片式问卷。"
        schema = (
            '{"title":"主题标题","category":"入门与好奇|沟通与信任|角色与情境|感官与氛围|仪式与游戏|身体与安全|心理与情感|结束与关怀",'
            '"intro":"一两句简短介绍","caution":"注意事项","discussion":"一个讨论问题"}'
        )
    else:
        rows = db.execute("SELECT name FROM review_templates WHERE is_published = 1").fetchall()
        titles = [r["name"] for r in rows]
        extra = "每个复盘模板需要 4–6 个条目，至少包含 comfort、satisfaction、trust、will_again 这四个 1–5 分量表项，并包含 1–2 个文字题。"
        schema = (
            '{"name":"模板名称","description":"适用场景描述","items":[{"key":"comfort","label":"舒适度","type":"scale","min":1,"max":5,"hint":""},'
            '{"key":"favorite","label":"最想记住的一刻","type":"text","hint":"可选"}]}'
        )
    batch = batch or uuid.uuid4().hex
    key = "name" if kind == "template" else "title"
    unit = {"lesson": 6000, "creative": 3200, "topic": 1500, "template": 3200}[kind]
    seen = {title.strip().casefold() for title in titles}
    for row in db.execute("SELECT payload FROM content_candidates WHERE kind=? AND status='pending'", (kind,)):
        pending = jloads(row["payload"], {})
        if isinstance(pending, dict):
            seen.add(str(pending.get(key, "")).strip().casefold())
    ids = []
    size = min(count, max(1, (settings.ai_max_tokens or 32768) // unit))
    hint_limit = min(12000, settings.ai_context_window // 20)
    retries = 0
    record(batches=1)
    while len(ids) < count:
        size = min(size, count - len(ids))
        hints = "；".join(reversed(titles[-100:]))[:hint_limit]
        prompt = (
            f"请生成 {size} 条原创的中文「{kind}」候选稿，以 JSON 数组返回，不要包含 Markdown 代码块。"
            f"每条符合这个结构：{schema}\n{extra[:hint_limit]}\n"
            f"避免与已有标题重复：{hints}\n"
            "内容面向自愿的成年夫妻，温和、非露骨、强调知情同意与低风险；涉及安全与健康时只给保守的一般原则，不编造医学数据或参考链接（sources 留空，等待人工核验）。"
            "管理者补充要求：" + (instructions[:1000] if instructions.strip() else "无")
        )
        messages = [
            {"role": "system", "content": "你是内容编辑助手。只输出严格合法的 JSON 数组。不要捏造文献链接。"},
            {"role": "user", "content": prompt},
        ]
        capacity = output_budget(settings, messages, unit * size)
        if size > 1 and capacity < unit * size:
            size = max(1, capacity // unit)
            continue
        before = len(ids)
        try:
            raw = chat_completion(settings, messages, temperature=0.7, max_tokens=unit * size)
            data = extract_json(raw)
            if isinstance(data, dict):
                data = next((v for v in data.values() if isinstance(v, list)), None)
            if not isinstance(data, list):
                raise AIBadResponse("AI 返回的候选稿不是列表，请重试。")
            for item in data:
                if not isinstance(item, dict) or not isinstance(item.get(key), str):
                    continue
                title = item[key].strip()
                if not title or title.casefold() in seen:
                    continue
                item["is_published"] = False
                if kind != "template":
                    item["ai_assisted"] = True
                if kind == "lesson":
                    # Never trust AI-supplied review status or sources.
                    item.update(safety_reviewed=False, sources=[])
                try:
                    item = normalize_content(kind + "s", item)
                    validate_references(db, kind + "s", item)
                except (ContentError, OverflowError):
                    continue
                item.pop("is_published", None)  # Approval controls publication.
                titles.append(title)
                seen.add(title.casefold())
                cur = db.execute(
                    "INSERT INTO content_candidates(kind, payload, status, batch, created_by, created_at) VALUES (?,?,?,?,?,?)",
                    (kind, json.dumps(item, ensure_ascii=False), "pending", batch, admin["id"], now_iso()),
                )
                ids.append(int(cur.lastrowid))
                if len(ids) - before == size:
                    break
            db.commit()
            if len(ids) - before < size:
                raise AIBadResponse("部分候选稿重复或缺少必要字段，请调整要求后重试。")
        except AIUnavailable as exc:
            retryable = isinstance(exc, (AITimeout, AIBadResponse)) and not isinstance(exc, AIBlocked)
            if not retryable or retries >= 2:
                if ids:
                    return ids
                raise
            retries += 1
            record(retries=1)
            size = max(1, size // 2)
            if isinstance(exc, AIContextError):
                hint_limit //= 4
                if size == 1:
                    unit = max(512, unit // 2)
    record(complete_batches=1)
    return ids
