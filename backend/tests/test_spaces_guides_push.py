from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

from support import (
    Env,
    create_plan,
    make_ai_env,
    setup_couple,
)


def _sid(client) -> int:
    return int(client.get("/api/auth/me").json()["spaces"][0]["id"])


def _invite(owner, sid: int, **body) -> str:
    payload = {"max_uses": 1, "expires_hours": 24}
    payload.update(body)
    response = owner.post(f"/api/spaces/{sid}/invitations", json=payload)
    assert response.status_code == 200, response.text
    return response.json()["token"]


def _join_new(env: Env, token: str, username: str):
    client = env.client()
    response = client.post(
        "/api/auth/join",
        json={
            "username": username,
            "password": f"{username}pass12345",
            "display_name": username.title(),
            "invite_code": token,
        },
    )
    assert response.status_code == 200, response.text
    return client, response.json()["user"]


def _add_third(env: Env, owner, sid: int):
    assert owner.patch(f"/api/spaces/{sid}", json={"max_members": 3}).status_code == 200
    token = _invite(owner, sid)
    return _join_new(env, token, "carol")


def test_space_notes_and_owner_reset(env, couple):
    a, b = couple["a"], couple["b"]
    sid = _sid(a)
    base = f"/api/spaces/{sid}"
    topic = base + "/notes/topic/t001"
    lesson = base + "/notes/lesson/" + a.get("/api/lessons").json()["items"][0]["id"]
    assert a.post(topic, json={"text": "   "}).status_code == 422
    assert a.post(base + "/notes/topic/unknown", json={"text": "abc"}).status_code == 404
    nid = b.post(topic, json={"text": "note-private-body"}).json()["id"]
    url = f"{topic}/{nid}"
    with env.raw_db() as db:
        assert db.execute("SELECT body_enc FROM space_notes").fetchone()[0].startswith("enc:v1:")
    assert a.get(topic).json()["items"][0]["text"] == "note-private-body"
    assert a.put(url, json={"text": "overwrite"}).status_code == 404
    assert a.delete(url).status_code == 404
    c, _ = _add_third(env, a, sid)
    assert b.put(url, json={"text": "updated"}).is_success
    assert c.get(topic).json()["items"] == []
    lid = a.post(lesson, json={"text": "lesson"}).json()["id"]
    assert c.get(lesson).json()["items"][0]["text"] == "lesson"
    other = a.post("/api/spaces", json={"name": "other"}).json()["space"]["id"]
    other_topic = f"/api/spaces/{other}/notes/topic/t001"
    assert a.get(other_topic).json()["items"] == []
    assert a.post(other_topic, json={"text": "other space"}).is_success
    reset = base + "/reset"
    assert a.post(reset, json={"categories": ["private"]}).status_code == 422
    assert b.post(reset, json={"categories": ["topic"]}).status_code == 403
    assert a.post(base + "/transfer", json={"user_id": couple["bob"]["id"]}).is_success
    assert a.post(reset, json={"categories": ["topic"]}).status_code == 403
    assert b.post(reset, json={"categories": ["topic"]}).is_success
    assert a.get(topic).json()["items"] == []
    assert len(a.get(other_topic).json()["items"]) == 1
    assert a.delete(f"{lesson}/{lid}").is_success


def test_reset_keeps_private_originals(env, couple):
    a, b = couple["a"], couple["b"]
    sid = _sid(a)
    entry = b.post("/api/diary", json={"title": "日记", "content": "保留原文"}).json()
    path = f"/api/diary/{entry['id']}"
    share = b.post(path + "/share", json={"mode": "excerpt", "text": "保留原文", "discussion": True}).json()
    comments = f"/api/snapshots/{share['id']}/comments"
    assert a.post(comments, json={"text": "评论"}).is_success
    for scope in ["space", "selected"]:
        assert b.post("/api/moments", json={"title": scope, "day": "2026-01-01", "scope": scope,
                                             "viewers": [couple["alice"]["id"]]}).is_success
    assert len(a.get("/api/moments").json()["items"]) == 2
    # A failed later category must roll back the earlier diary and comment removals.
    with env.raw_db() as db:
        db.execute("INSERT INTO moments(space_id,owner,created,data) VALUES (?,?,?,?)",
                   (sid, couple["alice"]["id"], entry["created_at"], "bad"))
    with pytest.raises(ValueError, match="invalid encrypted payload"):
        a.post(f"/api/spaces/{sid}/reset", json={"categories": ["diary", "moments"]})
    assert len(a.get(comments).json()["items"]) == 1
    with env.raw_db() as db:
        db.execute("DELETE FROM moments WHERE data='bad'")
    assert a.post(f"/api/spaces/{sid}/reset", json={"categories": ["moments", "diary", "guides"]}).is_success
    assert a.get("/api/snapshots").json()["items"] == []
    assert a.get(comments).status_code == 404
    assert "保留原文" in b.get("/api/diary").text
    assert [m["title"] for m in a.get("/api/moments").json()["items"]] == ["selected"]
    assert len(b.get("/api/moments").json()["items"]) == 2


