from __future__ import annotations

import json

from support import (
    Env,
    agree_plan,
    confirm,
    create_plan,
    ended_plan,
    make_review_fields,
    ready_plan,
    start_plan,
    submit_review,
)


def _update_body(plan: dict, **overrides) -> dict:
    body = {
        "version": plan["version"],
        "title": plan["title"],
        "description": plan["description"],
        "topic_id": plan["topic_id"],
        "scheduled_at": plan["scheduled_at"],
        "activities": [{"creative_id": a.get("creative_id"), "title": a.get("title", "")} for a in plan["activities"]],
        "boundaries": plan["boundaries"],
        "checklist": plan["checklist"],
        "roles": {str(p["id"]): p["role"] for p in plan["participants"]},
    }
    body.update(overrides)
    return body


def test_stale_edit_cannot_overwrite_new_boundaries(couple):
    a, b = couple["a"], couple["b"]
    plan = create_plan(a, couple["alice"]["id"], couple["bob"]["id"])
    url = f"/api/plans/{plan['id']}"
    assert a.put(url, json=_update_body(plan, boundaries="new")).is_success
    stale = _update_body(plan, title="rename")
    assert b.put(url, json=stale).status_code == 409
    del stale["version"]
    assert b.put(url, json=stale).status_code == 422
    current = b.get(url).json()
    assert current["boundaries"] == "new" and current["version"] == 2


def test_activity_limit(couple):
    a = couple["a"]
    body = {"title": "test", "roles": {str(couple[k]["id"]): "co" for k in ("alice", "bob")}}
    for count in (29, 30, 31):
        body["activities"] = [{"title": str(i)} for i in range(count)]
        result = a.post("/api/plans", json=body)
        if count <= 30:
            assert len(result.json()["activities"]) == count
        else:
            assert result.status_code == 422


def test_plan_requires_two_members_and_valid_roles(env):
    a = env.client()
    r = a.post("/api/auth/setup", json={"username": "alice", "password": "alicepass123", "display_name": "小月"})
    alice = r.json()["user"]
    r = a.post(
        "/api/plans",
        json={"title": "一个人先规划", "roles": {str(alice["id"]): "lead"}, "checklist": [], "activities": []},
    )
    assert r.status_code == 409
    assert a.get("/api/plans").json()["items"] == []


def test_role_invalid_combinations_rejected(env, couple):
    a = couple["a"]
    alice, bob = couple["alice"], couple["bob"]
    base = {
        "title": "角色测试",
        "activities": [],
        "checklist": [],
        "boundaries": "随时可以停",
        "scheduled_at": None,
    }
    bad_roles = [
        {str(alice["id"]): "lead", str(bob["id"]): "lead"},
        {str(alice["id"]): "co", str(bob["id"]): "lead"},
        {str(alice["id"]): "follow", str(bob["id"]): "follow"},
        {str(alice["id"]): "lead"},
        {str(alice["id"]): "strange", str(bob["id"]): "co"},
    ]
    for roles in bad_roles:
        r = a.post("/api/plans", json={**base, "roles": roles})
        assert r.status_code == 422, (roles, r.text)
    r = a.post("/api/plans", json={**base, "roles": {str(alice["id"]): "co", str(bob["id"]): "co"}})
    assert r.status_code == 200
    assert r.json()["participants"][0]["role"] == r.json()["participants"][1]["role"] == "co"


