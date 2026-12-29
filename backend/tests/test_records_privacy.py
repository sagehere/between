from __future__ import annotations

import json

from support import create_plan, ended_plan, make_review_fields, submit_review


def test_diary_is_private_and_sharing_copies_exact_selected_text(env, couple):
    a, b = couple["a"], couple["b"]
    secret_a = "日记第一段_PRIVATE_ALPHA_只属于我"
    secret_b = "第二段_SHARED_BETA_愿意分享"
    secret_c = "第三段_PRIVATE_GAMMA_永远不分享"
    title = "私密标题_PRIVATE_TITLE"
    content = f"{secret_a}\n\n{secret_b}\n\n{secret_c}"
    r = a.post("/api/diary", json={"title": title, "content": content})
    assert r.status_code == 200, r.text
    entry = r.json()
    eid = entry["id"]
    # Default private: partner cannot list, read, edit or share it.
    assert b.get("/api/diary").json()["items"] == []
    assert b.get(f"/api/diary/{eid}").status_code == 404
    assert b.put(f"/api/diary/{eid}", json={"title": "偷看", "content": "篡改"}).status_code == 404
    assert b.post(f"/api/diary/{eid}/share", json={"mode": "full"}).status_code == 404
    # Encryption at rest: neither title nor content appears in the raw database row.
    db = env.raw_db()
    row = db.execute("SELECT * FROM diary_entries WHERE id = ?", (eid,)).fetchone()
    assert row["title_enc"].startswith("enc:v1:") and row["content_enc"].startswith("enc:v1:")
    assert "PRIVATE_TITLE" not in row["title_enc"] and "PRIVATE_ALPHA" not in row["content_enc"]
    db.close()

    # Preview of an excerpt is exactly the selected text; arbitrary non-source text is refused.
    r = a.post(f"/api/diary/{eid}/share/preview", json={"mode": "excerpt", "text": secret_b})
    assert r.status_code == 200 and r.json()["text"] == secret_b
    assert a.post(f"/api/diary/{eid}/share", json={"mode": "excerpt", "text": "不在日记里的文字"}).status_code == 422
    assert a.post(f"/api/diary/{eid}/share", json={"mode": "excerpt", "text": "   "}).status_code == 422

    # Share only the selected sentence.
    r = a.post(f"/api/diary/{eid}/share", json={"mode": "excerpt", "text": secret_b})
    assert r.status_code == 200, r.text
    snap = r.json()
    assert snap["kind"] == "diary_excerpt" and snap["text"] == secret_b
    # Partner sees only the snapshot; other paragraphs and the title are absent everywhere.
    snapshots_b = b.get("/api/snapshots").json()["items"]
    assert len(snapshots_b) == 1 and snapshots_b[0]["text"] == secret_b
    assert snapshots_b[0]["can_revoke"] is False
    timeline_b = b.get("/api/timeline").json()
    timeline_text = json.dumps(timeline_b, ensure_ascii=False)
    assert secret_b in timeline_text
    assert secret_a not in timeline_text and secret_c not in timeline_text and "PRIVATE_TITLE" not in timeline_text
    # Bob cannot revoke Alice's share; Alice can.
    assert b.delete(f"/api/snapshots/{snap['id']}").status_code == 403
    # Raw snapshot is encrypted at rest too.
    db = env.raw_db()
    raw_snap = db.execute("SELECT text_enc FROM shared_snapshots WHERE id = ?", (snap["id"],)).fetchone()["text_enc"]
    assert raw_snap.startswith("enc:v1:") and "SHARED_BETA" not in raw_snap
    db.close()

    # Editing the original never changes an already shared copy.
    share = f"/api/diary/{eid}/share"
    preview = a.post(share + "/preview", json={"mode": "full"}).json()
    new_content = "原文已经改写，不再包含旧句子。\n\n新增的后记_NEW_EPILOGUE"
    r = a.put(f"/api/diary/{eid}", json={"title": "改过的标题", "content": new_content})
    assert r.status_code == 200
    assert a.post(share, json={"mode": "full", "text": preview["text"]}).status_code == 409
    assert a.post(share, json={"mode": "full"}).status_code == 409
    snapshots_b = b.get("/api/snapshots").json()["items"]
    assert snapshots_b[0]["text"] == secret_b
    # Timeline still carries the old snapshot copy, not the new content.
    tl = json.dumps(b.get("/api/timeline").json(), ensure_ascii=False)
    assert secret_b in tl and "NEW_EPILOGUE" not in tl

    # Full share copies the whole entry at that moment (title + content).
    preview = a.post(share + "/preview", json={"mode": "full"}).json()
    r = a.post(share, json={"mode": "full", "text": preview["text"]})
    assert r.status_code == 200
    full_snap = r.json()
    assert "改过的标题" in full_snap["text"] and "NEW_EPILOGUE" in full_snap["text"]
    # Both snapshots exist for the author and partner; only the author has revoke permission.
    assert len(b.get("/api/snapshots").json()["items"]) == 2
    assert all(item["can_revoke"] is False for item in b.get("/api/snapshots").json()["items"])
    # Revoking removes it from the shared timeline for both, while keeping the original diary private.
    assert a.delete(f"/api/snapshots/{full_snap['id']}").status_code == 200
    b_items = b.get("/api/snapshots").json()["items"]
    assert [item["id"] for item in b_items] == [snap["id"]]
    # Deleting the original entry leaves the shared snapshot copy intact.
    assert a.delete(f"/api/diary/{eid}").status_code == 200
    assert b.get("/api/snapshots").json()["items"][0]["text"] == secret_b
    # Sharing never enabled AI consent.
    assert all(not c["allowed"] for c in a.get("/api/ai/consents").json()["categories"])


