from __future__ import annotations

import csv
import io
import json
import sqlite3
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from ..content_admin import (
    ContentError,
    editable_content,
    insert_content,
    normalize_content,
    update_content,
)
from ..deps import get_current_user, get_db, require_space_owner
from ..services import serialize_creative, serialize_topic
from ..utc import now_iso

router = APIRouter(prefix="/library", tags=["space-library"])

KINDS = {"topics": "topics", "creatives": "creatives"}
PREFIX = {"topics": "T", "creatives": "C"}
FIELDS = {
    "topics": ["title", "category", "intro", "caution", "discussion", "lesson_ids", "is_published"],
    "creatives": [
        "title", "description", "category", "intensity", "caution", "tags", "topic_ids", "is_published",
    ],
}
CSV_TEMPLATES = {
    "topics": "key,title,category,intro,caution,discussion,lesson_ids,is_published\n"
    "my-topic,示例主题,沟通与信任,一句话介绍,注意事项,一起讨论的问题,l001|L002,true\n",
    "creatives": "key,title,description,category,intensity,caution,tags,topic_ids,is_published\n"
    "my-play,示例玩法,温和而具体的说明,氛围与感官,1,先确认边界与安全词,温柔|沟通,t001,true\n",
}


class VisibilityBody(BaseModel):
    visible: bool


class BulkBody(BaseModel):
    kind: str
    ids: list[str] = Field(default_factory=list)
    action: str


class ImportBody(BaseModel):
    kind: str
    format: str = "csv"
    content: str = ""


def _kind(kind: str) -> str:
    if kind not in KINDS:
        raise HTTPException(status_code=404, detail="未知的库类型，只能管理主题或创意")
    return kind


def _is_owner_of_item(row: sqlite3.Row, space_id: int) -> bool:
    return row["space_id"] is not None and int(row["space_id"]) == space_id


def _item_view(kind: str, row: sqlite3.Row, hidden: bool, space_id: int) -> dict:
    data = serialize_topic(row) if kind == "topics" else serialize_creative(row)
    data.update(
        {
            "is_global": row["space_id"] is None,
            "owned": _is_owner_of_item(row, space_id),
            "hidden_in_space": bool(hidden),
            "visible": bool(row["is_published"]) and not hidden and row["archived_at"] is None,
            "archived": row["archived_at"] is not None,
        }
    )
    return data