def test_double_confirmation_flow_and_review_gate(env, couple):
    a, b = couple["a"], couple["b"]
    alice, bob = couple["alice"], couple["bob"]
    plan = create_plan(a, alice["id"], bob["id"])
    pid = plan["id"]
    assert plan["version"] == 1
    assert plan["state"] == "negotiating" and plan["state_label"] == "等待双方确认"
    assert plan["my_role"] == "lead" and plan["my_role_label"] == "主导方"
    assert {p["role"] for p in plan["participants"]} == {"lead", "follow"}
    assert plan["can"]["confirm_agree"] is True
    assert plan["can"]["confirm_ready"] is False
    # Reviews are locked until the plan has actually ended.
    assert b.get(f"/api/plans/{pid}/reviews").json()["can_review"] is False
    bad = b.put(f"/api/plans/{pid}/reviews", json={"template_id": "R01", "fields": []})
    assert bad.status_code == 409

    # Round 2 before both first-round confirmations is refused.
    r = b.post(f"/api/plans/{pid}/confirmations", json={"round": 2, "version": 1})
    assert r.status_code == 409
    # One confirmation is not enough to call the plan agreed.
    detail = confirm(a, pid, 1)
    assert detail["state"] == "negotiating"
    assert detail["my_confirmations"]["agree"] is True
    assert detail["partner_confirmations"]["agree"] is False
    other_view = b.get(f"/api/plans/{pid}").json()
    assert other_view["state"] == "negotiating"
    assert other_view["my_confirmations"]["agree"] is False
    assert other_view["partner_confirmations"]["agree"] is True
    # Bob confirming round 2 while round 1 is incomplete is still refused.
    assert b.post(f"/api/plans/{pid}/confirmations", json={"round": 2, "version": 1}).status_code == 409
    assert b.post(f"/api/plans/{pid}/start").status_code == 409

    detail = confirm(b, pid, 1)
    assert detail["state"] == "agreed" and detail["state_label"] == "计划已商定"
    # Bob now sees the pre-start confirmation as a separate step; Alice has not confirmed it yet.
    detail = confirm(b, pid, 2)
    assert detail["state"] == "agreed"
    assert detail["my_confirmations"]["ready"] is True
    assert detail["partner_confirmations"]["ready"] is False
    assert a.post(f"/api/plans/{pid}/start").status_code == 409
    detail = confirm(a, pid, 2)
    assert detail["state"] == "ready" and detail["state_label"] == "双方当前愿意开始"
    assert detail["my_confirmations"] == {"agree": True, "ready": True}
    # Idempotent confirmation does not break anything.
    assert confirm(a, pid, 2)["state"] == "ready"

    # Either person may start once both have confirmed readiness.
    detail = b.post(f"/api/plans/{pid}/start").json()
    assert detail["state"] == "in_progress"
    assert detail["started_at"]
    # No going back to editing while in progress; pause first.
    assert b.put(f"/api/plans/{pid}", json=_update_body(detail, title="篡改标题")).status_code == 409
    detail = b.post(f"/api/plans/{pid}/end").json()
    assert detail["state"] == "ended" and detail["ended_at"]
    # Ended plans are read-only.
    assert b.put(f"/api/plans/{pid}", json=_update_body(detail, title="又改")).status_code == 409
    assert b.post(f"/api/plans/{pid}/cancel").status_code == 409
    # Reviews become available to both.
    assert a.get(f"/api/plans/{pid}/reviews").json()["can_review"] is True
    assert b.get(f"/api/plans/{pid}/reviews").json()["can_review"] is True


