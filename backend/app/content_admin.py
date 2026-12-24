from __future__ import annotations

import json
import sqlite3
import uuid

from .services import (
    jloads,
    serialize_creative,
    serialize_lesson,
    serialize_template,
    serialize_topic,
)
from .utc import now_iso

KINDS = ("lessons", "topics", "creatives", "templates")
KIND_TABLE = {
    "lessons": "lessons",
    "topics": "topics",
    "creatives": "creatives",
    "templates": "review_templates",
}
CANDIDATE_KIND = {"lesson": "lessons", "creative": "creatives", "topic": "topics", "template": "templates"}
ID_PREFIX = {"lessons": "L", "topics": "T", "creatives": "C", "templates": "R"}
LESSON_CATEGORIES = [
    "入门认知",
    "信任与沟通",
    "角色探索",
    "心理与情绪",
    "氛围与仪式感",
    "用品知识",
    "安全教育",
    "结束关怀",
]


class ContentError(ValueError):
    pass


def _as_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return False


def _text(data: dict, key: str, *, required: bool = False, max_len: int = 5000) -> str:
    value = data.get(key)
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ContentError(f"字段 {key} 必须是文本")
    value = value.strip()
    if required and not value:
        raise ContentError(f"字段 {key} 不能为空")
    if len(value) > max_len:
        raise ContentError(f"字段 {key} 超过 {max_len} 字")
    return value


def _int(data: dict, key: str, default: int, low: int, high: int) -> int:
    value = data.get(key, default)
    if isinstance(value, bool):
        raise ContentError(f"字段 {key} 必须是整数")
    try:
        value = int(value)
    except (TypeError, ValueError):
        raise ContentError(f"字段 {key} 必须是整数")
    if not (low <= value <= high):
        raise ContentError(f"字段 {key} 必须在 {low}–{high} 之间")
    return value


def _str_list(value, max_items: int = 50, max_len: int = 200) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ContentError("应为文本列表")
    result: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise ContentError("列表项必须是文本")
        s = item.strip()
        if s:
            if len(s) > max_len:
                raise ContentError("列表项过长")
            result.append(s)
    if len(result) > max_items:
        raise ContentError("列表项过多")
    return result


def _normalize_sources(value) -> list[dict]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ContentError("来源必须是列表")
    result = []
    for item in value:
        if isinstance(item, str):
            item = {"title": item, "url": item}
        if not isinstance(item, dict):
            raise ContentError("来源格式不正确")
        title = str(item.get("title", "")).strip()
        url = str(item.get("url", "")).strip()
        if not url and title.startswith("http"):
            url = title
        if not url:
            continue
        if not (url.startswith("https://") or url.startswith("http://")):
            raise ContentError("来源链接必须以 http:// 或 https:// 开头")
        if len(url) > 500 or len(title) > 200:
            raise ContentError("来源内容过长")
        result.append({"title": title or url, "url": url})
    if len(result) > 12:
        raise ContentError("来源数量过多")
    return result


def editable_content(kind: str, row: sqlite3.Row) -> dict:
    if kind == "lessons":
        return {
            "title": row["title"],
            "category": row["category"],
            "summary": row["summary"],
            "content": row["content"],
            "discussion_prompt": row["discussion_prompt"],
            "safety_note": row["safety_note"],
            "sources": jloads(row["sources"]),
            "is_safety": bool(row["is_safety"]),
            "safety_reviewed": bool(row["safety_reviewed"]),
            "level": row["level"],
            "duration_min": row["duration_min"],
            "is_published": bool(row["is_published"]),
            "ai_assisted": bool(row["ai_assisted"]),
        }
    if kind == "topics":
        return {
            "title": row["title"],
            "category": row["category"],
            "intro": row["intro"],
            "caution": row["caution"],
            "discussion": row["discussion"],
            "lesson_ids": jloads(row["lesson_ids"]),
            "is_published": bool(row["is_published"]),
            "ai_assisted": bool(row["ai_assisted"]),
        }
    if kind == "creatives":
        return {
            "title": row["title"],
            "description": row["description"],
            "category": row["category"],
            "intensity": row["intensity"],
            "caution": row["caution"],
            "tags": jloads(row["tags"]),
            "topic_ids": jloads(row["topic_ids"]),
            "is_published": bool(row["is_published"]),
            "ai_assisted": bool(row["ai_assisted"]),
        }
    if kind == "templates":
        return {
            "name": row["name"],
            "description": row["description"],
            "items": jloads(row["items"]),
            "is_published": bool(row["is_published"]),
        }
    raise ContentError("未知的内容类型")