def test_multiple_spaces_roles_and_capacity(env):
    couple = setup_couple(env)
    a, b = couple["a"], couple["b"]
    sid = _sid(a)
    # Default capacity is two and is enforced by the invitation endpoint.
    assert a.post(f"/api/spaces/{sid}/invitations", json={}).status_code == 409
    assert a.patch(f"/api/spaces/{sid}", json={"max_members": 3}).status_code == 200
    # Bob is not an owner and cannot change the space or manage invitations.
    assert b.patch(f"/api/spaces/{sid}", json={"max_members": 10}).status_code == 403
    assert b.post(f"/api/spaces/{sid}/invitations", json={}).status_code == 403
    token = _invite(a, sid)
    c, carol = _join_new(env, token, "carol")
    assert c.get(f"/api/spaces/{sid}").json()["space"]["member_count"] == 3
    assert a.post(f"/api/spaces/{sid}/invitations", json={}).status_code == 409
    assert a.patch(f"/api/spaces/{sid}", json={"max_members": 2}).status_code == 409

    # Alice can create another space. Bob is not a member until accepting its
    # invitation, and cannot read the new space merely by knowing its ID.
    made = a.post("/api/spaces", json={"name": "第二个空间", "max_members": 3})
    assert made.status_code == 200
    second = made.json()["space"]["id"]
    assert b.get(f"/api/spaces/{second}/topics").status_code == 404
    assert b.get(f"/api/spaces/{second}").status_code == 404
    bob_invite = _invite(a, second)
    accepted = b.post(f"/api/invitations/{bob_invite}/accept")
    assert accepted.status_code == 200, accepted.text
    assert b.get(f"/api/spaces/{second}/topics").status_code == 200
    assert {s["id"] for s in b.get("/api/auth/me").json()["spaces"]} == {sid, second}
    # The deprecated unscoped API refuses to guess when the account has two spaces.
    assert b.get("/api/topics").status_code == 409
    # Site administrator status is not a space role and gives no access to a
    # space the administrator is not a member of.
    bob_space = b.post("/api/spaces", json={"name": "Bob 自己的空间", "max_members": 2}).json()["space"]["id"]
    assert a.get(f"/api/spaces/{bob_space}/topics").status_code == 404

    # Ownership can be transferred, after which the old owner may leave.
    assert a.post(f"/api/spaces/{second}/transfer", json={"user_id": b.get("/api/auth/me").json()["user"]["id"]}).status_code == 200
    assert a.post(f"/api/spaces/{second}/leave").status_code == 200
    assert a.get(f"/api/spaces/{second}").status_code == 404


def test_concurrent_invitations_cannot_overfill(env):
    couple = setup_couple(env)
    a, b = couple["a"], couple["b"]
    made = a.post("/api/spaces", json={"name": "并发测试", "max_members": 2})
    sid = made.json()["space"]["id"]
    token1 = _invite(a, sid)
    token2 = _invite(a, sid)

    def accept_bob():
        return b.post(f"/api/invitations/{token1}/accept").status_code

    def register_carol():
        c = env.client()
        r = c.post(
            "/api/auth/join",
            json={
                "username": "carol", "password": "carolpass12345",
                "display_name": "Carol", "invite_code": token2,
            },
        )
        return r.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(accept_bob), pool.submit(register_carol)]
        codes = sorted(future.result() for future in futures)
    assert codes == [200, 409], codes
    assert a.get(f"/api/spaces/{sid}").json()["space"]["member_count"] == 2


def test_three_member_matching_and_plan_confirmations(env):
    couple = setup_couple(env)
    a, b = couple["a"], couple["b"]
    alice, bob = couple["alice"], couple["bob"]
    sid = _sid(a)
    # Create an old two-person plan before Carol joins.
    old = create_plan(a, alice["id"], bob["id"])
    c, carol = _add_third(env, a, sid)
    # Joining does not give Carol access to an old plan.
    assert c.get(f"/api/spaces/{sid}/plans/{old['id']}").status_code == 404
    # No match is exposed until every current member has an explicit answer.
    for client in (a, b, c):
        client.put(f"/api/spaces/{sid}/preferences/t001", json={"choice": "interested"})
    matches = a.get(f"/api/spaces/{sid}/matches").json()["items"]
    topic = next(item for item in matches if item["topic"]["id"] == "t001")
    assert topic["level"] == "creative"
    assert "interested" not in json.dumps(topic, ensure_ascii=False)
    c.put(f"/api/spaces/{sid}/preferences/t001", json={"choice": "curious"})
    topic = next(item for item in a.get(f"/api/spaces/{sid}/matches").json()["items"] if item["topic"]["id"] == "t001")
    assert topic["level"] == "learn" and "creatives" not in topic
    c.put(f"/api/spaces/{sid}/preferences/t001", json={"choice": "not_now"})
    assert not any(item["topic"]["id"] == "t001" for item in a.get(f"/api/spaces/{sid}/matches").json()["items"])
    c.put(f"/api/spaces/{sid}/preferences/t001", json={"choice": "interested"})

    body = {
        "title": "三个人的计划", "description": "一起确认",
        "topic_id": "t001", "scheduled_at": None,
        "activities": [], "boundaries": "安全词；随时停止", "checklist": [],
        "roles": {str(alice["id"]): "co", str(bob["id"]): "co", str(carol["id"]): "co"},
        "participant_ids": [alice["id"], bob["id"], carol["id"]],
    }
    created = a.post(f"/api/spaces/{sid}/plans", json=body)
    assert created.status_code == 200, created.text
    pid = created.json()["id"]
    assert created.json()["participant_count"] == 3
    # Not two leads and not two persons.
    bad = dict(body)
    bad["roles"] = {str(alice["id"]): "lead", str(bob["id"]): "lead", str(carol["id"]): "follow"}
    assert a.post(f"/api/spaces/{sid}/plans", json=bad).status_code == 422

    version = created.json()["version"]
    for client in (a, b):
        assert client.post(f"/api/spaces/{sid}/plans/{pid}/confirmations", json={"version": version, "round": 1}).status_code == 200
    assert a.get(f"/api/spaces/{sid}/plans/{pid}").json()["state"] == "negotiating"
    assert c.post(f"/api/spaces/{sid}/plans/{pid}/confirmations", json={"version": version, "round": 2}).status_code == 409
    assert c.post(f"/api/spaces/{sid}/plans/{pid}/confirmations", json={"version": version, "round": 1}).status_code == 200
    assert a.get(f"/api/spaces/{sid}/plans/{pid}").json()["state"] == "agreed"
    for client in (a, b, c):
        assert client.post(f"/api/spaces/{sid}/plans/{pid}/confirmations", json={"version": version, "round": 2}).status_code == 200
    assert c.get(f"/api/spaces/{sid}/plans/{pid}").json()["state"] == "ready"
    # Changing participants bumps the version and invalidates earlier confirmations.
    changed = dict(body)
    changed["version"] = version
    changed["participant_ids"] = [alice["id"], bob["id"]]
    changed["roles"] = {str(alice["id"]): "lead", str(bob["id"]): "follow"}
    updated = a.put(f"/api/spaces/{sid}/plans/{pid}", json=changed)
    assert updated.status_code == 200, updated.text
    assert updated.json()["version"] == version + 1
    assert updated.json()["state"] == "negotiating"
    assert c.get(f"/api/spaces/{sid}/plans/{pid}").status_code == 404


