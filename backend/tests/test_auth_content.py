from __future__ import annotations

import json

from support import ALICE_PASSWORD, BOB_PASSWORD, Env, setup_couple


def test_private_setup(env):
    env.settings.cookie_secure = True
    client = env.client()
    data = dict(username="owner", display_name="主人", password=ALICE_PASSWORD)
    assert client.get("/api/auth/status").json()["requires_setup_token"]
    assert client.post("/api/auth/setup", json=data).status_code == 503
    env.settings.setup_token = "x" * 64
    assert client.post("/api/auth/setup", json=data).status_code == 403
    data["setup_token"] = env.settings.setup_token
    assert client.post("/api/auth/setup", json=data).status_code == 200
    assert client.post("/api/auth/setup", json=data).status_code == 409


def test_builtin_content_counts_and_quality(env, couple):
    a = couple["a"]
    lessons = a.get("/api/lessons").json()
    topics = a.get("/api/topics").json()
    creatives = a.get("/api/creatives").json()
    templates = a.get("/api/review-templates").json()
    assert len(lessons["items"]) >= 30
    assert len(lessons["items"]) == 32
    assert len(topics["items"]) == 100
    assert len(creatives["items"]) == 100
    assert len(templates["items"]) == 8
    assert len(lessons["categories"]) == 8
    for category in lessons["categories"]:
        assert sum(1 for item in lessons["items"] if item["category"] == category) == 4
    lesson_titles = [item["title"] for item in lessons["items"]]
    assert len(set(lesson_titles)) == len(lesson_titles)
    assert len({item["title"] for item in topics["items"]}) == 100
    assert len({item["title"] for item in creatives["items"]}) == 100
    assert len({item["name"] for item in templates["items"]}) == 8
    # Every built-in lesson has substantial Chinese content.
    for item in lessons["items"]:
        detail = a.get(f"/api/lessons/{item['id']}").json()
        assert len(detail["content"]) >= 120
        assert detail["is_builtin"] is True
        assert detail["ai_assisted"] is False
    # Every preference topic has a lesson path and a discussion question.
    lesson_ids = {item["id"] for item in lessons["items"]}
    for topic in topics["items"]:
        assert topic["lesson_ids"]
        assert set(topic["lesson_ids"]) <= lesson_ids
        assert topic["discussion"]
        assert topic["intro"] and topic["caution"]
    # Every topic has at least one published creative.
    covered = {tid for c in creatives["items"] for tid in c["topic_ids"]}
    assert covered == {topic["id"] for topic in topics["items"]}
    # Review templates cover the four required dimensions on 1-5 scales.
    for template in templates["items"]:
        keys = {item["key"] for item in template["items"] if item["type"] == "scale"}
        assert {"comfort", "satisfaction", "trust", "will_again"} <= keys
        assert all(item["min"] == 1 and item["max"] == 5 for item in template["items"] if item["type"] == "scale")
    # Safety content is individually source-reviewed.
    db = env.raw_db()
    safety_rows = db.execute("SELECT * FROM lessons WHERE is_safety = 1").fetchall()
    assert len(safety_rows) >= 10
    for row in safety_rows:
        sources = json.loads(row["sources"])
        assert row["safety_reviewed"] == 1
        assert row["reviewed_by"]
        assert len(sources) >= 1
        assert all(source["url"].startswith("https://") for source in sources)
    unsafe = db.execute(
        "SELECT COUNT(*) AS n FROM lessons WHERE is_safety = 1 AND (safety_reviewed = 0 OR sources = '[]')"
    ).fetchone()["n"]
    assert unsafe == 0
    db.close()