def test_any_edit_invalidates_both_rounds_and_marks_role_change(env, couple):
    a, b = couple["a"], couple["b"]
    alice, bob = couple["alice"], couple["bob"]
    plan = create_plan(a, alice["id"], bob["id"])
    pid = plan["id"]
    detail = ready_plan(a, b, pid)
    assert detail["state"] == "ready"
    # Bob edits roles (swap lead/follow). The version increments and confirmations reset.
    new_roles = {str(alice["id"]): "follow", str(bob["id"]): "lead"}
    r = b.put(f"/api/plans/{pid}", json=_update_body(detail, roles=new_roles))
    assert r.status_code == 200, r.text
    detail = r.json()
    assert detail["version"] == 2
    assert detail["state"] == "negotiating"
    assert detail["state_label"] == "等待双方重新确认"
    assert detail["my_confirmations"] == {"agree": False, "ready": False}
    assert detail["partner_confirmations"] == {"agree": False, "ready": False}
    assert detail["confirmations"] == {"agree": [], "ready": []}
    assert detail["my_role"] == "lead"  # from Bob's perspective
    assert detail["history"][-1]["version"] == 2
    assert "roles" in detail["history"][-1]["change_flags"]
    assert "content" not in detail["history"][-1]["change_flags"]
    # Old-version confirmation rows remain as history in DB but do not count.
    db = env.raw_db()
    old_rows = db.execute(
        "SELECT COUNT(*) AS n FROM plan_confirmations WHERE plan_id = ? AND version = 1", (pid,)
    ).fetchone()["n"]
    assert old_rows == 4
    new_rows = db.execute(
        "SELECT COUNT(*) AS n FROM plan_confirmations WHERE plan_id = ? AND version = 2", (pid,)
    ).fetchone()["n"]
    assert new_rows == 0
    db.close()
    # Both must re-confirm round 1 on the new version; round 2 is refused until then.
    assert a.post(f"/api/plans/{pid}/confirmations", json={"round": 1, "version": 1}).status_code == 409
    assert a.post(f"/api/plans/{pid}/confirmations", json={"round": 2, "version": 2}).status_code == 409
    assert confirm(a, pid, 1)["state"] == "negotiating"
    assert confirm(b, pid, 1)["state"] == "agreed"
    # Changing only the boundaries also invalidates both rounds.
    detail = b.get(f"/api/plans/{pid}").json()
    detail = confirm(a, pid, 2)
    detail = confirm(b, pid, 2)
    assert detail["state"] == "ready"
    r = a.put(f"/api/plans/{pid}", json=_update_body(detail, boundaries="只牵手，不碰肩；红灯立即停止。"))
    assert r.status_code == 200
    detail = r.json()
    assert detail["version"] == 3 and detail["state"] == "negotiating"
    assert "boundaries" in detail["history"][-1]["change_flags"]
    assert detail["confirmations"] == {"agree": [], "ready": []}
    # Editing only the checklist also invalidates confirmations.
    ready_plan(a, b, pid)
    detail = b.get(f"/api/plans/{pid}").json()
    r = a.put(f"/api/plans/{pid}", json=_update_body(detail, checklist=["准备温水", "准备毛毯"]))
    detail = r.json()
    assert detail["version"] == 4 and detail["state"] == "negotiating"
    assert "checklist" in detail["history"][-1]["change_flags"]
    # Saving identical content does not create a new version or clear confirmations.
    detail = ready_plan(a, b, pid)
    before_version = detail["version"]
    r = a.put(f"/api/plans/{pid}", json=_update_body(detail))
    assert r.status_code == 200
    assert r.json()["version"] == before_version
    assert r.json()["state"] == "ready"


def test_withdraw_pause_resume_cancel(env, couple):
    a, b = couple["a"], couple["b"]
    alice, bob = couple["alice"], couple["bob"]
    plan = create_plan(a, alice["id"], bob["id"])
    pid = plan["id"]
    ready_plan(a, b, pid)
    # Alice withdraws only her own "ready" confirmation -> back to agreed, Bob's row remains.
    r = a.delete(f"/api/plans/{pid}/confirmations/2")
    assert r.status_code == 200
    detail = r.json()
    assert detail["state"] == "agreed"
    assert detail["my_confirmations"]["ready"] is False
    assert detail["confirmations"]["ready"] == [bob["id"]]
    # Re-confirming restores ready. Withdrawing round 1 voids both people's round 2.
    assert confirm(a, pid, 2)["state"] == "ready"
    r = b.delete(f"/api/plans/{pid}/confirmations/1")
    detail = r.json()
    assert detail["state"] == "negotiating"
    assert detail["confirmations"]["ready"] == []
    assert detail["my_confirmations"] == {"agree": False, "ready": False}
    other = a.get(f"/api/plans/{pid}").json()
    assert other["my_confirmations"] == {"agree": True, "ready": False}
    assert other["confirmations"]["ready"] == []

    # Pause anything, no reason required. Round 2 is cleared.
    detail = ready_plan(a, b, pid)
    r = b.post(f"/api/plans/{pid}/pause")
    assert r.status_code == 200
    detail = r.json()
    assert detail["state"] == "paused" and detail["paused_at"]
    assert detail["confirmations"]["ready"] == []
    assert b.post(f"/api/plans/{pid}/confirmations", json={"round": 2, "version": 1}).status_code == 409
    assert b.post(f"/api/plans/{pid}/start").status_code == 409
    # Resume requires both to re-confirm readiness.
    r = a.post(f"/api/plans/{pid}/resume")
    assert r.status_code == 200
    detail = r.json()
    assert detail["state"] == "agreed"
    assert detail["my_confirmations"]["agree"] is True
    assert detail["my_confirmations"]["ready"] is False
    assert detail["can"]["confirm_ready"] is True
    detail = confirm(a, pid, 2)
    detail = confirm(b, pid, 2)
    assert detail["state"] == "ready"
    detail = a.post(f"/api/plans/{pid}/start").json()
    assert detail["state"] == "in_progress"
    # Pausing mid-experience clears started_at; resuming returns to agreed and needs ready again.
    detail = b.post(f"/api/plans/{pid}/pause").json()
    assert detail["state"] == "paused" and detail["started_at"] is None
    detail = a.post(f"/api/plans/{pid}/resume").json()
    assert detail["state"] == "agreed"
    assert detail["started_at"] is None
    # Cancel is allowed from paused too and is final.
    detail = b.post(f"/api/plans/{pid}/pause").json()
    detail = a.post(f"/api/plans/{pid}/cancel").json()
    assert detail["state"] == "cancelled" and detail["cancelled_at"]
    assert b.post(f"/api/plans/{pid}/resume").status_code == 409
    assert b.post(f"/api/plans/{pid}/start").status_code == 409
    assert b.post(f"/api/plans/{pid}/confirmations", json={"round": 1, "version": 1}).status_code == 409
    assert b.delete(f"/api/plans/{pid}/confirmations/2").status_code == 409
    assert a.put(f"/api/plans/{pid}", json=_update_body(detail, title="取消后修改")).status_code == 409