def normalize_content(kind: str, payload: dict, existing: dict | None = None) -> dict:
    if kind not in KINDS:
        raise ContentError("未知的内容类型")
    if not isinstance(payload, dict):
        raise ContentError("内容格式不正确")
    data = dict(existing or {})
    for key, value in payload.items():
        if key in ("id", "reviewed_by", "reviewed_at", "is_builtin", "created_at", "updated_at"):
            continue
        data[key] = value
    # reviewed_by / reviewed_at are always set by the server after manual review.

    if kind == "lessons":
        title = _text(data, "title", required=True, max_len=120)
        category = _text(data, "category", required=True, max_len=40)
        content = _text(data, "content", required=True, max_len=30000)
        summary = _text(data, "summary", max_len=500)
        discussion_prompt = _text(data, "discussion_prompt", max_len=500)
        safety_note = _text(data, "safety_note", max_len=1500)
        is_safety = _as_bool(data.get("is_safety", False))
        is_published = _as_bool(data.get("is_published", False))
        safety_reviewed = _as_bool(data.get("safety_reviewed", False))
        sources = _normalize_sources(data.get("sources"))
        if is_safety and safety_reviewed and not sources:
            raise ContentError("标记为已核验的安全内容至少需要一条可访问的来源")
        if is_safety and is_published and not (safety_reviewed and sources):
            raise ContentError("安全类课程发布前必须由人工完成来源核验并填写至少一条来源")
        return {
            "title": title,
            "category": category,
            "summary": summary,
            "content": content,
            "discussion_prompt": discussion_prompt,
            "safety_note": safety_note,
            "sources": sources,
            "is_safety": is_safety,
            "safety_reviewed": safety_reviewed,
            "level": _int(data, "level", 1, 1, 3),
            "duration_min": _int(data, "duration_min", 6, 1, 180),
            "is_published": is_published,
            "ai_assisted": _as_bool(data.get("ai_assisted", False)),
        }
    if kind == "topics":
        return {
            "title": _text(data, "title", required=True, max_len=100),
            "category": _text(data, "category", required=True, max_len=30),
            "intro": _text(data, "intro", required=True, max_len=1000),
            "caution": _text(data, "caution", max_len=500),
            "discussion": _text(data, "discussion", max_len=500),
            "lesson_ids": _str_list(data.get("lesson_ids"), max_items=12, max_len=64),
            "is_published": _as_bool(data.get("is_published", False)),
            "ai_assisted": _as_bool(data.get("ai_assisted", False)),
        }
    if kind == "creatives":
        return {
            "title": _text(data, "title", required=True, max_len=100),
            "description": _text(data, "description", required=True, max_len=2000),
            "category": _text(data, "category", required=True, max_len=40),
            "intensity": _int(data, "intensity", 1, 1, 3),
            "caution": _text(data, "caution", max_len=1000),
            "tags": _str_list(data.get("tags"), max_items=12, max_len=30),
            "topic_ids": _str_list(data.get("topic_ids"), max_items=8, max_len=64),
            "is_published": _as_bool(data.get("is_published", False)),
            "ai_assisted": _as_bool(data.get("ai_assisted", False)),
        }
    # templates
    name = _text(data, "name", required=True, max_len=100)
    description = _text(data, "description", max_len=1000)
    raw_items = data.get("items")
    if not isinstance(raw_items, list) or not raw_items:
        raise ContentError("复盘模板至少需要一个条目")
    if len(raw_items) > 30:
        raise ContentError("复盘条目过多")
    items = []
    seen = set()
    for raw in raw_items:
        if not isinstance(raw, dict):
            raise ContentError("复盘条目格式不正确")
        key = str(raw.get("key", "")).strip()
        if not key or len(key) > 48 or not all(c.isalnum() or c == "_" for c in key):
            raise ContentError("复盘条目的 key 只能包含字母、数字与下划线")
        if key in seen:
            raise ContentError("复盘条目 key 不能重复")
        seen.add(key)
        label = str(raw.get("label", "")).strip()
        if not label or len(label) > 100:
            raise ContentError("复盘条目标题不能为空且不超过 100 字")
        item_type = raw.get("type")
        if item_type not in ("scale", "text"):
            raise ContentError("条目类型只能是 scale 或 text")
        item = {"key": key, "label": label, "type": item_type}
        if item_type == "scale":
            low = raw.get("min", 1)
            high = raw.get("max", 5)
            if isinstance(low, bool) or isinstance(high, bool):
                raise ContentError("评分范围必须是整数")
            try:
                low, high = int(low), int(high)
            except (TypeError, ValueError):
                raise ContentError("评分范围必须是整数")
            if not (0 <= low < high <= 10):
                raise ContentError("评分范围需满足 0 ≤ min < max ≤ 10")
            item["min"] = low
            item["max"] = high
        hint = str(raw.get("hint", "") or "").strip()
        if hint:
            item["hint"] = hint[:200]
        items.append(item)
    return {"name": name, "description": description, "items": items, "is_published": _as_bool(data.get("is_published", False))}