def test_timeline_and_badges_only_use_shared_review_content(env, couple):
    a, b = couple["a"], couple["b"]
    alice, bob = couple["alice"], couple["bob"]
    plan = create_plan(a, alice["id"], bob["id"])
    pid = plan["id"]
    # Badges so far: plan created only.
    ms = a.get("/api/milestones").json()
    earned = {m["code"] for m in ms["items"] if m["awarded"]}
    assert "first_plan" in earned and "first_agreement" not in earned
    assert "first_shared_review" not in earned

    # Complete the lifecycle.
    from support import ready_plan

    ready_plan(a, b, pid)
    started = a.post(f"/api/plans/{pid}/start").json()
    assert started["state"] == "in_progress"
    ended = b.post(f"/api/plans/{pid}/end").json()
    assert ended["state"] == "ended"
    earned = {m["code"] for m in a.get("/api/milestones").json()["items"] if m["awarded"]}
    assert {"first_plan", "first_agreement", "first_ready", "first_experience"} <= earned
    assert "first_shared_review" not in earned and "mutual_share" not in earned
    timeline_before = a.get("/api/timeline").json()["items"]
    assert any(item["type"] == "badge" for item in timeline_before)
    assert not any(item["type"] == "shared_review" for item in timeline_before)

    items = next(t["items"] for t in a.get("/api/review-templates").json()["items"] if t["id"] == "R05")
    alice_values = {
        "comfort": 5, "satisfaction": 4, "trust": 4, "will_again": 5,
        "sensory_memory": "ALICE_SHARE_温暖灯光", "next_tweak": "ALICE_SECRET_不要出现在共同空间",
    }
    # Draft with shared flags: nothing reaches the timeline or badges yet.
    r = a.put(
        f"/api/plans/{pid}/reviews",
        json={"template_id": "R05", "fields": make_review_fields(items, alice_values, ["sensory_memory"])},
    )
    assert r.status_code == 200
    tl = json.dumps(a.get("/api/timeline").json(), ensure_ascii=False)
    assert "ALICE_SHARE_温暖灯光" not in tl and "ALICE_SECRET" not in tl
    assert "first_shared_review" not in {m["code"] for m in a.get("/api/milestones").json()["items"] if m["awarded"]}
    # Submit Alice's review -> her shared item appears, nothing private does.
    assert a.post(f"/api/plans/{pid}/reviews/submit", json={"version": r.json()["my_review"]["updated_at"]}).status_code == 200
    tl_json = json.dumps(b.get("/api/timeline").json(), ensure_ascii=False)
    assert "badge-first_shared_review" in tl_json
    assert "ALICE_SHARE_温暖灯光" in tl_json
    assert "ALICE_SECRET_不要出现在共同空间" not in tl_json
    review_items = [i for i in b.get("/api/timeline").json()["items"] if i["type"] == "shared_review"]
    assert len(review_items) == 1
    assert {entry["key"] for entry in review_items[0]["entries"]} == {"sensory_memory"}
    assert review_items[0]["author_name"] == "小月"
    earned = {m["code"] for m in a.get("/api/milestones").json()["items"] if m["awarded"]}
    assert "first_shared_review" in earned and "mutual_share" not in earned
    # Bob also submits with one shared item -> mutual_share is awarded.
    bob_values = {
        "comfort": 2, "satisfaction": 3, "trust": 5, "will_again": 4,
        "sensory_memory": "BOB_SHARE_很安静", "next_tweak": "BOB_SECRET_只给自己",
    }
    submitted = submit_review(b, pid, bob_values, [], template_id="R05", template_items=items)
    assert "badge-mutual_share" not in a.get("/api/timeline").text
    assert b.put(
        f"/api/plans/{pid}/reviews",
        json={"template_id": "R05", "version": submitted["my_review"]["updated_at"], "fields": make_review_fields(items, bob_values, ["trust"])},
    ).is_success
    assert "badge-mutual_share" in a.get("/api/timeline").text
    earned = {m["code"] for m in a.get("/api/milestones").json()["items"] if m["awarded"]}
    assert "mutual_share" in earned
    tl_json = json.dumps(a.get("/api/timeline").json(), ensure_ascii=False)
    assert "BOB_SHARE_很安静" not in tl_json  # Bob marked it unshared
    assert "BOB_SECRET_只给自己" not in tl_json
    # The shared numeric field 'trust' appears, the unshared numeric comfort must not.
    bob_items = [i for i in a.get("/api/timeline").json()["items"] if i["type"] == "shared_review" and i["author_name"] == "阿川"]
    assert len(bob_items) == 1
    assert {entry["key"]: entry["value"] for entry in bob_items[0]["entries"]} == {"trust": 5}
    # Public plan events are shown; shared review is never leaked before submission.
    event_types = {item["event"] for item in a.get("/api/timeline").json()["items"] if item["type"] == "plan_event"}
    assert {"plan_created", "plan_agreed", "plan_ready", "plan_started", "plan_ended"} <= event_types
    # Milestone stats are derived from shared facts only.
    stats = a.get("/api/milestones").json()["stats"]
    assert stats["ended_plans"] == 1 and stats["shared_review_items"] == 2


def test_preference_and_review_history_never_leak_into_partner_views(env, couple):
    a, b = couple["a"], couple["b"]
    alice, bob = couple["alice"], couple["bob"]
    a.put("/api/preferences/t005", json={"choice": "interested"})
    a.put("/api/preferences/t005", json={"choice": "refuse"})
    b.put("/api/preferences/t005", json={"choice": "curious"})
    # No shared timeline event is created for private preferences.
    timeline = json.dumps(a.get("/api/timeline").json(), ensure_ascii=False)
    assert "t005" not in timeline and "兴趣清单" not in timeline
    # Partner's exploration map does not reveal Alice's choice or history.
    map_b = b.get("/api/exploration-map").json()
    assert all(item["topic_id"] != "t005" for item in map_b["items"])
    # Shared matches only show a topic when both have a permissible matching answer:
    # Alice refused, so even though Bob chose curious, no recommendation appears.
    assert all(item["topic"]["id"] != "t005" for item in b.get("/api/matches").json()["items"])
