from __future__ import annotations

from support import create_plan, ended_plan, ready_plan, start_plan, confirm, submit_review


def _matches(client):
    r = client.get("/api/matches")
    assert r.status_code == 200, r.text
    return r.json()


def _find(client, topic_id="t001"):
    return next((item for item in _matches(client)["items"] if item["topic"]["id"] == topic_id), None)


def test_graded_matching_rules(env, couple):
    a, b = couple["a"], couple["b"]
    assert _matches(a)["partner_present"] is True
    assert _matches(a)["items"] == []

    # One-sided answer: not a match and never revealed to the partner.
    assert a.put("/api/preferences/t001", json={"choice": "interested"}).status_code == 200
    assert _find(a) is None
    assert _find(b) is None
    assert "t001" not in b.get("/api/matches").text
    assert b.get("/api/preferences/me").json()["items"] == []

    # One interested + other curious -> learn-only recommendations.
    assert a.put("/api/preferences/t001", json={"choice": "curious"}).status_code == 200
    assert b.put("/api/preferences/t001", json={"choice": "curious"}).status_code == 200
    item = _find(b)
    assert item is not None
    assert item["level"] == "learn"
    assert item["lessons"] and len(item["lessons"]) >= 1
    assert item["discussion"].strip()
    assert "creatives" not in item
    assert "creatives" not in _find(a)
    # Both curious stays learn-only (still no creative cards).
    assert _find(a)["level"] == "learn"

    # Curious + interested stays learn-only: creative cards require BOTH interested.
    assert a.put("/api/preferences/t001", json={"choice": "interested"}).status_code == 200
    item = _find(a)
    assert item["level"] == "learn"
    assert "creatives" not in item
    assert "creatives" not in _find(b)

    # Both interested -> creative recommendations appear.
    assert b.put("/api/preferences/t001", json={"choice": "interested"}).status_code == 200
    item = _find(a)
    assert item["level"] == "creative"
    assert item["creatives"] and all(c["title"] and c["description"] for c in item["creatives"])
    assert item["level_label"] == "可以一起探索创意"
    assert _find(b)["level"] == "creative"

    # Explicit refusal by either side removes the topic from recommendations completely.
    assert b.put("/api/preferences/t001", json={"choice": "refuse"}).status_code == 200
    assert _find(a) is None and _find(b) is None
    assert b.put("/api/preferences/t001", json={"choice": "interested"}).status_code == 200
    assert a.put("/api/preferences/t001", json={"choice": "refuse"}).status_code == 200
    assert _find(a) is None and _find(b) is None

    # "Not now" and unanswered are excluded as well.
    assert a.put("/api/preferences/t001", json={"choice": "interested"}).status_code == 200
    assert b.put("/api/preferences/t001", json={"choice": "not_now"}).status_code == 200
    assert _find(a) is None and _find(b) is None
    assert b.put("/api/preferences/t001", json={"choice": "curious"}).status_code == 200
    assert _find(a)["level"] == "learn"
    # One-sided answer on another topic never appears for the other person.
    assert a.put("/api/preferences/t002", json={"choice": "interested"}).status_code == 200
    assert "t002" not in b.get("/api/matches").text
    assert _find(b, "t002") is None


def test_matches_never_contain_raw_choices(env, couple):
    a, b = couple["a"], couple["b"]
    a.put("/api/preferences/t001", json={"choice": "interested"})
    b.put("/api/preferences/t001", json={"choice": "interested"})
    payload = b.get("/api/matches").json()
    serialized = __import__("json").dumps(payload, ensure_ascii=False)
    for code in ('"interested"', '"curious"', '"refuse"', '"not_now"', "choice_enc", "user_id"):
        assert code not in serialized
    assert "choice" not in payload["items"][0]
    # The partner's raw answers endpoint is not shared.
    own = b.get("/api/preferences/me").json()["items"]
    assert len(own) == 1 and own[0]["topic_id"] == "t001" and own[0]["choice"] == "interested"
    # The note reminds that seeing a creative is not consent.
    assert "不代表同意实践" in payload["items"][0]["note"]


def test_preference_history_is_personal_and_encrypted(env, couple):
    a, b = couple["a"], couple["b"]
    a.put("/api/preferences/t003", json={"choice": "curious"})
    a.put("/api/preferences/t003", json={"choice": "interested"})
    a.put("/api/preferences/t003", json={"choice": "interested"})  # idempotent: no new history entry
    a.put("/api/preferences/t003", json={"choice": "refuse"})
    hist_a = a.get("/api/preferences/history").json()["items"]
    assert len(hist_a) == 1
    assert [change["choice"] for change in hist_a[0]["changes"]] == ["refuse", "interested", "curious"]
    hist_b = b.get("/api/preferences/history").json()["items"]
    assert hist_b == []
    # Direct SQL: choice values are encrypted at rest in both current values and history.
    db = env.raw_db()
    for table in ("preferences", "preference_history"):
        rows = db.execute(f"SELECT * FROM {table}").fetchall()
        assert rows
        for row in rows:
            enc = row["choice_enc"]
            assert enc.startswith("enc:v1:")
            for plain in ("refuse", "interested", "curious", "not_now"):
                assert plain not in enc
    raw = db.execute("SELECT choice_enc FROM preferences WHERE user_id = ? AND topic_id = 't003'", (couple["alice"]["id"],)).fetchone()["choice_enc"]
    assert "refuse" not in raw
    db.close()


