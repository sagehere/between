from __future__ import annotations

import dataclasses
import json
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.backup import main, BackupError, MAGIC, create_backup, read_backup_manifest, restore_backup
from app.main import create_app
from support import (
    ALICE_PASSWORD,
    BOB_PASSWORD,
    Env,
    confirm,
    create_plan,
    ended_plan,
    ready_plan,
    start_plan,
    submit_review,
)


def _types(home: dict) -> list[str]:
    return [card["type"] for card in home["cards"]]


def _find_card(home: dict, type_: str, **conditions) -> dict | None:
    for card in home["cards"]:
        if card["type"] != type_:
            continue
        if all(card.get(key) == value for key, value in conditions.items()):
            return card
    return None


def test_dynamic_home_priorities_differ_for_each_person(env, couple):
    a, b = couple["a"], couple["b"]
    alice, bob = couple["alice"], couple["bob"]
    home_a = a.get("/api/home").json()
    home_b = b.get("/api/home").json()
    assert home_a["greeting"] and home_a["subtitle"] and "星期" in home_a["date_label"]
    assert [c["priority"] for c in home_a["cards"]] == sorted((c["priority"] for c in home_a["cards"]), reverse=True)
    assert home_a["cards"][0]["type"] == "lesson"
    assert home_a["cards"][0]["lesson_id"] == "L01"
    assert home_b["cards"][0]["lesson_id"] == "L01"

    # Personal learning progress: Bob finishes L01, so their next lessons differ.
    b.put("/api/lessons/L01/progress", json={"status": "completed"})
    home_a = a.get("/api/home").json()
    home_b = b.get("/api/home").json()
    assert _find_card(home_a, "lesson")["lesson_id"] == "L01"
    assert _find_card(home_b, "lesson")["lesson_id"] == "L02"
    assert home_a["stats"]["lessons_completed"] == 0 and home_b["stats"]["lessons_completed"] == 1

    # Upcoming plan: before plan, lesson is first; once a plan is due the plan card takes priority.
    soon = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat().replace("+00:00", "Z")
    plan = create_plan(a, alice["id"], bob["id"], scheduled_at=soon)
    pid = plan["id"]
    home_a = a.get("/api/home").json()
    home_b = b.get("/api/home").json()
    card_a = home_a["cards"][0]
    card_b = home_b["cards"][0]
    assert card_a["type"] == "plan" and card_a["needed"] is True and card_a["action_label"] == "确认分工与内容"
    assert card_b["type"] == "plan" and card_b["needed"] is True
    assert "即将开始" in card_a["reason"]
    # After Alice confirms: her card changes to waiting-for-partner, Bob still needs to confirm.
    confirm(a, pid, 1)
    home_a = a.get("/api/home").json()
    home_b = b.get("/api/home").json()
    assert home_a["cards"][0]["needed"] is False and home_a["cards"][0]["note"].startswith("你已确认这一版计划")
    assert home_b["cards"][0]["needed"] is True and home_b["cards"][0]["action_label"] == "确认分工与内容"
    # Both confirmed first round -> both need their pre-start confirmation.
    confirm(b, pid, 1)
    home_a = a.get("/api/home").json()
    home_b = b.get("/api/home").json()
    for home in (home_a, home_b):
        top = home["cards"][0]
        assert top["type"] == "plan" and top["state"] == "agreed" and top["needed"] is True
        assert top["action_label"] == "开始前再次确认"
    # Alice confirms readiness, Bob hasn't yet -> different next steps.
    confirm(a, pid, 2)
    home_a = a.get("/api/home").json()
    home_b = b.get("/api/home").json()
    assert home_a["cards"][0]["needed"] is False and "等待伴侣" in home_a["cards"][0]["note"]
    assert home_b["cards"][0]["needed"] is True and home_b["cards"][0]["action_label"] == "开始前再次确认"
    # Bob confirms too -> both see ready state with the option to view or withdraw.
    confirm(b, pid, 2)
    home_a = a.get("/api/home").json()
    home_b = b.get("/api/home").json()
    for home in (home_a, home_b):
        top = home["cards"][0]
        assert top["state"] == "ready" and top["state_label"] == "双方当前愿意开始"
        assert top["can_start"] is True and "撤回" in top["note"]

    # Start and end; now the pending personal review outranks lessons.
    start = a.post(f"/api/plans/{pid}/start").json()
    home_a = a.get("/api/home").json()
    assert home_a["cards"][0]["type"] == "plan" and home_a["cards"][0]["state"] == "in_progress"
    end = b.post(f"/api/plans/{pid}/end").json()
    home_a = a.get("/api/home").json()
    home_b = b.get("/api/home").json()
    assert home_a["cards"][0]["type"] == "review" and home_a["cards"][0]["action_label"] == "填写你的复盘"
    assert home_b["cards"][0]["type"] == "review" and home_b["cards"][0]["needed"] is True
    # Reviews are independent: Alice submits, Bob still has a pending review.
    items = next(t["items"] for t in a.get("/api/review-templates").json()["items"] if t["id"] == "R02")
    submit_review(
        a, pid,
        {"comfort": 4, "satisfaction": 4, "will_again": 5, "one_word": "安静"},
        ["one_word"], template_id="R02", template_items=items,
    )
    home_a = a.get("/api/home").json()
    home_b = b.get("/api/home").json()
    assert _find_card(home_a, "review") is None
    done_a = _find_card(home_a, "review_done")
    assert done_a is not None and done_a["action_label"] == "回看自己的记录"
    assert home_a["cards"][0]["type"] == "lesson"  # done review is lower priority than learning
    assert home_b["cards"][0]["type"] == "review" and home_b["cards"][0]["needed"] is True
    # The partner's home never reveals Alice's review answers or unshared fields.
    assert "安静" not in json.dumps(home_b, ensure_ascii=False)