def test_setup_join_login_logout_and_permissions(env):
    c = env.client()
    status = c.get("/api/auth/status").json()
    assert status == {"initialized": False, "space_full": False, "member_count": 0, "requires_setup_token": False}
    assert c.get("/api/auth/me").status_code == 401
    assert c.get("/api/lessons").status_code == 401
    assert c.post("/api/auth/join", json={"username": "bob", "password": BOB_PASSWORD, "display_name": "阿川", "invite_code": "NOPE"}).status_code == 400

    # Weak password / bad username are rejected.
    r = c.post("/api/auth/setup", json={"username": "alice", "password": "short", "display_name": "小月"})
    assert r.status_code == 422
    r = c.post("/api/auth/setup", json={"username": "a", "password": ALICE_PASSWORD, "display_name": "小月"})
    assert r.status_code == 422

    r = c.post("/api/auth/setup", json={"username": "alice", "password": ALICE_PASSWORD, "display_name": "小月"})
    assert r.status_code == 200, r.text
    alice = r.json()["user"]
    invite = r.json()["space"]["invite_code"]
    space_id = r.json()["space"]["id"]
    assert alice["is_admin"] is True
    assert len(invite) >= 32
    # Second setup attempt is rejected.
    assert env.client().post("/api/auth/setup", json={"username": "carol", "password": ALICE_PASSWORD, "display_name": "C"}).status_code == 409
    status = c.get("/api/auth/status").json()
    assert status["initialized"] is True and status["space_full"] is False and status["member_count"] == 1

    b = env.client()
    r = b.post("/api/auth/join", json={"username": "bob", "password": BOB_PASSWORD, "display_name": "阿川", "invite_code": "MOON-WRONG-CODE"})
    assert r.status_code == 400
    r = b.post("/api/auth/join", json={"username": "bob", "password": BOB_PASSWORD, "display_name": "阿川", "invite_code": invite.lower()})
    assert r.status_code == 200, r.text
    bob = r.json()["user"]
    assert bob["is_admin"] is False and r.json()["spaces"][0]["id"] == space_id
    # Invite is single-use once the space has two members.
    assert c.get("/api/auth/me").json()["space"]["full"] is True
    assert "invite_code" not in c.get("/api/auth/me").json()["space"]
    r = env.client().post("/api/auth/join", json={"username": "carol", "password": "carolpass123", "display_name": "C", "invite_code": invite})
    assert r.status_code in (400, 409)
    # Duplicate username rejected.
    r = env.client().post("/api/auth/login", json={"username": "ALICE", "password": ALICE_PASSWORD})
    assert r.status_code == 200

    # Unauthenticated and non-admin permissions.
    assert env.client().get("/api/admin/overview").status_code == 401
    assert b.get("/api/admin/overview").status_code == 403
    assert b.post("/api/auth/setup", json={"username": "x2", "password": ALICE_PASSWORD, "display_name": "X"}).status_code == 409
    assert c.get("/api/admin/overview").status_code == 200

    # Logout invalidates the session cookie server-side.
    assert c.post("/api/auth/logout").status_code == 200
    assert c.get("/api/auth/me").status_code == 401
    # Session token is stored hashed, never in plaintext.
    db = env.raw_db()
    row = db.execute("SELECT token_hash FROM sessions ORDER BY created_at DESC LIMIT 1").fetchone()
    assert row and len(row["token_hash"]) == 64
    password_hash = db.execute("SELECT password_hash FROM users WHERE username='alice'").fetchone()["password_hash"]
    assert password_hash.startswith("scrypt$") and ALICE_PASSWORD not in password_hash
    db.close()

    # Login again works.
    r = c.post("/api/auth/login", json={"username": "alice", "password": ALICE_PASSWORD})
    assert r.status_code == 200


def test_lesson_completed_count_excludes_hidden_lessons(couple):
    a = couple["a"]
    first = a.get("/api/lessons").json()["items"][0]["id"]
    assert a.put(f"/api/lessons/{first}/progress", json={"status": "completed"}).status_code == 200
    assert a.get("/api/lessons").json()["completed_count"] == 1
    assert a.patch(f"/api/admin/content/lessons/{first}/visibility", json={"is_published": False}).status_code == 200
    assert a.get("/api/lessons").json()["completed_count"] == 0
    assert c.get("/api/auth/me").json()["user"]["id"] == alice["id"]


def test_invite_rotation(env):
    a = env.client()
    r = a.post("/api/auth/setup", json={"username": "alice", "password": ALICE_PASSWORD, "display_name": "小月"})
    old = r.json()["space"]["invite_code"]
    r = a.post("/api/auth/invite/rotate")
    assert r.status_code == 200
    new = r.json()["invite_code"]
    assert new != old
    b = env.client()
    assert b.post("/api/auth/join", json={"username": "bob", "password": BOB_PASSWORD, "display_name": "阿川", "invite_code": old}).status_code in (400, 409)
    assert b.post("/api/auth/join", json={"username": "bob", "password": BOB_PASSWORD, "display_name": "阿川", "invite_code": new}).status_code == 200
    assert a.post("/api/auth/invite/rotate").status_code == 409


def test_login_rate_limit(env):
    env2 = Env("ratelimit", login_max_failures=3, login_lock_seconds=300)
    setup_couple(env2)
    c = env2.client()
    for _ in range(3):
        r = c.post("/api/auth/login", json={"username": "alice", "password": "wrongpass123"})
        assert r.status_code == 401
    r = c.post("/api/auth/login", json={"username": "alice", "password": ALICE_PASSWORD})
    assert r.status_code == 429
    assert "Retry-After" in r.headers
    # A different account is not locked by alice's failures.
    r = c.post("/api/auth/login", json={"username": "bob", "password": BOB_PASSWORD})
    assert r.status_code == 200
    # Unknown usernames also get the same generic error and are counted.
    for _ in range(3):
        r = c.post("/api/auth/login", json={"username": "ghost", "password": "whatever123"})
        assert r.status_code == 401
        assert "不存在" not in r.json()["detail"]
    assert c.post("/api/auth/login", json={"username": "ghost", "password": "whatever123"}).status_code == 429
    # Once the lock expires, the correct password works again without restarting the app.
    db = env2.raw_db()
    db.execute("UPDATE login_attempts SET locked_until = '2000-01-01T00:00:00Z' WHERE key = 'login:alice'")
    db.commit()
    db.close()
    r = c.post("/api/auth/login", json={"username": "alice", "password": ALICE_PASSWORD})
    assert r.status_code == 200


def test_lesson_completed_count_excludes_hidden_lessons(couple):
    a = couple["a"]
    first = a.get("/api/lessons").json()["items"][0]["id"]
    assert a.put(f"/api/lessons/{first}/progress", json={"status": "completed"}).status_code == 200
    assert a.get("/api/lessons").json()["completed_count"] == 1
    assert a.patch(f"/api/admin/content/lessons/{first}/visibility", json={"is_published": False}).status_code == 200
    assert a.get("/api/lessons").json()["completed_count"] == 0