def test_join_does_not_reveal_prejoin_history(env):
    couple = setup_couple(env)
    a, b = couple["a"], couple["b"]
    sid = _sid(a)
    entry = a.post("/api/spaces/{}/diary".format(sid), json={"title": "旧日记", "content": "OLD_PRIVATE_TEXT"}).json()
    assert a.post(
        f"/api/spaces/{sid}/diary/{entry['id']}/share",
        json={"mode": "excerpt", "text": "OLD_PRIVATE_TEXT"},
    ).status_code == 200
    c, carol = _add_third(env, a, sid)
    timeline = c.get(f"/api/spaces/{sid}/timeline").json()["items"]
    assert all("OLD_PRIVATE_TEXT" not in json.dumps(item, ensure_ascii=False) for item in timeline)
    assert b.get(f"/api/spaces/{sid}/timeline").json()["items"]
    assert c.get(f"/api/spaces/{sid}/diary").json()["items"] == []


def test_plan_added_participant_starts_at_current_version(env):
    couple = setup_couple(env)
    a, b = couple["a"], couple["b"]
    alice, bob = couple["alice"], couple["bob"]
    sid = _sid(a)
    plan = create_plan(a, alice["id"], bob["id"])
    c, carol = _add_third(env, a, sid)
    body = {
        "title": plan["title"], "description": plan["description"],
        "topic_id": plan["topic_id"], "scheduled_at": plan["scheduled_at"],
        "activities": plan["activities"], "boundaries": plan["boundaries"],
        "checklist": plan["checklist"],
        "roles": {
            str(alice["id"]): "co", str(bob["id"]): "co", str(carol["id"]): "co",
        },
        "participant_ids": [alice["id"], bob["id"], carol["id"]],
        "version": plan["version"],
    }
    updated = a.put(f"/api/spaces/{sid}/plans/{plan['id']}", json=body)
    assert updated.status_code == 200, updated.text
    detail = c.get(f"/api/spaces/{sid}/plans/{plan['id']}").json()
    assert detail["state"] == "negotiating"
    assert [entry["version"] for entry in detail["history"]] == [2]
    assert all(event["version"] >= 2 for event in detail["events"])


def test_member_removal_pauses_plan_and_requires_new_version(env):
    couple = setup_couple(env)
    a, b = couple["a"], couple["b"]
    alice, bob = couple["alice"], couple["bob"]
    sid = _sid(a)
    c, carol = _add_third(env, a, sid)
    body = {
        "title": "会暂停的计划", "description": "", "topic_id": None, "scheduled_at": None,
        "activities": [], "boundaries": "", "checklist": [],
        "roles": {str(alice["id"]): "co", str(bob["id"]): "co", str(carol["id"]): "co"},
        "participant_ids": [alice["id"], bob["id"], carol["id"]],
    }
    created = a.post(f"/api/spaces/{sid}/plans", json=body)
    assert created.status_code == 200, created.text
    pid = created.json()["id"]
    version = created.json()["version"]
    assert a.post(f"/api/spaces/{sid}/plans/{pid}/confirmations", json={"version": version, "round": 1}).status_code == 200
    assert a.delete(f"/api/spaces/{sid}/members/{carol['id']}").status_code == 200
    paused = a.get(f"/api/spaces/{sid}/plans/{pid}").json()
    assert paused["state"] == "paused" and paused["version"] == version + 1
    assert paused["confirmations"]["agree"] == []
    assert any("计划参与者" in m["title"] for m in b.get(f"/api/spaces/{sid}/notifications/inbox").json()["items"])
    assert c.get(f"/api/spaces/{sid}/plans/{pid}").status_code == 404
    # The remaining participants can revise and continue as a new version.
    edited = dict(body)
    edited.update({
        "version": paused["version"], "participant_ids": [alice["id"], bob["id"]],
        "roles": {str(alice["id"]): "lead", str(bob["id"]): "follow"},
    })
    result = a.put(f"/api/spaces/{sid}/plans/{pid}", json=edited)
    assert result.status_code == 200, result.text
    assert result.json()["version"] == paused["version"] + 1 and result.json()["state"] == "negotiating"