def test_common_interest_cards_only_show_matched_topics(env, couple):
    a, b = couple["a"], couple["b"]
    a.put("/api/preferences/t001", json={"choice": "interested"})
    b.put("/api/preferences/t001", json={"choice": "curious"})
    home = b.get("/api/home").json()
    match = _find_card(home, "match")
    assert match is not None and match["level"] == "learn" and match["creative_titles"] == []
    assert all(card.get("topic_id") != "t001" or card["type"] == "match" for card in home["cards"])
    b.put("/api/preferences/t001", json={"choice": "interested"})
    match = _find_card(b.get("/api/home").json(), "match")
    assert match is not None and match["level"] == "creative" and match["creative_titles"]


def test_admin_content_crud_export_import_and_privacy(env, couple):
    a, b = couple["a"], couple["b"]
    alice, bob = couple["alice"], couple["bob"]
    # Non-admin access is forbidden.
    for method, path in (
        ("get", "/api/admin/overview"),
        ("get", "/api/admin/content/lessons"),
        ("get", "/api/admin/export"),
        ("post", "/api/admin/import"),
        ("get", "/api/admin/candidates"),
    ):
        response = getattr(b, method)(path) if method == "get" else getattr(b, method)(path, json={})
        assert response.status_code == 403, (method, path)

    overview = a.get("/api/admin/overview").json()
    assert overview["counts"]["lessons"]["total"] == 32
    assert overview["counts"]["topics"]["total"] == 100
    assert overview["counts"]["creatives"]["total"] == 100
    assert overview["counts"]["templates"]["total"] == 8
    assert overview["ai"]["configured"] is False
    assert "不包含个人日记" in overview["scope_note"]

    # Create a lesson via the admin API; it becomes part of the official library.
    created = a.post(
        "/api/admin/content/lessons",
        json={
            "title": "管理员新增课程：慢速呼吸",
            "category": "氛围与仪式感",
            "summary": "用共同呼吸放慢节奏。",
            "content": "一起坐下来，慢慢呼吸。" * 20,
            "discussion_prompt": "你们喜欢怎样的节奏？",
            "level": 1,
            "duration_min": 4,
            "is_published": True,
        },
    )
    assert created.status_code == 200, created.text
    new_lesson = created.json()
    new_id = new_lesson["id"]
    assert new_lesson["is_builtin"] is False and new_lesson["is_published"] is True
    assert any(item["id"] == new_id for item in b.get("/api/lessons").json()["items"])
    # Edit it.
    r = a.put(f"/api/admin/content/lessons/{new_id}", json={"title": "管理员编辑后的课程：慢速呼吸"})
    assert r.status_code == 200, r.text
    assert r.json()["title"] == "管理员编辑后的课程：慢速呼吸"
    assert a.put(f"/api/admin/content/lessons/{new_id}", json={"is_published": True, "title": "  "}).status_code == 422
    # Hide it: users no longer see it, admin still can.
    r = a.patch(f"/api/admin/content/lessons/{new_id}/visibility", json={"is_published": False})
    assert r.status_code == 200 and r.json()["is_published"] is False
    assert all(item["id"] != new_id for item in b.get("/api/lessons").json()["items"])
    assert b.get(f"/api/lessons/{new_id}").status_code == 404
    assert any(item["id"] == new_id for item in a.get("/api/admin/content/lessons").json()["items"])
    # Built-in content can be hidden and shown; custom content can be deleted.
    r = a.patch("/api/admin/content/lessons/L01/visibility", json={"is_published": False})
    assert r.status_code == 200
    assert len(b.get("/api/lessons").json()["items"]) == 31
    assert a.patch("/api/admin/content/lessons/L01/visibility", json={"is_published": True}).status_code == 200
    assert len(b.get("/api/lessons").json()["items"]) == 32  # custom lesson is still hidden
    assert a.delete(f"/api/admin/content/lessons/{new_id}").status_code == 200
    assert a.delete(f"/api/admin/content/lessons/{new_id}").status_code == 404
    # Admin can also add a topic, a creative referencing existing topic/lesson ids, and a template.
    r = a.post(
        "/api/admin/content/topics",
        json={"title": "自定义主题：窗边看雨", "category": "氛围与感官", "intro": "一起听雨。", "caution": "注意关窗保暖。", "discussion": "雨天让你想到什么？", "lesson_ids": ["L17"], "is_published": True},
    )
    assert r.status_code == 200, r.text
    topic_id = r.json()["id"]
    r = a.post(
        "/api/admin/content/creatives",
        json={"title": "听雨十分钟", "description": "关掉屏幕，一起听十分钟雨声。", "category": "氛围与感官", "intensity": 1, "caution": "注意保暖。", "tags": ["雨"], "topic_ids": [topic_id], "is_published": True},
    )
    assert r.status_code == 200, r.text
    custom_creative_id = r.json()["id"]
    assert a.post(
        "/api/admin/content/creatives",
        json={"title": "坏引用", "description": "x", "category": "氛围与感官", "intensity": 1, "topic_ids": ["does-not-exist"]},
    ).status_code == 422
    r = a.post(
        "/api/admin/content/templates",
        json={
            "name": "自定义复盘", "description": "测试模板", "is_published": True,
            "items": [
                {"key": "comfort", "label": "舒适度", "type": "scale", "min": 1, "max": 5},
                {"key": "note", "label": "想说的话", "type": "text"},
            ],
        },
    )
    assert r.status_code == 200, r.text
    template_id = r.json()["id"]
    assert a.post("/api/admin/content/templates", json={"name": "空模板", "items": []}).status_code == 422
    assert template_id in {t["id"] for t in b.get("/api/review-templates").json()["items"]}
    # Remove the custom content again before testing builtin counts.
    assert a.delete(f"/api/admin/content/creatives/{custom_creative_id}").status_code == 200
    assert a.delete(f"/api/admin/content/templates/{template_id}").status_code == 200
    assert a.delete(f"/api/admin/content/topics/{topic_id}").status_code == 200

    # Add personal data that must never appear in the library export.
    diary_secret = "EXPORT_PRIVATE_DIARY_TEXT_绝不导出"
    diary = a.post("/api/diary", json={"title": "EXPORT_PRIVATE_DIARY_TITLE", "content": diary_secret}).json()
    a.post(f"/api/diary/{diary['id']}/share", json={"mode": "full"})
    a.put("/api/preferences/t009", json={"choice": "interested"})
    plan = ended_plan(a, b, alice["id"], bob["id"], title="EXPORT_PRIVATE_PLAN_TITLE_并不私密但也不必导出", description="PLAN_EXPORT_SECRET")
    items = next(t["items"] for t in a.get("/api/review-templates").json()["items"] if t["id"] == "R02")
    submit_review(a, plan["id"], {"comfort": 4, "satisfaction": 4, "will_again": 4, "one_word": "EXPORT_REVIEW_SECRET_文字"}, ["one_word"], template_id="R02", template_items=items)
    exported = a.get("/api/admin/export").json()
    assert set(exported.keys()) == {"format", "version", "exported_at", "lessons", "topics", "creatives", "review_templates", "counts"}
    assert exported["format"] == "between-content-library"
    original_l01_title = exported["lessons"][0]["title"]
    text = json.dumps(exported, ensure_ascii=False)
    for secret in (diary_secret, "EXPORT_PRIVATE_DIARY_TITLE", "EXPORT_PRIVATE_PLAN_TITLE", "PLAN_EXPORT_SECRET", "EXPORT_REVIEW_SECRET", "interested", "小月", "阿川"):
        assert secret not in text
    assert exported["counts"]["lessons"] == 32
    assert exported["counts"]["topics"] == 100
    assert exported["counts"]["creatives"] == 100
    assert exported["counts"]["review_templates"] == 8
    # Export/import only touch content tables: personal data survives a replace import.
    r = a.post("/api/admin/import", json={"mode": "replace", "data": exported})
    assert r.status_code == 200, r.text
    assert r.json()["mode"] == "replace"
    assert len(a.get("/api/diary").json()["items"]) == 1
    assert a.get("/api/diary").json()["items"][0]["content"] == diary_secret
    assert a.get("/api/preferences/me").json()["items"][0]["topic_id"] == "t009"
    assert a.get("/api/plans").json()["items"][0]["id"] == plan["id"]
    # Merge import can add or edit content; an invalid safety lesson is rejected atomically.
    modified = json.loads(json.dumps(exported))
    modified["lessons"][0]["title"] = "导入后修改的标题"
    r = a.post("/api/admin/import", json={"mode": "merge", "data": modified})
    assert r.status_code == 200 and r.json()["counts"]["lessons"] == 32
    assert a.get("/api/lessons/L01").json()["title"] == "导入后修改的标题"
    bad = json.loads(json.dumps(exported))
    bad["lessons"].append(
        {
            "id": "X-UNSAFE", "title": "未核验安全课程", "category": "安全教育", "content": "内容" * 30,
            "is_safety": True, "safety_reviewed": False, "is_published": True, "sources": [],
        }
    )
    r = a.post("/api/admin/import", json={"mode": "merge", "data": bad})
    assert r.status_code == 422
    assert a.get("/api/lessons/L01").json()["title"] == "导入后修改的标题"  # atomic failure: nothing changed
    # Restore the exported (original) library via replace.
    assert a.post("/api/admin/import", json={"mode": "replace", "data": exported}).status_code == 200
    assert a.get("/api/lessons/L01").json()["title"] == original_l01_title
    assert len(a.get("/api/lessons").json()["items"]) == 32
    # An unrelated export format / random payload is refused.
    assert a.post("/api/admin/import", json={"mode": "replace", "data": {"foo": "bar"}}).status_code == 422
    # Hidden custom lesson from earlier was deleted; builtin topic data untouched.
    assert len(b.get("/api/creatives").json()["items"]) == 100