def test_reviews_privacy_selective_sharing_and_averages(env, couple):
    a, b = couple["a"], couple["b"]
    alice, bob = couple["alice"], couple["bob"]
    plan = ended_plan(a, b, alice["id"], bob["id"])
    pid = plan["id"]
    templates = {t["id"]: t for t in a.get("/api/review-templates").json()["items"]}
    items = templates["R01"]["items"]
    alice_values = {
        "comfort": 5,
        "satisfaction": 2,
        "trust": 1,
        "will_again": 5,
        "favorite": "ALICE_SHARED_最想记住的一刻",
        "adjust": "ALICE_PRIVATE_SECRET_只给自己看",
    }
    alice_fields = make_review_fields(items, alice_values, ["satisfaction", "favorite"])

    # Partial draft: submission must wait until all questions are answered.
    partial = [f for f in alice_fields if f["key"] != "adjust"]
    r = a.put(f"/api/plans/{pid}/reviews", json={"template_id": "R01", "fields": partial})
    assert r.status_code == 200
    assert r.json()["my_review"]["status"] == "draft"
    assert a.post(f"/api/plans/{pid}/reviews/submit", json={"version": r.json()["my_review"]["updated_at"]}).status_code == 422
    # Draft shares are not visible to the partner.
    view_b = b.get(f"/api/plans/{pid}/reviews").json()
    assert view_b["partner_shared"] == []
    assert view_b["shared_averages"] == []
    # Finish the draft and submit.
    r = a.put(f"/api/plans/{pid}/reviews", json={"template_id": "R01", "version": r.json()["my_review"]["updated_at"], "fields": alice_fields})
    assert r.status_code == 200
    assert r.json()["my_review"]["status"] == "draft"
    r = a.post(f"/api/plans/{pid}/reviews/submit", json={"version": r.json()["my_review"]["updated_at"]})
    assert r.status_code == 200, r.text
    mine = r.json()["my_review"]
    assert mine["status"] == "submitted"
    assert {f["key"]: f["shared"] for f in mine["fields"]} == {
        "comfort": False, "satisfaction": True, "trust": False,
        "will_again": False, "favorite": True, "adjust": False,
    }
    # Template cannot be switched after the review exists.
    assert a.put(f"/api/plans/{pid}/reviews", json={"template_id": "R02", "fields": []}).status_code == 409

    view_b = b.get(f"/api/plans/{pid}/reviews").json()
    shared_keys = {entry["key"] for entry in view_b["partner_shared"]}
    assert shared_keys == {"satisfaction", "favorite"}
    values = {entry["key"]: entry["value"] for entry in view_b["partner_shared"]}
    assert values == {"satisfaction": 2, "favorite": alice_values["favorite"]}
    assert "ALICE_PRIVATE_SECRET_只给自己看" not in json.dumps(view_b, ensure_ascii=False)
    assert view_b["shared_averages"] == [
        {"key": "satisfaction", "label": "满意度", "count": 1, "average": 2.0, "min": 1, "max": 5}
    ]
    assert view_b["my_review"] is None
    # Alice still sees all her own fields, shared or not.
    own = a.get(f"/api/plans/{pid}/reviews").json()["my_review"]
    assert {f["key"]: f["value"] for f in own["fields"]}["adjust"] == alice_values["adjust"]
    assert own["fields"][0]["shared"] is False

    # Bob fills and submits his independent review with different sharing choices.
    bob_values = {
        "comfort": 1,
        "satisfaction": 4,
        "trust": 3,
        "will_again": 2,
        "favorite": "BOB_SHARED_我最喜欢的一刻",
        "adjust": "BOB_PRIVATE_SECRET_只给自己看",
    }
    bob_fields = make_review_fields(items, bob_values, ["satisfaction", "trust", "will_again", "favorite"])
    r = b.put(f"/api/plans/{pid}/reviews", json={"template_id": "R01", "fields": bob_fields})
    assert r.status_code == 200 and r.json()["my_review"]["status"] == "draft"
    # Even in Bob's own response, Alice's shared average is computed only from shared fields.
    assert b.post(f"/api/plans/{pid}/reviews/submit", json={"version": r.json()["my_review"]["updated_at"]}).status_code == 200
    view_a = a.get(f"/api/plans/{pid}/reviews").json()
    shared_b = {entry["key"]: entry["value"] for entry in view_a["partner_shared"]}
    assert shared_b == {
        "satisfaction": 4,
        "trust": 3,
        "will_again": 2,
        "favorite": "BOB_SHARED_我最喜欢的一刻",
    }
    assert "BOB_PRIVATE_SECRET_只给自己看" not in json.dumps(view_a, ensure_ascii=False)
    assert "comfort" not in shared_b
    averages = {row["key"]: row for row in view_a["shared_averages"]}
    # satisfaction: both shared (2 and 4) -> average 3 over 2 ratings.
    assert averages["satisfaction"]["count"] == 2 and averages["satisfaction"]["average"] == 3.0
    # trust: only Bob shared (3); Alice's private 1 is excluded -> count 1, average 3.
    assert averages["trust"]["count"] == 1 and averages["trust"]["average"] == 3.0
    # will_again: only Bob shared (2); Alice's private 5 must not appear at all.
    assert averages["will_again"]["count"] == 1 and averages["will_again"]["average"] == 2.0
    # comfort: neither shared -> not present in shared averages.
    assert "comfort" not in averages

    # At rest: review values are encrypted, no plaintext ratings or text appear in raw rows.
    db = env.raw_db()
    raw_rows = db.execute("SELECT value_enc FROM review_values").fetchall()
    assert raw_rows
    joined = " ".join(r["value_enc"] for r in raw_rows)
    assert all(r["value_enc"].startswith("enc:v1:") for r in raw_rows)
    assert "ALICE_PRIVATE_SECRET" not in joined and "BOB_PRIVATE_SECRET" not in joined
    assert "ALICE_SHARED" not in joined and "BOB_SHARED" not in joined
    db.close()

    # Changing a share flag after submission takes effect immediately for the partner's view.
    alice_fields_updated = make_review_fields(items, alice_values, ["favorite"])
    r = a.put(f"/api/plans/{pid}/reviews", json={"template_id": "R01", "version": own["updated_at"], "fields": alice_fields_updated})
    assert r.status_code == 200 and r.json()["my_review"]["status"] == "submitted"
    view_b = b.get(f"/api/plans/{pid}/reviews").json()
    assert {entry["key"] for entry in view_b["partner_shared"]} == {"favorite"}
    averages = {row["key"]: row for row in view_b["shared_averages"]}
    # Alice's satisfaction is no longer shared: only Bob's 4 remains.
    assert averages["satisfaction"]["count"] == 1 and averages["satisfaction"]["average"] == 4.0
    # Sharing only updates the partner view; no AI consent is implied anywhere.
    assert all(not c["allowed"] for c in a.get("/api/ai/consents").json()["categories"])