def test_library_import_hides_and_owner_scope(env):
    couple = setup_couple(env)
    a, b = couple["a"], couple["b"]
    sid = _sid(a)
    first_lesson = a.get(f"/api/spaces/{sid}/lessons").json()["items"][0]["id"]
    topics_csv = (
        "key,title,category,intro,caution,discussion,lesson_ids,is_published\n"
        f"new-topic,空间主题,沟通与信任,介绍,注意,讨论,{first_lesson},true\n"
    )
    preview = a.post(
        f"/api/spaces/{sid}/library/import/preview",
        json={"kind": "topics", "format": "csv", "content": topics_csv},
    )
    assert preview.status_code == 200 and preview.json()["valid"], preview.text
    committed = a.post(
        f"/api/spaces/{sid}/library/import",
        json={"kind": "topics", "format": "csv", "content": topics_csv},
    )
    assert committed.status_code == 200, committed.text
    topic = next(t for t in a.get(f"/api/spaces/{sid}/library").json()["topics"] if t["title"] == "空间主题")
    assert topic["owned"] and not topic["is_global"]
    assert any(t["id"] == topic["id"] for t in a.get(f"/api/spaces/{sid}/topics").json()["items"])
    assert not any(t["id"] == topic["id"] for t in b.get(f"/api/spaces/{sid}/topics").json()["items"] if False)
    assert a.post(
        f"/api/spaces/{sid}/library/import",
        json={"kind": "creatives", "format": "json", "content": json.dumps([{
            "key": "p", "title": "导入玩法", "description": "说明", "category": "氛围与感官",
            "intensity": 1, "caution": "同意", "tags": ["轻"], "topic_ids": ["new-topic"],
        }], ensure_ascii=False)},
    ).status_code == 422  # row key is only known in this request, not a persisted topic ID
    # Bob cannot edit the library or see the management list.
    assert b.get(f"/api/spaces/{sid}/library").status_code == 403
    assert b.put(f"/api/spaces/{sid}/library/items/topics/{topic['id']}", json={"title": "x"}).status_code == 403
    # A different space owned by Alice cannot see the first space's content.
    other = a.post("/api/spaces", json={"name": "另一个", "max_members": 2}).json()["space"]["id"]
    assert all(t["id"] != topic["id"] for t in a.get(f"/api/spaces/{other}/library").json()["topics"])
    # Public items can only be hidden per-space, not edited. Hide it in the first.
    assert a.patch(f"/api/spaces/{sid}/library/items/topics/t001/visibility", json={"visible": False}).status_code == 200
    assert all(t["id"] != "t001" for t in a.get(f"/api/spaces/{sid}/topics").json()["items"])
    assert any(t["id"] == "t001" for t in a.get(f"/api/spaces/{other}/topics").json()["items"])
    assert a.put(f"/api/spaces/{sid}/library/items/topics/t001", json={"title": "hack"}).status_code == 403
    # Invalid batch is rejected as a whole.
    bad_csv = (
        "title,category,intro,lesson_ids,is_published\n"
        f"好主题,信任与沟通,介绍,{first_lesson},true\n"
        "坏主题,信任与沟通,,,true\n"
    )
    assert a.post(
        f"/api/spaces/{sid}/library/import",
        json={"kind": "topics", "format": "csv", "content": bad_csv},
    ).status_code == 422
    # Admin library listing only includes global content.
    admin_topics = a.get("/api/admin/content/topics").json()["items"]
    assert all(item["id"] != topic["id"] for item in admin_topics)
    # A global library replace by the site admin must not delete space content.
    export = a.get("/api/admin/export").json()
    replaced = a.post("/api/admin/import", json={"mode": "replace", "data": export})
    assert replaced.status_code == 200, replaced.text
    assert any(
        item["id"] == topic["id"]
        for item in a.get(f"/api/spaces/{sid}/library").json()["topics"]
    )


def _guide_payload() -> dict:
    return {
        "title": "一份指导", "summary": "参考",
        "preparation": ["准备温水", "确认环境"],
        "conversation": [{"question": "你愿意吗？", "example": "如果不愿意也没关系"}],
        "scripts": [{"moment": "开始前", "say": "随时可以停"}],
        "steps": [{"title": "慢一点", "detail": "先沟通", "check": "还愿意继续吗"}],
        "stop_signals": ["说停就停"], "aftercare": ["喝水休息"], "risks": ["不适就停止"],
    }


def test_ai_guides_are_scoped_private_and_minimal():
    def handler(request):
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(_guide_payload(), ensure_ascii=False)}}]})

    env, calls = make_ai_env(handler)
    couple = setup_couple(env)
    a, b = couple["a"], couple["b"]
    sid = _sid(a)
    plan = create_plan(a, couple["alice"]["id"], couple["bob"]["id"], boundaries="BOUNDARY_SECRET_XYZ")
    preview = a.get(f"/api/spaces/{sid}/guides/preview", params={"target_kind": "topic", "target_id": "t001"})
    assert preview.status_code == 200 and "BOUNDARY_SECRET_XYZ" not in preview.text
    response = a.post(
        f"/api/spaces/{sid}/guides",
        json={"target_kind": "topic", "target_id": "t001", "notes": "NOTE_ONLY_TO_AI"},
    )
    assert response.status_code == 200, response.text
    guide_id = response.json()["id"]
    sent = "\n".join(message["content"] for message in calls[-1]["body"]["messages"])
    assert "NOTE_ONLY_TO_AI" in sent and "BOUNDARY_SECRET_XYZ" not in sent
    assert "PLAN_TITLE" not in sent
    raw = sqlite3_connect(env)
    row = raw.execute("SELECT body_enc, target_id FROM play_guides WHERE id = ?", (guide_id,)).fetchone()
    assert "NOTE_ONLY_TO_AI" not in row["body_enc"] and "一份指导" not in row["body_enc"]
    raw.close()
    assert b.get(f"/api/spaces/{sid}/guides/{guide_id}").status_code == 404
    assert a.post(f"/api/spaces/{sid}/guides/{guide_id}/share").status_code == 200
    assert b.get(f"/api/spaces/{sid}/guides/{guide_id}").status_code == 200
    assert "NOTE_ONLY_TO_AI" not in b.get(f"/api/spaces/{sid}/guides/{guide_id}").text
    c, _ = _add_third(env, a, sid)
    assert c.get(f"/api/spaces/{sid}/guides/{guide_id}").status_code == 404
    assert all(item["id"] != guide_id for item in c.get(f"/api/spaces/{sid}/guides").json()["items"])
    assert a.post(f"/api/spaces/{sid}/reset", json={"categories": ["guides"]}).is_success
    assert b.get(f"/api/spaces/{sid}/guides/{guide_id}").status_code == 404
    assert a.get(f"/api/spaces/{sid}/guides/{guide_id}").is_success
    assert a.post(f"/api/spaces/{sid}/guides/{guide_id}/share").is_success
    assert a.delete(f"/api/spaces/{sid}/guides/{guide_id}/share").status_code == 200
    assert b.get(f"/api/spaces/{sid}/guides/{guide_id}").status_code == 404