def _new_id(kind: str) -> str:
    return f"{ID_PREFIX[kind]}-{uuid.uuid4().hex[:8].upper()}"


def insert_content(
    db: sqlite3.Connection,
    kind: str,
    data: dict,
    actor_name: str,
    *,
    item_id: str | None = None,
    is_builtin: int = 0,
    sort_order: int | None = None,
    space_id: int | None = None,
) -> str:
    ts = now_iso()
    item_id = item_id or _new_id(kind)
    if sort_order is None:
        table = KIND_TABLE[kind]
        row = db.execute(f"SELECT COALESCE(MAX(sort_order), 0) + 1 AS n FROM {table}").fetchone()
        sort_order = row["n"]
    if kind == "lessons":
        reviewed = 1 if (data["is_safety"] and data["safety_reviewed"]) else 0
        reviewed_by = actor_name if reviewed else None
        reviewed_at = ts if reviewed else None
        db.execute(
            """
            INSERT INTO lessons(id, title, category, summary, content, discussion_prompt, safety_note, sources,
                is_safety, safety_reviewed, reviewed_by, reviewed_at, level, duration_min, ai_assisted,
                is_builtin, is_published, sort_order, created_at, updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                item_id, data["title"], data["category"], data["summary"], data["content"],
                data["discussion_prompt"], data["safety_note"], json.dumps(data["sources"], ensure_ascii=False),
                1 if data["is_safety"] else 0, reviewed, reviewed_by, reviewed_at, data["level"],
                data["duration_min"], 1 if data["ai_assisted"] else 0, is_builtin,
                1 if data["is_published"] else 0, sort_order, ts, ts,
            ),
        )
    elif kind == "topics":
        db.execute(
            """
            INSERT INTO topics(id, space_id, title, category, intro, caution, discussion, lesson_ids, sort_order,
                is_builtin, is_published, ai_assisted, created_at, updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                item_id, space_id, data["title"], data["category"], data["intro"], data["caution"], data["discussion"],
                json.dumps(data["lesson_ids"], ensure_ascii=False), sort_order, is_builtin,
                1 if data["is_published"] else 0, 1 if data["ai_assisted"] else 0, ts, ts,
            ),
        )
    elif kind == "creatives":
        db.execute(
            """
            INSERT INTO creatives(id, space_id, title, description, topic_ids, category, intensity, caution, tags,
                ai_assisted, is_builtin, is_published, sort_order, created_at, updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                item_id, space_id, data["title"], data["description"], json.dumps(data["topic_ids"], ensure_ascii=False),
                data["category"], data["intensity"], data["caution"],
                json.dumps(data["tags"], ensure_ascii=False), 1 if data["ai_assisted"] else 0, is_builtin,
                1 if data["is_published"] else 0, sort_order, ts, ts,
            ),
        )
    else:
        db.execute(
            """
            INSERT INTO review_templates(id, name, description, items, is_builtin, is_published, sort_order, created_at, updated_at)
            VALUES (?,?,?,?,?,?,?,?,?)
            """,
            (
                item_id, data["name"], data["description"], json.dumps(data["items"], ensure_ascii=False),
                is_builtin, 1 if data["is_published"] else 0, sort_order, ts, ts,
            ),
        )
    return item_id


def update_content(
    db: sqlite3.Connection, kind: str, item_id: str, data: dict, actor_name: str
) -> None:
    ts = now_iso()
    if kind == "lessons":
        row = db.execute("SELECT * FROM lessons WHERE id = ?", (item_id,)).fetchone()
        reviewed = 1 if (data["is_safety"] and data["safety_reviewed"]) else 0
        reviewed_by = row["reviewed_by"] if reviewed and row["reviewed_by"] else (actor_name if reviewed else None)
        reviewed_at = row["reviewed_at"] if reviewed and row["reviewed_at"] else (ts if reviewed else None)
        db.execute(
            """
            UPDATE lessons SET title=?, category=?, summary=?, content=?, discussion_prompt=?, safety_note=?,
                sources=?, is_safety=?, safety_reviewed=?, reviewed_by=?, reviewed_at=?, level=?, duration_min=?,
                ai_assisted=?, is_published=?, updated_at=? WHERE id=?
            """,
            (
                data["title"], data["category"], data["summary"], data["content"], data["discussion_prompt"],
                data["safety_note"], json.dumps(data["sources"], ensure_ascii=False), 1 if data["is_safety"] else 0,
                reviewed, reviewed_by, reviewed_at, data["level"], data["duration_min"],
                1 if data["ai_assisted"] else 0, 1 if data["is_published"] else 0, ts, item_id,
            ),
        )
    elif kind == "topics":
        db.execute(
            """
            UPDATE topics SET title=?, category=?, intro=?, caution=?, discussion=?, lesson_ids=?,
                is_published=?, ai_assisted=?, updated_at=? WHERE id=?
            """,
            (
                data["title"], data["category"], data["intro"], data["caution"], data["discussion"],
                json.dumps(data["lesson_ids"], ensure_ascii=False), 1 if data["is_published"] else 0,
                1 if data["ai_assisted"] else 0, ts, item_id,
            ),
        )
    elif kind == "creatives":
        db.execute(
            """
            UPDATE creatives SET title=?, description=?, topic_ids=?, category=?, intensity=?, caution=?,
                tags=?, ai_assisted=?, is_published=?, updated_at=? WHERE id=?
            """,
            (
                data["title"], data["description"], json.dumps(data["topic_ids"], ensure_ascii=False),
                data["category"], data["intensity"], data["caution"], json.dumps(data["tags"], ensure_ascii=False),
                1 if data["ai_assisted"] else 0, 1 if data["is_published"] else 0, ts, item_id,
            ),
        )
    else:
        db.execute(
            "UPDATE review_templates SET name=?, description=?, items=?, is_published=?, updated_at=? WHERE id=?",
            (
                data["name"], data["description"], json.dumps(data["items"], ensure_ascii=False),
                1 if data["is_published"] else 0, ts, item_id,
            ),
        )


def validate_references(
    db: sqlite3.Connection,
    kind: str,
    data: dict,
    incoming_ids: set[str] | None = None,
    only_incoming: bool = False,
    previous: dict | None = None,
) -> None:
    incoming = incoming_ids or set()
    if kind == "topics":
        existing = (set() if only_incoming else {r["id"] for r in db.execute("SELECT id FROM lessons WHERE deleted_at IS NULL").fetchall()}) | incoming
        existing.update((previous or {}).get("lesson_ids", []))
        missing = [lid for lid in data["lesson_ids"] if lid not in existing]
        if missing:
            raise ContentError(f"课程引用不存在：{', '.join(missing)}")
    if kind == "creatives":
        existing = (set() if only_incoming else {r["id"] for r in db.execute("SELECT id FROM topics WHERE space_id IS NULL AND deleted_at IS NULL").fetchall()}) | incoming
        existing.update((previous or {}).get("topic_ids", []))
        missing = [tid for tid in data["topic_ids"] if tid not in existing]
        if missing:
            raise ContentError(f"主题引用不存在：{', '.join(missing)}")


def admin_serialize(kind: str, row: sqlite3.Row) -> dict:
    if kind == "lessons":
        data = serialize_lesson(row, include_content=True)
    elif kind == "topics":
        data = serialize_topic(row)
    elif kind == "creatives":
        data = serialize_creative(row)
    else:
        data = serialize_template(row)
    data["created_at"] = row["created_at"]
    data["updated_at"] = row["updated_at"]
    if "reviewed_by" in row.keys():
        data["reviewed_by"] = row["reviewed_by"]
        data["reviewed_at"] = row["reviewed_at"]
    return data


def export_library(db: sqlite3.Connection) -> dict:
    """Export teaching/creative content ONLY. No personal tables are ever read here."""
    result: dict = {
        "format": "between-content-library",
        "version": 1,
        "exported_at": now_iso(),
        "lessons": [],
        "topics": [],
        "creatives": [],
        "review_templates": [],
    }
    table_kind = {"lessons": "lessons", "topics": "topics", "creatives": "creatives", "review_templates": "templates"}
    for table, kind in table_kind.items():
        where = " WHERE deleted_at IS NULL" + (" AND space_id IS NULL" if table in ("topics", "creatives") else "")
        rows = db.execute(f"SELECT * FROM {table}{where} ORDER BY sort_order, id").fetchall()
        for row in rows:
            item = editable_content(kind, row)
            item["id"] = row["id"]
            item["sort_order"] = row["sort_order"]
            item["is_builtin"] = bool(row["is_builtin"])
            if kind == "topics":
                item["lesson_ids"] = [v for v in item["lesson_ids"] if v in exported_lessons]
            if kind == "creatives":
                item["topic_ids"] = [v for v in item["topic_ids"] if v in exported_topics]
            result[table].append(item)
        if kind == "lessons":
            exported_lessons = {i["id"] for i in result[table]}
        if kind == "topics":
            exported_topics = {i["id"] for i in result[table]}
    result["counts"] = {key: len(result[key]) for key in table_kind}
    return result


def import_library(db: sqlite3.Connection, payload: dict, mode: str, actor_name: str) -> dict:
    if mode not in ("merge", "replace"):
        raise ContentError("导入模式只能是 merge 或 replace")
    if not isinstance(payload, dict) or payload.get("format") != "between-content-library":
        raise ContentError("不是有效的内容库导出文件")
    incoming: dict[str, list[dict]] = {}
    for source_key, kind in (("lessons", "lessons"), ("topics", "topics"), ("creatives", "creatives"), ("review_templates", "templates")):
        items = payload.get(source_key, [])
        if not isinstance(items, list):
            raise ContentError(f"{source_key} 必须是列表")
        normalized_list = []
        for raw in items:
            if not isinstance(raw, dict):
                raise ContentError("导入条目格式不正确")
            item_id = str(raw.get("id", "")).strip()
            if not item_id or len(item_id) > 64 or any(c in item_id for c in " <>\"'\\;"):
                raise ContentError("导入条目的 id 不合法")
            normalized_list.append((item_id, raw))
        incoming[kind] = normalized_list

    # Validate everything first (including references against the union of existing + incoming ids
    # for replace mode, or existing + incoming for merge).
    validated: dict[str, list[tuple[str, dict, dict]]] = {}
    for kind in KINDS:
        validated[kind] = []
        incoming_ids = {item_id for item_id, _ in incoming[kind]}
        reference_ids: set[str] = set()
        if kind == "topics":
            reference_ids = {item_id for item_id, _ in incoming["lessons"]}
        elif kind == "creatives":
            reference_ids = {item_id for item_id, _ in incoming["topics"]}
        for item_id, raw in incoming[kind]:
            existing_row = db.execute(f"SELECT * FROM {KIND_TABLE[kind]} WHERE id = ?", (item_id,)).fetchone()
            if existing_row and existing_row["deleted_at"]:
                raise ContentError(f"条目 {item_id} 已删除，不能重新导入")
            if existing_row and kind in ("topics", "creatives") and existing_row["space_id"] is not None:
                raise ContentError("该 ID 属于空间自定义内容，不能在全局库中覆盖")
            existing = editable_content(kind, existing_row) if existing_row else None
            data = normalize_content(kind, raw, existing)
            validate_references(
                db,
                kind,
                data,
                reference_ids if kind in ("topics", "creatives") else None,
                only_incoming=(mode == "replace" and kind in ("topics", "creatives")),
            )
            if existing_row and kind == "creatives":
                # Keep refusal filters even when the referenced topic was removed from the export.
                for tid in existing["topic_ids"]:
                    if tid not in data["topic_ids"] and db.execute(
                        "SELECT 1 FROM topics WHERE id=? AND deleted_at IS NOT NULL", (tid,)
                    ).fetchone():
                        data["topic_ids"].append(tid)
            validated[kind].append((item_id, data, raw))

    ts = now_iso()
    try:
        if mode == "replace":
            for table in ("review_templates", "creatives", "topics", "lessons"):
                if table in ("creatives", "topics"):
                    db.execute(f"DELETE FROM {table} WHERE space_id IS NULL AND deleted_at IS NULL")
                else:
                    db.execute(f"DELETE FROM {table} WHERE deleted_at IS NULL")
        counts = {}
        # Insert order: lessons, topics, creatives, templates
        for kind in ("lessons", "topics", "creatives", "templates"):
            counts[kind] = 0
            for item_id, data, raw in validated[kind]:
                existing_row = db.execute(f"SELECT * FROM {KIND_TABLE[kind]} WHERE id = ?", (item_id,)).fetchone()
                if existing_row:
                    update_content(db, kind, item_id, data, actor_name)
                else:
                    insert_content(
                        db, kind, data, actor_name,
                        item_id=item_id,
                        is_builtin=1 if raw.get("is_builtin") else 0,
                        space_id=None,
                        sort_order=int(raw.get("sort_order") or 0) or None,
                    )
                counts[kind] += 1
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {
        "mode": mode,
        "counts": {
            "lessons": counts["lessons"],
            "topics": counts["topics"],
            "creatives": counts["creatives"],
            "review_templates": counts["templates"],
        },
    }