def test_creative_library_search_and_filters(env, couple):
    a = couple["a"]
    all_items = a.get("/api/creatives").json()["items"]
    assert len(all_items) == 100
    q = a.get("/api/creatives", params={"q": "日记"}).json()["items"]
    assert q and all("日记" in (i["title"] + i["description"] + " ".join(i["tags"])) for i in q)
    cat = all_items[0]["category"]
    filtered = a.get("/api/creatives", params={"category": cat}).json()["items"]
    assert filtered and all(i["category"] == cat for i in filtered)
    low = a.get("/api/creatives", params={"intensity": 1}).json()["items"]
    assert low and all(i["intensity"] == 1 for i in low)
    # Creatives alone never claim consent or change matches.
    assert a.get("/api/matches").json()["items"] == []


def test_encrypted_backup_restore_roundtrip(env, couple):
    a, b = couple["a"], couple["b"]
    alice, bob = couple["alice"], couple["bob"]
    secret = "BACKUP_SECRET_日记内容需要恢复"
    diary = a.post("/api/diary", json={"title": "BACKUP_PRIVATE_TITLE", "content": secret}).json()
    a.put("/api/preferences/t001", json={"choice": "interested"})
    b.put("/api/preferences/t001", json={"choice": "interested"})
    plan = create_plan(a, alice["id"], bob["id"], title="BACKUP_PLAN_TITLE_一起看月亮")
    ready_plan(a, b, plan["id"])

    assert a.delete("/api/admin/content/lessons/L01").is_success
    out_dir = env.base / "backups"
    backup_file = create_backup(env.settings.db_path, env.backup_key, out_dir)
    assert backup_file.exists() and backup_file.stat().st_size > 1000
    raw = backup_file.read_bytes()
    assert raw.startswith(MAGIC)
    # The backup is encrypted: no SQLite header, no plaintext secrets.
    assert b"SQLite format 3" not in raw
    for needle in (secret, "BACKUP_PRIVATE_TITLE", "BACKUP_PLAN_TITLE", "alice", "t001"):
        assert needle.encode("utf-8") not in raw
    # A different key cannot read it.
    import pytest

    with pytest.raises(BackupError):
        read_backup_manifest(backup_file, Env("wrongkey").backup_key)
    manifest = read_backup_manifest(backup_file, env.backup_key)
    assert manifest["format"] == "between-encrypted-backup"
    assert manifest["files"] == ["between.sqlite3"]
    assert env.encryption_key not in json.dumps(manifest)

    # Restore into an isolated location and start a new app instance against it.
    target = env.base / "restored" / "between.sqlite3"
    target.parent.mkdir(parents=True, exist_ok=True)
    result = restore_backup(backup_file, env.backup_key, target)
    assert result["restored_to"] == str(target)
    assert target.exists()
    restored_app = create_app(dataclasses.replace(env.settings, db_path=target))
    client = TestClient(restored_app)
    r = client.post("/api/auth/login", json={"username": "alice", "password": ALICE_PASSWORD})
    assert r.status_code == 200, r.text
    assert client.get("/api/lessons/L01").status_code == 404
    restored_diary = client.get("/api/diary").json()["items"]
    assert len(restored_diary) == 1 and restored_diary[0]["content"] == secret
    assert restored_diary[0]["title"] == "BACKUP_PRIVATE_TITLE"
    assert client.get("/api/preferences/me").json()["items"][0]["choice"] == "interested"
    restored_plan = client.get("/api/plans").json()["items"][0]
    assert restored_plan["title"] == "BACKUP_PLAN_TITLE_一起看月亮"
    assert restored_plan["state"] == "ready"
    # The source database still works after backup.
    assert a.get("/api/diary").json()["items"][0]["content"] == secret
    # Restoring again over an existing database keeps the previous one aside.
    result2 = restore_backup(backup_file, env.backup_key, target)
    assert result2["previous_db_moved_to"] and result2["previous_db_moved_to"] != str(target)
    assert target.exists()