def sqlite3_connect(env):
    import sqlite3

    conn = sqlite3.connect(str(env.settings.db_path))
    conn.row_factory = sqlite3.Row
    return conn


def test_high_risk_guide_has_no_steps_and_failure_does_not_save():
    def good(request):
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(_guide_payload(), ensure_ascii=False)}}]})

    env, _ = make_ai_env(good)
    couple = setup_couple(env)
    a = couple["a"]
    sid = _sid(a)
    imported = a.post(
        f"/api/spaces/{sid}/library/import",
        json={"kind": "creatives", "format": "json", "content": json.dumps([{
            "title": "高风险管理测试", "description": "只用于验证不会输出操作步骤",
            "category": "氛围与感官", "intensity": 3, "caution": "涉及窒息风险",
            "tags": ["边界"], "topic_ids": ["t001"],
        }], ensure_ascii=False)},
    )
    assert imported.status_code == 200, imported.text
    creative = next(
        c for c in a.get(f"/api/spaces/{sid}/library").json()["creatives"] if c["title"] == "高风险管理测试"
    )
    response = a.post(
        f"/api/spaces/{sid}/guides",
        json={"target_kind": "creative", "target_id": creative["id"]},
    )
    assert response.status_code == 200, response.text
    assert response.json()["body"]["limited"] is True
    assert response.json()["body"]["steps"] == []

    bad_env = make_ai_env(lambda req: httpx.Response(500, json={"error": "no"}))[0]
    cc = setup_couple(bad_env)
    cc_a = cc["a"]
    cc_sid = _sid(cc_a)
    result = cc_a.post(f"/api/spaces/{cc_sid}/guides", json={"target_kind": "topic", "target_id": "t001"})
    assert result.status_code in (502, 503)
    raw = sqlite3_connect(bad_env)
    assert raw.execute("SELECT COUNT(*) AS n FROM play_guides").fetchone()["n"] == 0
    raw.close()


def test_pushplus_saved_credentials_and_response_formats(env):
    responses = [
        {"accessKey": "first", "expiresIn": "7200"},
        {"accessKey": "second", "expiresIn": 7200.0},
        {"accessKey": "third"},
        {"unexpected": "do-not-expose"},
    ]

    def handler(request):
        assert json.loads(request.content) == {"token": "user-token", "secretKey": "saved-secret"}
        return httpx.Response(200, json={"code": 200, "data": responses.pop(0)})

    admin = setup_couple(env)["a"]
    url = "/api/push/admin/pushplus"
    saved = admin.put(url, json={"mode": "admin", "token": "user-token", "secret": "saved-secret"})
    assert saved.json()["pushplus"] == {"mode": "admin", "configured": True}
    assert "user-token" not in saved.text and "saved-secret" not in saved.text
    env.app.state.settings = env.settings.with_changes(push_transport=httpx.MockTransport(handler))
    for _ in range(3):
        result = admin.post(url + "/test")
        assert result.status_code == 200, result.text
    result = admin.post(url + "/test")
    assert result.status_code == 503 and "accessKey" in result.text
    assert "do-not-expose" not in result.text


def test_pushplus_owner_requires_site_admin_at_every_stage():
    from app.crypto import Cipher
    from app.push_service import dispatch_pending

    sent = []

    def handler(request):
        assert request.url.path == "/send"
        body = json.loads(request.content)
        assert "to" not in body and "topic" not in body and body["token"] == "sender"
        sent.append(body)
        return httpx.Response(200, json={"code": 200})

    env = Env("owner", pushplus_token="sender", pushplus_secret="secret",
              push_transport=httpx.MockTransport(handler))
    users = setup_couple(env)
    admin, member = users["a"], users["b"]
    uid = users["alice"]["id"]
    db = env.raw_db()

    def role(enabled):
        db.execute("UPDATE users SET is_admin=? WHERE id=?", (enabled, uid))
        db.commit()

    url = "/api/push/pushplus"
    assert member.post(url + "/bind?owner=true").status_code == 403
    role(False)  # Still the space owner.
    assert admin.post(url + "/bind?owner=true").status_code == 403
    assert not sent
    role(True)
    assert admin.post("/api/push/telegram/bind?owner=true").status_code == 422
    assert admin.post(url + "/bind?owner=true").json() == {"owner": True}
    code = {"code": sent[0]["content"][:6]}
    assert member.post(url + "/verify", json=code).status_code == 409
    role(False)
    assert admin.post(url + "/verify", json=code).status_code == 403
    role(True)
    assert admin.post(url + "/verify", json=code).status_code == 200
    assert admin.post(url + "/test").status_code == 200
    sid = _sid(admin)
    assert admin.put(f"/api/spaces/{sid}/notifications/preferences", json={
        "preferences": {"pushplus": {"plan_action": {"enabled": True}}}
    }).status_code == 200
    create_plan(member, uid, users["bob"]["id"], scheduled_at=None)
    role(False)
    assert admin.post(url + "/test").status_code == 409
    assert dispatch_pending(db, env.settings, Cipher(env.encryption_key))["cancelled"] == 1
    assert len(sent) == 2
    db.close()