@router.get("")
def library_overview(
    user: dict = Depends(require_space_owner),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    space_id = int(user["space_id"])
    result: dict = {}
    for kind in ("topics", "creatives"):
        rows = db.execute(
            f"""
            SELECT x.*, h.item_id AS hidden_id
            FROM {kind} x
            LEFT JOIN space_content_hides h
              ON h.space_id = ? AND h.kind = ? AND h.item_id = x.id
            WHERE x.deleted_at IS NULL AND (x.space_id IS NULL OR x.space_id = ?)
            ORDER BY (x.space_id IS NOT NULL), x.sort_order, x.id
            """,
            (space_id, "topic" if kind == "topics" else "creative", space_id),
        ).fetchall()
        result[kind] = [
            _item_view(kind, row, row["hidden_id"] is not None, space_id) for row in rows
        ]
    return result


def _owned_row(
    db: sqlite3.Connection, kind: str, item_id: str, space_id: int
) -> sqlite3.Row:
    row = db.execute(f"SELECT * FROM {kind} WHERE deleted_at IS NULL AND id = ?", (item_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="内容不存在")
    if not _is_owner_of_item(row, space_id):
        raise HTTPException(status_code=403, detail="公共内容只能由站点管理员修改；这里只能隐藏")
    return row


@router.put("/items/{kind}/{item_id}")
def edit_library_item(
    kind: str,
    item_id: str,
    payload: dict[str, Any],
    user: dict = Depends(require_space_owner),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    kind = _kind(kind)
    row = _owned_row(db, kind, item_id, int(user["space_id"]))
    try:
        data = normalize_content(kind, payload, editable_content(kind, row))
        _validate_scoped_references(db, kind, data, int(user["space_id"]))
        update_content(db, kind, item_id, data, user["display_name"])
        db.commit()
    except ContentError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc))
    row = db.execute(f"SELECT * FROM {kind} WHERE deleted_at IS NULL AND id = ?", (item_id,)).fetchone()
    return _item_view(kind, row, False, int(user["space_id"]))


@router.patch("/items/{kind}/{item_id}/visibility")
def set_library_visibility(
    kind: str,
    item_id: str,
    body: VisibilityBody,
    user: dict = Depends(require_space_owner),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    kind = _kind(kind)
    space_id = int(user["space_id"])
    row = db.execute(f"SELECT * FROM {kind} WHERE deleted_at IS NULL AND id = ?", (item_id,)).fetchone()
    if row is None or (row["space_id"] is not None and int(row["space_id"]) != space_id):
        raise HTTPException(status_code=404, detail="内容不存在")
    if row["archived_at"]:
        raise HTTPException(status_code=409, detail="归档内容请先恢复，再调整可见性")
    hide_kind = "topic" if kind == "topics" else "creative"
    if row["space_id"] is None:
        if not row["is_published"] and body.visible:
            raise HTTPException(status_code=409, detail="该公共内容已被站点管理员隐藏，空间不能重新发布")
        if body.visible:
            db.execute(
                "DELETE FROM space_content_hides WHERE space_id = ? AND kind = ? AND item_id = ?",
                (space_id, hide_kind, item_id),
            )
        else:
            db.execute(
                "INSERT OR REPLACE INTO space_content_hides(space_id, kind, item_id, hidden_at) VALUES (?,?,?,?)",
                (space_id, hide_kind, item_id, now_iso()),
            )
    else:
        db.execute(
            f"UPDATE {kind} SET is_published = ?, updated_at = ? WHERE id = ?",
            (1 if body.visible else 0, now_iso(), item_id),
        )
    db.commit()
    row = db.execute(f"SELECT * FROM {kind} WHERE deleted_at IS NULL AND id = ?", (item_id,)).fetchone()
    hidden = db.execute(
        "SELECT 1 FROM space_content_hides WHERE space_id = ? AND kind = ? AND item_id = ?",
        (space_id, hide_kind, item_id),
    ).fetchone() is not None
    return _item_view(kind, row, hidden, space_id)


@router.post("/bulk")
def bulk_library_action(
    body: BulkBody,
    user: dict = Depends(require_space_owner),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    kind = _kind(body.kind)
    space_id = int(user["space_id"])
    hide_kind = "topic" if kind == "topics" else "creative"
    if body.action not in ("hide", "show", "archive", "restore"):
        raise HTTPException(status_code=422, detail="未知的批量操作")
    db.execute("BEGIN IMMEDIATE")
    changed = 0
    try:
        for item_id in list(dict.fromkeys(body.ids)):
            row = db.execute(f"SELECT * FROM {kind} WHERE deleted_at IS NULL AND id = ?", (item_id,)).fetchone()
            if row is None or (row["space_id"] is not None and int(row["space_id"]) != space_id):
                continue
            owned = row["space_id"] is not None
            if body.action == "hide":
                if owned:
                    db.execute(f"UPDATE {kind} SET is_published = 0, updated_at = ? WHERE id = ?", (now_iso(), item_id))
                else:
                    db.execute(
                        "INSERT OR REPLACE INTO space_content_hides(space_id, kind, item_id, hidden_at) VALUES (?,?,?,?)",
                        (space_id, hide_kind, item_id, now_iso()),
                    )
                changed += 1
            elif body.action == "show":
                if not owned:
                    cursor = db.execute(
                        "DELETE FROM space_content_hides WHERE space_id = ? AND kind = ? AND item_id = ?",
                        (space_id, hide_kind, item_id),
                    )
                    changed += cursor.rowcount
                elif row["is_published"] == 0 and not row["archived_at"]:
                    db.execute(f"UPDATE {kind} SET is_published = 1, updated_at = ? WHERE id = ?", (now_iso(), item_id))
                    changed += 1
            elif body.action == "archive" and owned and not row["archived_at"]:
                ts = now_iso()
                db.execute(
                    f"UPDATE {kind} SET is_published = 0, archived_at = ?, updated_at = ? WHERE id = ?",
                    (ts, ts, item_id),
                )
                changed += 1
            elif body.action == "restore" and owned and row["archived_at"]:
                db.execute(
                    f"UPDATE {kind} SET archived_at = NULL, is_published = 0, updated_at = ? WHERE id = ?",
                    (now_iso(), item_id),
                )
                changed += 1
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {"changed": changed, "action": body.action, "kind": kind}


def _parse_list(value: Any) -> list[str]:
    if value is None or value == "":
        return []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if not isinstance(value, str):
        raise ContentError("应为文本列表")
    text = value.strip()
    if text.startswith("["):
        try:
            parsed = json.loads(text)
        except ValueError:
            raise ContentError("列表字段 JSON 格式不正确")
        if not isinstance(parsed, list):
            raise ContentError("应为文本列表")
        return [str(item).strip() for item in parsed if str(item).strip()]
    return [part.strip() for part in text.replace("\n", "|").split("|") if part.strip()]


def _parse_import_rows(format: str, content: str) -> list[dict]:
    if format == "csv":
        if not content.strip():
            raise ContentError("请粘贴或上传 CSV 内容")
        reader = csv.DictReader(io.StringIO(content.lstrip("\ufeff")))
        if not reader.fieldnames:
            raise ContentError("CSV 缺少表头")
        rows = []
        for row in reader:
            cleaned = {str(k).strip(): (v or "").strip() for k, v in row.items() if k is not None}
            if any(cleaned.values()):
                rows.append(cleaned)
    elif format == "json":
        try:
            parsed = json.loads(content)
        except ValueError:
            raise ContentError("JSON 格式不正确")
        if isinstance(parsed, dict):
            parsed = parsed.get("items", [])
        if not isinstance(parsed, list):
            raise ContentError("JSON 导入需要条目数组")
        rows = [dict(item) for item in parsed if isinstance(item, dict)]
        if len(rows) != len(parsed):
            raise ContentError("JSON 导入的每个条目都必须是对象")
    else:
        raise ContentError("导入格式只能是 csv 或 json")
    if len(rows) > 500:
        raise ContentError("单次最多导入 500 条")
    return rows


def _resolve_topic_refs(
    db: sqlite3.Connection, space_id: int, refs: list[str], keys: dict[str, str]
) -> list[str]:
    resolved = []
    for ref in refs:
        if ref in keys:
            target = keys[ref]
        else:
            target = ref
        row = db.execute("SELECT id FROM topics WHERE id = ?", (target,)).fetchone()
        if row is None:
            raise ContentError(f"关联主题不存在：{ref}")
        exists = db.execute(
            "SELECT 1 FROM topics WHERE deleted_at IS NULL AND id = ? AND (space_id IS NULL OR space_id = ?)",
            (target, space_id),
        ).fetchone()
        if exists is None:
            raise ContentError(f"无权关联其他空间的主题：{ref}")
        resolved.append(target)
    return list(dict.fromkeys(resolved))


def _validate_scoped_references(
    db: sqlite3.Connection, kind: str, data: dict, space_id: int, keys: dict[str, str] | None = None
) -> None:
    if kind == "topics":
        known = {r["id"] for r in db.execute("SELECT id FROM lessons WHERE deleted_at IS NULL").fetchall()}
        missing = [lid for lid in data["lesson_ids"] if lid not in known]
        if missing:
            raise ContentError("关联课程不存在：" + "、".join(missing))
    elif kind == "creatives":
        data["topic_ids"] = _resolve_topic_refs(db, space_id, data["topic_ids"], keys or {})


def _prepare_import(
    db: sqlite3.Connection, kind: str, rows: list[dict], space_id: int
) -> tuple[list[dict], list[dict]]:
    """Validate a complete import. Returns (prepared, errors); no writes."""
    errors: list[dict] = []
    prepared: list[dict] = []
    seen_keys: dict[str, str] = {}
    for index, raw in enumerate(rows, start=2):
        prefix = f"第 {index} 行：" if index else ""
        try:
            key = str(raw.get("key", "")).strip()
            item_id = str(raw.get("id", "")).strip()
            existing_row = None
            if item_id:
                existing_row = db.execute(
                    f"SELECT * FROM {kind} WHERE deleted_at IS NULL AND id = ?", (item_id,)
                ).fetchone()
                if existing_row is None:
                    raise ContentError("ID 不存在；新条目请留空 id")
                if existing_row["space_id"] is None or int(existing_row["space_id"]) != space_id:
                    raise ContentError("不能通过导入修改公共内容或其他空间的内容")
            else:
                item_id = f"{PREFIX[kind]}-SP-{uuid.uuid4().hex[:10].upper()}"
            if key:
                if key in seen_keys:
                    raise ContentError("key 在本批次中重复")
                seen_keys[key] = item_id
            parsed = dict(raw)
            if kind == "topics":
                for field in ("lesson_ids",):
                    parsed[field] = _parse_list(raw.get(field))
            else:
                for field in ("tags", "topic_ids"):
                    parsed[field] = _parse_list(raw.get(field))
            if "is_published" not in parsed or parsed.get("is_published") == "":
                parsed["is_published"] = True
            elif isinstance(parsed.get("is_published"), str):
                parsed["is_published"] = parsed["is_published"].strip().lower() in ("1", "true", "yes", "on")
            data = normalize_content(
                kind,
                parsed,
                editable_content(kind, existing_row) if existing_row else None,
            )
            data["topic_ids"] = data.get("topic_ids", [])
            prepared.append(
                {
                    "id": item_id,
                    "key": key,
                    "is_new": existing_row is None,
                    "data": data,
                    "_raw_topic_refs": list(data["topic_ids"]) if kind == "creatives" else None,
                }
            )
        except ContentError as exc:
            errors.append({"row": index, "message": prefix + str(exc)})

    if errors:
        return prepared, errors

    try:
        for item in prepared:
            if kind == "topics":
                _validate_scoped_references(db, kind, item["data"], space_id)
            else:
                # References still in key form are resolved against this batch.
                item["data"]["topic_ids"] = _resolve_topic_refs(
                    db, space_id, item["_raw_topic_refs"], seen_keys
                )
    except ContentError as exc:
        errors.append({"row": 0, "message": str(exc)})
    return prepared, errors


def _preview_payload(kind: str, prepared: list[dict], errors: list[dict]) -> dict:
    return {
        "kind": kind,
        "valid": not errors,
        "count": len(prepared),
        "create_count": sum(1 for item in prepared if item["is_new"]),
        "update_count": sum(1 for item in prepared if not item["is_new"]),
        "errors": errors,
        "preview": [
            {
                "key": item["key"],
                "id": item["id"],
                "title": item["data"].get("title", ""),
                "action": "create" if item["is_new"] else "update",
            }
            for item in prepared[:100]
        ],
    }


@router.post("/import/preview")
def preview_import(
    body: ImportBody,
    user: dict = Depends(require_space_owner),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    kind = _kind(body.kind)
    try:
        rows = _parse_import_rows(body.format, body.content)
    except ContentError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    prepared, errors = _prepare_import(db, kind, rows, int(user["space_id"]))
    return _preview_payload(kind, prepared, errors)


@router.post("/import")
def commit_import(
    body: ImportBody,
    user: dict = Depends(require_space_owner),
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    kind = _kind(body.kind)
    try:
        rows = _parse_import_rows(body.format, body.content)
    except ContentError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    prepared, errors = _prepare_import(db, kind, rows, int(user["space_id"]))
    if errors:
        raise HTTPException(status_code=422, detail=errors[0]["message"])
    db.execute("BEGIN IMMEDIATE")
    try:
        # Re-check the whole batch under the write lock: an ID may have been
        # created or changed since preview.
        prepared, errors = _prepare_import(db, kind, rows, int(user["space_id"]))
        if errors:
            raise HTTPException(status_code=409, detail=errors[0]["message"])
        for item in prepared:
            item_id = item["id"]
            data = item["data"]
            if item["is_new"]:
                insert_content(
                    db, kind, data, user["display_name"], item_id=item_id,
                    is_builtin=0, space_id=int(user["space_id"]),
                )
            else:
                update_content(db, kind, item_id, data, user["display_name"])
                db.execute(
                    f"UPDATE {kind} SET archived_at = NULL, is_published = ?, updated_at = ? WHERE id = ?",
                    (1 if data["is_published"] else 0, now_iso(), item_id),
                )
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise
    return _preview_payload(kind, prepared, [])


@router.get("/template/{kind}")
def download_template(kind: str) -> PlainTextResponse:
    kind = _kind(kind)
    return PlainTextResponse(
        CSV_TEMPLATES[kind],
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{kind}-template.csv"'},
    )