def test_backup_requires_separate_key(env, monkeypatch):
    monkeypatch.delenv("APP_BACKUP_KEY", raising=False)
    monkeypatch.delenv("APP_BACKUP_KEY_FILE", raising=False)
    monkeypatch.setenv("APP_ENCRYPTION_KEY", env.encryption_key)
    assert main(["create", "--db", str(env.settings.db_path), "--out", str(env.base)]) == 2
    assert not list(env.base.glob("*.enc"))


def test_public_batch_lifecycle(env, couple):
    from app.db import connect
    from app.seed import seed_all
    a, b = couple["a"], couple["b"]
    old = a.get("/api/admin/export").json()
    for kind in ("lessons", "topics", "creatives", "templates"):
        url = "/api/admin/content/" + kind
        first = next(i for i in a.get(url).json()["items"] if i["is_builtin"] and i["is_published"])
        key = first["id"]
        payload = {"ids":[key], "action":"delete"}
        assert b.post(url+"/batch", json=payload).status_code == 403
        assert a.post(url+"/batch", json=dict(payload, ids=[key, "missing"])).status_code == 404
        for action in ("hide","show","delete"):
            assert a.post(url+"/batch", json=dict(payload, action=action)).is_success
        assert a.patch(f"{url}/{key}/visibility", json={"is_published":True}).status_code == 404
        assert key not in [i["id"] for i in a.get(url).json()["items"]]
    assert a.post("/api/admin/import", json={"mode":"replace", "data":old}).status_code == 422
    exported = a.get("/api/admin/export").json()
    assert a.post("/api/admin/import", json={"mode":"replace", "data":exported}).is_success
    db = connect(env.settings.db_path)
    seed_all(db, force_refresh=True)
    for table in ("lessons","topics","creatives","review_templates"):
        assert db.execute(f"SELECT count(*) FROM {table} WHERE deleted_at IS NOT NULL AND is_published=0").fetchone()[0] == 1
    db.close()