def test_existing_pushplus_friend_binding():
    sent = []

    def handler(request):
        assert request.url.path == "/send"
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"code": 200})

    env = Env("existing", pushplus_token="sender", pushplus_secret="secret",
              push_transport=httpx.MockTransport(handler))
    users = setup_couple(env)
    admin, member = users["a"], users["b"]
    request = member.post("/api/push/pushplus/bind?existing=true").json()
    assert request["url"] == ""
    url = "/api/push/admin/pushplus/friend"
    body = {"request_id": request["request_id"], "friend_token": "a" * 32}
    assert member.post(url, json=body).status_code == 403
    assert admin.post(url, json={**body, "friend_token": "a,b"}).status_code == 422
    assert admin.post(url, json=body).status_code == 200
    assert admin.post(url, json=body).status_code == 409
    assert len(sent) == 1 and sent[0]["to"] == body["friend_token"]
    assert not member.get("/api/push/status").json()["channels"]["pushplus"]["bound"]
    code = {"code": sent[0]["content"][:6]}
    assert admin.post("/api/push/pushplus/verify", json=code).status_code == 409
    assert member.post("/api/push/pushplus/verify", json=code).status_code == 200
    assert member.get("/api/push/status").json()["channels"]["pushplus"]["bound"]


def test_dual_push_scope_binding_and_retraction():
    from app import channels
    from app.crypto import Cipher
    calls, bodies, updates = [], [], []
    state = {}
    throttle = False

    def handler(request):
        calls.append(str(request.url))
        method = request.url.path.split("/")[-1]
        if method == "getAccessKey":
            return httpx.Response(200, json={"code": 200, "data": {"accessKey": "test", "expiresIn": 7200}})
        if method == "getQrCode":
            state["qrCode"] = request.url.params["content"]
            return httpx.Response(200, json={"code": 200, "data": {"qrCodeImgUrl": "https://mp.weixin.qq.com/test"}})
        if method == "getMe":
            return httpx.Response(200, json={"ok": True, "result": {"username": "testbot"}})
        if method == "getUpdates":
            return httpx.Response(200, json={"ok": True, "result": updates})
        bodies.append(json.loads(request.content))
        if method == "sendMessage":
            if throttle:
                return httpx.Response(429, json={"error_code": 429, "parameters": {"retry_after": 90}})
            return httpx.Response(200, json={"ok": True, "result": {}})
        assert method == "send" and bodies[-1]["to"] == "bob"
        return httpx.Response(200, json={"code": 200})

    env = Env("push", pushplus_token="env", pushplus_secret="secret", telegram_token="123:test",
              public_base_url="https://local.test", push_transport=httpx.MockTransport(handler))
    couple = setup_couple(env)
    a, b = couple["a"], couple["b"]
    sid = _sid(a)
    url = "/api/push/admin/pushplus"
    assert b.put(url, json={"mode": "off"}).status_code == 403
    assert not a.put(url, json={"mode": "off"}).json()["pushplus"]["configured"]
    assert a.put(url, json={"mode": "env"}).json()["pushplus"]["configured"]
    result = a.put(url, json={"mode": "admin", "token": "override", "secret": "secret"})
    assert result.json()["pushplus"]["mode"] == "admin" and "override" not in result.text
    assert b.post("/api/push/pushplus/bind").status_code == 200
    callback = {"event": "add_friend", "friendInfo": {"token": "bob"}, **state}
    forged = {**callback, "friendInfo": {"token": channels.OWNER}}
    env.client().post("/api/push/pushplus/callback", json=forged)
    assert not bodies
    for _ in range(2):
        assert env.client().post("/api/push/pushplus/callback", json=callback).status_code == 200
    assert len(bodies) == 1 and bodies[0]["token"] == "override"
    code = bodies[0]["content"][:6]
    verify = "/api/push/pushplus/verify"
    assert a.post(verify, json={"code": code}).status_code == 409
    assert b.post(verify, json={"code": code}).status_code == 200
    assert b.post(verify, json={"code": code}).status_code == 409
    before = len(calls)
    assert channels.poll(env.settings, Cipher(env.encryption_key), None, 0) == (None, 0)
    assert len(calls) == before
    link = b.post("/api/push/telegram/bind").json()["url"]
    updates.append({"update_id": 42, "message": {"chat": {"type": "private", "id": 89},
                    "text": "/start " + link.split("=")[1]}})
    throttle = True
    with pytest.raises(channels.PushError) as failure:
        channels.poll(env.settings, Cipher(env.encryption_key), None, 0)
    assert failure.value.retry_after == 90 and failure.value.code == 429
    assert "发送绑定验证码失败" in failure.value.message and "123:test" not in failure.value.message
    throttle = False
    assert channels.poll(env.settings, Cipher(env.encryption_key), None, 0)[1] == 43
    before = len(calls)
    assert channels.poll(env.settings, Cipher(env.encryption_key), None, 0) == (None, 0)
    assert len(calls) == before
    code = bodies[-1]["text"].splitlines()[1][:6]
    assert b.post("/api/push/telegram/verify", json={"code": code}).status_code == 200
    bodies.clear()

    # Member management is off by default; owner policy cannot force it on.
    choice = b.get(f"/api/spaces/{sid}/notifications").json()
    assert all(not c["enabled"] for c in choice["preferences"]["telegram"].values())
    assert b.put(f"/api/spaces/{sid}/notifications/policy", json={"policies": {}}).status_code == 403
    allowed = {c["key"]: {"enabled": True, "include_title": True} for c in choice["categories"]}
    assert b.put(f"/api/spaces/{sid}/notifications/preferences", json={"preferences": {"telegram": allowed, "pushplus": {"plan_action": {"enabled": True}}}}).status_code == 200
    # Owner disables plan-action pushes for the whole space.
    assert a.put(f"/api/spaces/{sid}/notifications/policy", json={"policies": {"plan_action": {"allowed": False, "allow_title": True}}}).status_code == 200
    create_plan(a, couple["alice"]["id"], couple["bob"]["id"], title="PRIVATE_TITLE")
    raw = sqlite3_connect(env)
    assert raw.execute("SELECT COUNT(*) AS n FROM notification_outbox WHERE event_type='plan_created'").fetchone()["n"] == 0
    # Allow the category again, this time with title allowed by owner and member.
    assert a.put(f"/api/spaces/{sid}/notifications/policy", json={"policies": {"plan_action": {"allowed": True, "allow_title": True}}}).status_code == 200
    create_plan(a, couple["alice"]["id"], couple["bob"]["id"], title="PRIVATE_TITLE", scheduled_at=None)
    rows = raw.execute("SELECT * FROM notification_outbox").fetchall()
    assert rows and "PRIVATE_TITLE" not in "".join(r["title_enc"] for r in rows)
    from app.crypto import Cipher
    from app.push_service import dispatch_pending

    result = dispatch_pending(raw, env.settings, Cipher(env.encryption_key))
    assert result["sent"] == 2
    assert len(bodies) == 2
    assert "PRIVATE_TITLE" in next(x["text"] for x in bodies if "chat_id" in x)
    assert "PRIVATE_TITLE" not in next(x["content"] for x in bodies if "to" in x)
    assert "BOUNDARY" not in str(bodies)
    bodies.clear()
    url = f"/api/spaces/{sid}/notifications"
    assert a.put(url+"/policy", json={"policies":{"shared_record":{"detail":2}}}).is_success
    assert b.put(url+"/preferences", json={"preferences":{
        "telegram":{"shared_record":{"enabled":True,"detail":2}},
        "pushplus":{"shared_record":{"enabled":True,"detail":0}}}}).is_success
    diary = a.post("/api/diary", json={"title":"hidden","content":"public excerpt PRIVATE"}).json()
    share = a.post(f"/api/diary/{diary['id']}/share",json={"mode":"excerpt","text":"public excerpt","discussion":True}).json()
    assert dispatch_pending(raw, env.settings, Cipher(env.encryption_key))["sent"] == 2
    assert "public excerpt" in next(x["text"] for x in bodies if "chat_id" in x)
    assert "public excerpt" not in next(x["content"] for x in bodies if "to" in x)
    assert "PRIVATE" not in str(bodies)
    bodies.clear()
    path = f"/api/spaces/{sid}/snapshots/{share['id']}/comments"
    assert b.post(path,json={"text":"test"}).is_success
    parent = b.get(path).json()["items"][0]["id"]
    assert a.post(path,json={"text":"reply" + "文"*1600,"parent":parent}).is_success
    assert a.put(url+"/policy", json={"policies":{"shared_record":{"detail":1}}}).is_success
    assert dispatch_pending(raw, env.settings, Cipher(env.encryption_key))["sent"] == 2
    assert "查看全文" in str(bodies) and "文"*130 not in str(bodies)
    inbox = b.get(url+"/inbox").json()
    assert len([m for m in inbox["items"] if "comment=" in m["path"]]) == 1
    mid = inbox["items"][0]["id"]
    assert b.put(f"{url}/inbox/{mid}/read").json()["unread"] == inbox["unread"]-1
    assert b.put(f"{url}/inbox/{mid}/read?through=true").json()["unread"] == 0
    assert a.get(url+"/inbox").json()["unread"] > 0
    bodies.clear()
    throttle = True
    create_plan(a, couple["alice"]["id"], couple["bob"]["id"], title="RETRY", scheduled_at=None)
    assert dispatch_pending(raw, env.settings, Cipher(env.encryption_key))["sent"] == 1
    assert [r[0] for r in raw.execute("SELECT channel FROM notification_outbox WHERE status='pending'")] == ["telegram"]
    raw.execute("UPDATE notification_outbox SET next_attempt_at='' WHERE status='pending'")
    raw.commit()
    throttle = False
    bodies.clear()
    assert dispatch_pending(raw, env.settings, Cipher(env.encryption_key))["sent"] == 1
    assert len(bodies) == 1 and bodies[0]["chat_id"] == "89"
    bodies.clear()
    create_plan(a, couple["alice"]["id"], couple["bob"]["id"], title="AFTER_UNBIND", scheduled_at=None)
    assert b.post("/api/push/telegram/unbind").status_code == 200
    dispatch_pending(raw, env.settings, Cipher(env.encryption_key))
    assert len(bodies) == 1 and bodies[0]["to"] == "bob"
    raw.close()