def test_learning_does_not_change_preferences_and_map_is_personal(env, couple):
    a, b = couple["a"], couple["b"]
    alice, bob = couple["alice"], couple["bob"]
    a.put("/api/preferences/t001", json={"choice": "interested"})
    b.put("/api/preferences/t001", json={"choice": "curious"})
    before = a.get("/api/preferences/me").json()["items"]
    # Completing the linked lesson does not auto-change any preference.
    lesson_ids = a.get("/api/topics").json()["items"][0]["lesson_ids"]
    r = a.put(f"/api/lessons/{lesson_ids[0]}/progress", json={"status": "completed"})
    assert r.status_code == 200 and r.json()["status"] == "completed"
    assert a.get("/api/preferences/me").json()["items"] == before
    # Progress is personal: Alice's map shows learned, Bob's does not.
    map_a = a.get("/api/exploration-map").json()
    map_b = b.get("/api/exploration-map").json()
    item_a = next(item for item in map_a["items"] if item["topic_id"] == "t001")
    assert "learned" in item_a["statuses"] and "interested" in item_a["statuses"]
    assert item_a["learned_lessons"]
    # Bob's map has no t001 entry at all: neither Alice's learning nor her choice leaks.
    assert all(item["topic_id"] != "t001" for item in map_b["items"])

    # After an ended plan the topic is "experienced" on both personal maps.
    ended_plan(a, b, alice["id"], bob["id"], topic_id="t001")
    for client in (a, b):
        map_data = client.get("/api/exploration-map").json()
        item = next(i for i in map_data["items"] if i["topic_id"] == "t001")
        assert "experienced" in item["statuses"]
    # Manual "希望重温" is private to the person who toggled it.
    r = a.put("/api/map/revisit/t001", json={"marked": True})
    assert r.status_code == 200 and r.json()["marked"] is True
    map_a = a.get("/api/exploration-map").json()
    map_b = b.get("/api/exploration-map").json()
    item_a = next(i for i in map_a["items"] if i["topic_id"] == "t001")
    item_b = next(i for i in map_b["items"] if i["topic_id"] == "t001")
    assert "revisit" in item_a["statuses"] and item_a["revisit_marked"] is True
    assert "revisit" not in item_b["statuses"] and item_b["revisit_marked"] is False
    # Unmarking works.
    a.put("/api/map/revisit/t001", json={"marked": False})
    item_a = next(i for i in a.get("/api/exploration-map").json()["items"] if i["topic_id"] == "t001")
    assert "revisit" not in item_a["statuses"]


def test_closing_member_does_not_blank_remaining_matches(env, couple):
    a, b = couple["a"], couple["b"]
    sid = a.get("/api/auth/me").json()["spaces"][0]["id"]
    assert a.patch(f"/api/spaces/{sid}", json={"max_members": 3}).status_code == 200
    token = a.post(f"/api/spaces/{sid}/invitations", json={"max_uses": 1, "expires_hours": 24}).json()["token"]
    c = env.client()
    assert c.post("/api/auth/join", json={
        "username": "carol", "password": "carolpass12345", "display_name": "Carol", "invite_code": token,
    }).status_code == 200
    for client in (a, b, c):
        assert client.put(f"/api/spaces/{sid}/preferences/t001", json={"choice": "interested"}).status_code == 200
    assert any(i["topic"]["id"] == "t001" for i in a.get(f"/api/spaces/{sid}/matches").json()["items"])
    # Carol enters the 15-day account closure cooling period (her preferences are cleared).
    assert c.post("/api/privacy/close", json={"password": "carolpass12345", "confirm_username": "carol"}).status_code == 200
    remaining = a.get(f"/api/spaces/{sid}/matches").json()
    assert remaining["partner_present"] is True
    assert any(i["topic"]["id"] == "t001" and i["level"] == "creative" for i in remaining["items"])


def test_exploration_map_revisit_is_scoped_to_space(env, couple):
    a, b = couple["a"], couple["b"]
    alice, bob = couple["alice"], couple["bob"]
    sid1 = a.get("/api/auth/me").json()["spaces"][0]["id"]
    plan = ended_plan(a, b, alice["id"], bob["id"], topic_id="t001")
    submit_review(a, plan["id"], {"will_again": 5}, [])
    sid2 = a.post("/api/spaces", json={"name": "第二空间", "max_members": 2}).json()["space"]["id"]
    assert a.put(f"/api/spaces/{sid2}/preferences/t001", json={"choice": "interested"}).status_code == 200
    item1 = next(i for i in a.get(f"/api/spaces/{sid1}/exploration-map").json()["items"] if i["topic_id"] == "t001")
    item2 = next(i for i in a.get(f"/api/spaces/{sid2}/exploration-map").json()["items"] if i["topic_id"] == "t001")
    assert "revisit" in item1["statuses"]
    assert "revisit" not in item2["statuses"]
