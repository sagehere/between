from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from .utc import now_iso

SEED_DIR = Path(__file__).resolve().parent / "seed_data"

BADGES = [
    {
        "code": "first_plan",
        "name": "初次一起规划",
        "description": "你们创建了第一份共同探索计划。",
        "icon": "moon",
        "sort_order": 1,
    },
    {
        "code": "first_agreement",
        "name": "一拍即合",
        "description": "第一次有一份计划被两个人共同确认商定。",
        "icon": "handshake",
        "sort_order": 2,
    },
    {
        "code": "first_ready",
        "name": "此刻愿意",
        "description": "第一次在开始前，双方都确认此刻仍愿意参与。",
        "icon": "star",
        "sort_order": 3,
    },
    {
        "code": "first_experience",
        "name": "初次同行",
        "description": "第一次共同完成并结束了一次探索计划。",
        "icon": "compass",
        "sort_order": 4,
    },
    {
        "code": "first_diary_share",
        "name": "坦诚一刻",
        "description": "第一次主动把日记整篇或片段分享到共同时间线。",
        "icon": "feather",
        "sort_order": 5,
    },
    {
        "code": "first_shared_review",
        "name": "一起回望",
        "description": "第一次在复盘中主动分享了一项内容。",
        "icon": "leaf",
        "sort_order": 6,
    },
    {
        "code": "mutual_share",
        "name": "彼此倾听",
        "description": "在同一份计划里，两个人都分享了至少一项复盘内容。",
        "icon": "heart",
        "sort_order": 7,
    },
    {
        "code": "three_experiences",
        "name": "三次同行",
        "description": "一起完成并结束了三次探索计划。",
        "icon": "lantern",
        "sort_order": 8,
    },
    {
        "code": "five_moments",
        "name": "五枚回忆",
        "description": "共同时间线上留下了五条主动分享的日记片段。",
        "icon": "shell",
        "sort_order": 9,
    },
]

DEFAULT_TOPIC_LESSONS = {
    "入门与好奇": ["L01", "L02", "L04"],
    "沟通与信任": ["L05", "L07", "L06"],
    "角色与情境": ["L09", "L10", "L11"],
    "感官与氛围": ["L17", "L18", "L20"],
    "仪式与游戏": ["L18", "L19", "L04"],
    "身体与安全": ["L21", "L26", "L25"],
    "心理与情感": ["L13", "L14", "L15"],
    "结束与关怀": ["L29", "L30", "L32"],
}

TOPIC_LESSON_OVERRIDES = {
    "t001": ["L01", "L02"],
    "t007": ["L07", "L02", "L03"],
    "t011": ["L06", "L25"],
    "t012": ["L06", "L25"],
    "t013": ["L07", "L02"],
    "t025": ["L10", "L09"],
    "t026": ["L11", "L09"],
    "t030": ["L12", "L09"],
    "t032": ["L22", "L17", "L25"],
    "t033": ["L22", "L26"],
    "t038": ["L17"],
    "t039": ["L17", "L20"],
    "t040": ["L20", "L27"],
    "t041": ["L23", "L20"],
    "t043": ["L23"],
    "t044": ["L23", "L06"],
    "t053": ["L18"],
    "t054": ["L18", "L29"],
    "t065": ["L24", "L25"],
    "t069": ["L22", "L26"],
    "t070": ["L22", "L26"],
    "t071": ["L22", "L25"],
    "t074": ["L27", "L28"],
    "t075": ["L28"],
    "t076": ["L27"],
    "t079": ["L14", "L29"],
    "t086": ["L14", "L15"],
    "t094": ["L31"],
    "t099": ["L32", "L31"],
}


def _load(name: str) -> list[dict]:
    with open(SEED_DIR / name, encoding="utf-8") as fh:
        return json.load(fh)


def seed_all(conn: sqlite3.Connection) -> None:
    """Insert built-in content that is missing. Never overwrites admin edits."""
    ts = now_iso()

    for row in BADGES:
        conn.execute(
            "INSERT OR IGNORE INTO badges(code, name, description, icon, sort_order) VALUES (?,?,?,?,?)",
            (row["code"], row["name"], row["description"], row["icon"], row["sort_order"]),
        )

    lessons = _load("lessons.json")
    lesson_ids = {item["id"] for item in lessons}
    for idx, item in enumerate(lessons, start=1):
        conn.execute(
            """
            INSERT OR IGNORE INTO lessons(
                id, title, category, summary, content, discussion_prompt, safety_note, sources,
                is_safety, safety_reviewed, reviewed_by, reviewed_at, level, duration_min,
                ai_assisted, is_builtin, is_published, sort_order, created_at, updated_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                item["id"],
                item["title"],
                item["category"],
                item.get("summary", ""),
                item["content"],
                item.get("discussion_prompt", ""),
                item.get("safety_note", ""),
                json.dumps(item.get("sources", []), ensure_ascii=False),
                1 if item.get("is_safety") else 0,
                1 if item.get("safety_reviewed") else 0,
                "内置内容编辑（来源核对）" if item.get("safety_reviewed") else None,
                ts if item.get("safety_reviewed") else None,
                int(item.get("level", 1)),
                int(item.get("duration_min", 6)),
                0,
                1,
                1,
                idx,
                ts,
                ts,
            ),
        )

    for idx, item in enumerate(_load("topics.json"), start=1):
        lesson_links = TOPIC_LESSON_OVERRIDES.get(item["id"]) or DEFAULT_TOPIC_LESSONS[item["category"]]
        lesson_links = [lid for lid in lesson_links if lid in lesson_ids]
        conn.execute(
            """
            INSERT OR IGNORE INTO topics(
                id, title, category, intro, caution, discussion, lesson_ids, sort_order,
                is_builtin, is_published, ai_assisted, created_at, updated_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                item["id"],
                item["title"],
                item["category"],
                item["intro"],
                item.get("caution", ""),
                item.get("discussion", ""),
                json.dumps(lesson_links),
                idx,
                1,
                1,
                0,
                ts,
                ts,
            ),
        )

    creatives = _load("creatives.json")
    for idx, item in enumerate(creatives, start=1):
        conn.execute(
            """
            INSERT OR IGNORE INTO creatives(
                id, title, description, topic_ids, category, intensity, caution, tags,
                ai_assisted, is_builtin, is_published, sort_order, created_at, updated_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                item["id"],
                item["title"],
                item["description"],
                json.dumps(item.get("topic_ids", []), ensure_ascii=False),
                item["category"],
                int(item.get("intensity", 1)),
                item.get("caution", ""),
                json.dumps(item.get("tags", []), ensure_ascii=False),
                0,
                1,
                1,
                idx,
                ts,
                ts,
            ),
        )

    for idx, item in enumerate(_load("review_templates.json"), start=1):
        conn.execute(
            """
            INSERT OR IGNORE INTO review_templates(
                id, name, description, items, is_builtin, is_published, sort_order, created_at, updated_at
            ) VALUES (?,?,?,?,?,?,?,?,?)
            """,
            (
                item["id"],
                item["name"],
                item.get("description", ""),
                json.dumps(item["items"], ensure_ascii=False),
                1,
                1,
                idx,
                ts,
                ts,
            ),
        )

    conn.commit()


def builtin_counts(conn: sqlite3.Connection) -> dict[str, int]:
    return {
        table: conn.execute(f"SELECT COUNT(*) AS n FROM {table} WHERE is_builtin = 1").fetchone()["n"]
        for table in ("lessons", "topics", "creatives", "review_templates")
    }