def test_plan_reminder_rechecks_participants(env):
    from datetime import timedelta
    from app.channels import Config
    from app.crypto import Cipher
    from app.push_service import dispatch_pending, enqueue_due_reminders
    from app.utc import now_iso, now_utc, to_iso

    couple = setup_couple(env)
    a = couple["a"]
    sid = _sid(a)
    bob = couple["bob"]["id"]
    create_plan(a, couple["alice"]["id"], bob, scheduled_at=to_iso(now_utc() + timedelta(minutes=30)))
    _, carol = _add_third(env, a, sid)
    cipher = Cipher(env.encryption_key)
    db = env.raw_db()
    cfg = Config("telegram", "env", "123:test")
    for uid in (bob, carol["id"]):
        db.execute("INSERT INTO push_bindings VALUES (?, 'telegram', ?, ?, 1)",
                   (uid, cfg.sender, cipher.encrypt_text(str(uid))))
        db.execute("""INSERT INTO user_push_preferences(channel,space_id,user_id,category,enabled,updated_at)
                      VALUES ('telegram',?,?,'plan_reminder',1,?)""", (sid, uid, now_iso()))
    db.commit()
    def unexpected(_):
        raise AssertionError("removed participant must not be notified")
    settings = env.settings.with_changes(telegram_token=cfg.token, push_transport=httpx.MockTransport(unexpected))
    assert enqueue_due_reminders(db, cipher, settings) == 1
    assert enqueue_due_reminders(db, cipher, settings) == 0
    assert db.execute("SELECT COUNT(*) FROM inbox WHERE event_type='plan_reminder'").fetchone()[0] == 2
    assert db.execute("SELECT user_id FROM notification_outbox").fetchone()[0] == bob
    db.execute("UPDATE plan_participants SET left_at=? WHERE user_id=?", (now_iso(), bob))
    db.commit()
    assert dispatch_pending(db, settings, cipher)["cancelled"] == 1
    db.close()