def test_review_requires_matching_template_fields(env, couple):
    a, b = couple["a"], couple["b"]
    plan = ended_plan(a, b, couple["alice"]["id"], couple["bob"]["id"])
    pid = plan["id"]
    r = a.put(
        f"/api/plans/{pid}/reviews",
        json={"template_id": "R02", "fields": [{"key": "not_a_field", "value": 3, "shared": False}]},
    )
    assert r.status_code == 422
    r = a.put(
        f"/api/plans/{pid}/reviews",
        json={"template_id": "R02", "fields": [{"key": "comfort", "value": 9, "shared": False}]},
    )
    assert r.status_code == 422
    r = a.put(
        f"/api/plans/{pid}/reviews",
        json={"template_id": "R02", "fields": [{"key": "one_word", "value": "温柔", "shared": True}]},
    )
    assert r.status_code == 200
    # The first save fixed the template at R02.
    assert a.put(f"/api/plans/{pid}/reviews", json={"template_id": "R01", "fields": []}).status_code == 409
    assert a.post(f"/api/plans/{pid}/reviews/submit", json={"version": r.json()["my_review"]["updated_at"]}).status_code == 422


def test_stale_review_cannot_submit_or_restore_sharing(couple):
    a, b = couple["a"], couple["b"]
    pid = ended_plan(a, b, couple["alice"]["id"], couple["bob"]["id"])["id"]
    url = f"/api/plans/{pid}/reviews"
    items = next(t["items"] for t in a.get("/api/review-templates").json()["items"] if t["id"] == "R01")
    body = {"template_id": "R01", "fields": make_review_fields(items, {}, ["comfort"])}
    first = a.put(url, json=body).json()["my_review"]["updated_at"]
    assert a.put(url, json=body).status_code == 409
    updated = a.put(url, json=dict(body, version=first)).json()["my_review"]
    assert a.post(url + "/submit", json={"version": first}).status_code == 409
    assert not b.get(url).json()["partner_shared"]
    submitted = a.post(url + "/submit", json={"version": updated["updated_at"]}).json()["my_review"]
    assert b.get(url).json()["participants_shared"][0]["author_id"] == couple["alice"]["id"]
    body["version"] = submitted["updated_at"]
    assert a.put(url, json=dict(body, fields=make_review_fields(items, {}, []))).is_success
    body["fields"][1]["value"] = 4
    assert a.put(url, json=body).status_code == 409
    view = b.get(url).json()
    assert not view["participants_shared"] and not view["partner_shared"] and not view["shared_averages"]


def test_removed_review_template_preserves_draft(couple):
    a, b = couple["a"], couple["b"]
    pid = ended_plan(a, b, couple["alice"]["id"], couple["bob"]["id"])["id"]
    url = f"/api/plans/{pid}/reviews"
    template = next(t for t in a.get("/api/review-templates").json()["items"] if t["id"] == "R01")
    fields = make_review_fields(template["items"], dict(
        comfort=5, satisfaction=4, trust=5, will_again=4, favorite="海边", adjust="时间"), [])
    payload = {"template_id":"R01", "fields":fields}
    saved = a.put(url, json=payload)
    assert saved.is_success
    assert a.delete("/api/admin/content/templates/R01").is_success
    assert b.put(url, json=payload).status_code == 409
    payload["version"] = saved.json()["my_review"]["updated_at"]
    saved = a.put(url, json=payload)
    assert saved.is_success
    payload["version"] = saved.json()["my_review"]["updated_at"]
    assert a.post(url+"/submit", json={"version": payload["version"]}).is_success
    assert a.get(url).json()["my_review"]["template_id"] == "R01"