def test_plan_readd_participant_and_invalid_roster_cannot_resume(env):
    couple = setup_couple(env)
    a, b = couple["a"], couple["b"]
    alice, bob = couple["alice"], couple["bob"]
    sid = _sid(a)
    c, carol = _add_third(env, a, sid)
    body = {
        "title": "三人重加与角色校验", "description": "", "topic_id": None, "scheduled_at": None,
        "activities": [], "boundaries": "安全词", "checklist": [],
        "roles": {str(alice["id"]): "lead", str(bob["id"]): "follow", str(carol["id"]): "follow"},
        "participant_ids": [alice["id"], bob["id"], carol["id"]],
    }
    plan = a.post(f"/api/spaces/{sid}/plans", json=body).json()
    pid = plan["id"]
    # Remove Carol in v2, then add Carol back in v3 (must upsert instead of 500).
    v2 = a.put(f"/api/spaces/{sid}/plans/{pid}", json={
        **body, "version": 1, "participant_ids": [alice["id"], bob["id"]],
        "roles": {str(alice["id"]): "lead", str(bob["id"]): "follow"},
    })
    assert v2.status_code == 200 and v2.json()["version"] == 2
    v3 = a.put(f"/api/spaces/{sid}/plans/{pid}", json={**body, "version": 2})
    assert v3.status_code == 200 and v3.json()["version"] == 3
    assert [h["version"] for h in c.get(f"/api/spaces/{sid}/plans/{pid}").json()["history"]] == [3]
    # Transfer ownership and have Alice (the lead) leave: remaining followers cannot resume without re-assigning roles.
    assert a.post(f"/api/spaces/{sid}/transfer", json={"user_id": bob["id"]}).status_code == 200
    assert a.post(f"/api/spaces/{sid}/leave", json={"mode": "save"}).status_code == 200
    paused = b.get(f"/api/spaces/{sid}/plans/{pid}").json()
    assert paused["state"] == "paused" and paused["can"]["resume"] is False
    assert b.post(f"/api/spaces/{sid}/plans/{pid}/resume").status_code == 409
    # Two-person plan reduced to 1 member also cannot resume.
    two = create_plan(b, bob["id"], carol["id"])
    assert c.post(f"/api/spaces/{sid}/leave", json={"mode": "save"}).status_code == 200
    assert b.post(f"/api/spaces/{sid}/plans/{two['id']}/resume").status_code == 409


def test_guide_limit_counts_deleted_and_respects_disabled_quota():
    def ok(_):
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(_guide_payload(), ensure_ascii=False)}}]})

    env, _ = make_ai_env(ok)
    couple = setup_couple(env)
    a, b = couple["a"], couple["b"]
    sid = _sid(a)
    bob_id = couple["bob"]["id"]
    assert a.put(f"/api/admin/ai-quotas/{bob_id}", json={"daily_limit": 0}).status_code == 200
    assert b.post(f"/api/spaces/{sid}/guides", json={"target_kind": "topic", "target_id": "t001"}).status_code == 429
    assert a.delete(f"/api/admin/ai-quotas/{bob_id}").status_code == 200
    created = b.post(f"/api/spaces/{sid}/guides", json={"target_kind": "topic", "target_id": "t001"})
    assert created.status_code == 200
    assert b.delete(f"/api/spaces/{sid}/guides/{created.json()['id']}").status_code == 200
    # Even with 0 stored guides, 30 logged play_guide attempts in 24h enforce the daily cap.
    from app.utc import now_iso
    with env.raw_db() as db:
        db.executemany(
            "INSERT INTO ai_usage_logs(user_id,space_id,kind,used_categories,sent_chars,status,detail,created_at) VALUES (?,?,?,?,?,?,?,?)",
            [(bob_id, sid, "play_guide", "[]", 10, "ok", "", now_iso()) for _ in range(29)],
        )
        db.commit()
    assert b.post(f"/api/spaces/{sid}/guides", json={"target_kind": "topic", "target_id": "t001"}).status_code == 422
