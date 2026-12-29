from __future__ import annotations

import json

import httpx

from support import (
    ALICE_PASSWORD,
    Env,
    ai_text_response,
    create_plan,
    ended_plan,
    make_ai_env,
    ready_plan,
    setup_couple,
    submit_review,
)


def _chat(client, message="我们下一步可以做什么？"):
    return client.post("/api/ai/chat", json={"message": message})


def _messages_text(call) -> str:
    return "\n".join(m["content"] for m in call["body"]["messages"])


def _set_consent(client, category, allowed=True):
    r = client.put(f"/api/ai/consents/{category}", json={"allowed": allowed})
    assert r.status_code == 200, r.text
    return r.json()


def test_admin_model_discovery():
    calls = []

    def handler(request):
        calls.append(request)
        if request.url.host == "other.test":
            return httpx.Response(401, text="secret")
        return httpx.Response(200, json={"data": [{"id": "z"}, {"id": "a"}, {"id": "z"}, {}, None]})

    env = Env(ai_transport=httpx.MockTransport(handler))
    pair = setup_couple(env)
    a, b = pair["a"], pair["b"]
    url = "/api/admin/ai-config"
    path = url + "/models"
    form = dict(mode="admin", ai_base_url="https://llm.test/v1/chat/completions/", ai_api_key="secret")
    assert b.post(path, json=form).status_code == 403
    assert a.post(path, json=dict(form, ai_base_url="file:///tmp")).status_code == 422
    assert not calls
    assert a.post(path, json=form).json() == {"models": ["a", "z"]}
    assert calls[-1].method == "GET" and str(calls[-1].url) == "https://llm.test/v1/models"
    assert calls[-1].headers["authorization"] == "Bearer secret"
    assert not a.get("/api/ai/status").json()["configured"]
    assert a.put(url, json=dict(form, ai_model="a")).is_success
    reuse = dict(form, reuse_key=True, ai_api_key="")
    assert a.post(path, json=reuse).is_success
    assert calls[-1].headers["authorization"] == "Bearer secret"
    assert a.put(url, json=dict(reuse, ai_model="z")).is_success
    assert a.get("/api/ai/status").json()["model"] == "z"
    reuse["ai_base_url"] = "https://other.test/v1"
    assert a.post(path, json=reuse).status_code == 409
    assert len(calls) == 2
    failure = a.post(path, json=dict(reuse, reuse_key=False))
    assert failure.status_code == 502 and "secret" not in failure.text
    assert "authorization" not in calls[-1].headers


def test_ai_admin_config():
    env, calls = make_ai_env(lambda _: ai_text_response("ok"))
    pair = setup_couple(env)
    a, b = pair["a"], pair["b"]
    url = "/api/admin/ai-config"
    config = dict(mode="admin", ai_base_url="https://new.test/v1", ai_model="new", ai_api_key="hidden-token")
    assert b.put(url, json=config).status_code == 403
    assert a.put(url, json=dict(config, ai_base_url="file:///test")).status_code == 422
    assert a.put(url, json=dict(config, ai_max_tokens=8192)).is_success
    assert config["ai_api_key"] not in a.get("/api/admin/overview").text
    with env.raw_db() as db:
        assert db.execute("SELECT value FROM meta WHERE key='ai_config'").fetchone()[0].startswith("enc:v1:")
    assert a.post(url + "/test").is_success
    assert calls[-1]["body"]["max_tokens"] == 16
    assert _chat(b).is_success
    assert calls[-1]["body"]["max_tokens"] == 8192
    assert calls[-1]["headers"]["authorization"] == "Bearer hidden-token"
    assert b.get("/api/ai/status").json()["model"] == "new"
    assert b.get("/api/ai/status").json()["timeout_seconds"] == 180
    assert a.put(url, json=dict(config, ai_api_key="", ai_base_url="https://other.test")).is_success
    assert _chat(b).is_success and "authorization" not in calls[-1]["headers"]
    assert a.put(url, json={"mode": "off"}).is_success
    assert not b.get("/api/ai/status").json()["configured"]
    assert a.put(url, json={"mode": "env"}).is_success
    assert b.get("/api/ai/status").json()["model"] == "mock-model"


def test_ai_request_scope_consent_and_withdrawal(env, couple):
    # Rebuild a mock-AI environment with the same couple scenario in a dedicated app.
    def handler(request: httpx.Request) -> httpx.Response:
        return ai_text_response("MOCK_REPLY：先一起了解，再慢慢决定。")

    ai_env, calls = make_ai_env(handler)
    c = setup_couple(ai_env)
    a, b = c["a"], c["b"]
    alice, bob = c["alice"], c["bob"]
    # This consent scenario exercises more than ten consecutive requests.
    assert a.put(f"/api/admin/ai-quotas/{alice['id']}", json={"daily_limit": 30}).is_success
    # Shared data of various kinds, with clearly distinguishable secrets.
    a.put("/api/preferences/t001", json={"choice": "interested"})
    b.put("/api/preferences/t001", json={"choice": "interested"})
    plan = ended_plan(a, b, alice["id"], bob["id"], title="PLAN_TITLE_SHARED_周六夜", description="PLAN_DESC_SHARED_温柔探索")
    pid = plan["id"]
    items = next(t["items"] for t in a.get("/api/review-templates").json()["items"] if t["id"] == "R01")
    alice_values = {
        "comfort": 5, "satisfaction": 4, "trust": 4, "will_again": 5,
        "favorite": "REVIEW_ALICE_SHARED_感受很好",
        "adjust": "REVIEW_ALICE_PRIVATE_不想说",
    }
    fields = [
        {"key": item["key"], "value": alice_values.get(item["key"], "" if item["type"] == "text" else 3),
         "shared": item["key"] == "favorite"}
        for item in items
    ]
    saved = a.put(f"/api/plans/{pid}/reviews", json={"template_id": "R01", "fields": fields})
    assert saved.status_code == 200
    assert a.post(f"/api/plans/{pid}/reviews/submit", json={"version": saved.json()["my_review"]["updated_at"]}).status_code == 200
    diary = a.post("/api/diary", json={"title": "DIARY_PRIVATE_TITLE", "content": "DIARY_PRIVATE_PART_只给自己\n\nDIARY_SHARED_PART_愿意分享"}).json()
    assert a.post(f"/api/diary/{diary['id']}/share", json={"mode": "excerpt", "text": "DIARY_SHARED_PART_愿意分享"}).status_code == 200
    share = f"/api/diary/{diary['id']}/share"
    preview = a.post(share + "/preview", json={"mode": "full"}).json()
    assert a.post(share, json={"mode": "full", "text": preview["text"]}).status_code == 200
    # Alice completes a lesson (personal learning progress).
    first_lesson = a.get("/api/topics").json()["items"][0]["lesson_ids"][0]
    first_lesson_title = a.get(f"/api/lessons/{first_lesson}").json()["title"]
    assert a.put(f"/api/lessons/{first_lesson}/progress", json={"status": "completed"}).status_code == 200

    status = a.get("/api/ai/status").json()
    assert status["configured"] is True and status["model"] == "mock-model"
    # All categories are off by default.
    overview = a.get("/api/ai/consents").json()
    assert all(not cat["allowed"] and not cat["usable"] for cat in overview["categories"])

    # 1) No consent: a request may only contain the question + public library overview.
    r = _chat(a)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["reply"].startswith("MOCK_REPLY") and body["used_categories"] == []
    call = calls[-1]
    assert call["url"] == "https://mock-llm.example/v1/chat/completions"
    assert call["body"]["model"] == "mock-model"
    assert call["headers"]["authorization"] == "Bearer test-api-key"
    text = _messages_text(call)
    for secret in (
        "DIARY_PRIVATE_PART", "DIARY_SHARED_PART", "REVIEW_ALICE_SHARED", "REVIEW_ALICE_PRIVATE",
        "PLAN_TITLE_SHARED", "PLAN_DESC_SHARED", "一起认识 BDSM",
    ):
        assert secret not in text, f"unexpected data without consent: {secret}"
    assert "我们下一步可以做什么？" in text
    # The provider receives exactly the current question, never the whole page or drafts.
    user_messages = [m for m in call["body"]["messages"] if m["role"] == "user"]
    assert len(user_messages) == 1 and user_messages[0]["content"] == "我们下一步可以做什么？"

    # 2) Joint categories need BOTH people to opt in.
    _set_consent(a, "common_interests", True)
    r = _chat(a)
    assert "common_interests" not in r.json()["used_categories"]
    assert "一起认识 BDSM" not in _messages_text(calls[-1])
    _set_consent(b, "common_interests", True)
    r = _chat(a)
    assert "common_interests" in r.json()["used_categories"]
    text = _messages_text(calls[-1])
    assert "一起认识 BDSM" in text
    assert "PLAN_TITLE_SHARED" not in text  # different category, not yet allowed
    # Partner's view exposes only consent flags, not content.
    b_overview = {cat["key"]: cat for cat in b.get("/api/ai/consents").json()["categories"]}
    assert b_overview["common_interests"]["allowed"] is True and b_overview["shared_reviews"]["allowed"] is False

    # 3) Plans and shared reviews require both.
    _set_consent(a, "plans", True)
    _set_consent(b, "plans", True)
    r = _chat(a)
    text = _messages_text(calls[-1])
    assert "plans" in r.json()["used_categories"] and "PLAN_TITLE_SHARED_周六夜" in text
    _set_consent(a, "shared_reviews", True)
    assert "shared_reviews" not in _chat(a).json()["used_categories"]
    _set_consent(b, "shared_reviews", True)
    r = _chat(a)
    text = _messages_text(calls[-1])
    assert "shared_reviews" in r.json()["used_categories"]
    assert "REVIEW_ALICE_SHARED_感受很好" in text
    assert "REVIEW_ALICE_PRIVATE_不想说" not in text
    # The unshared numeric ratings must not appear in the generated context either.
    assert "REVIEW_ALICE_PRIVATE" not in text

    # 4) Shared diary snapshots require both; only the excerpt, never private paragraphs.
    _set_consent(a, "shared_diary", True)
    assert "shared_diary" not in _chat(a).json()["used_categories"]
    _set_consent(b, "shared_diary", True)
    r = _chat(a)
    text = _messages_text(calls[-1])
    assert "shared_diary" in r.json()["used_categories"]
    assert "DIARY_SHARED_PART_愿意分享" in text
    assert "DIARY_PRIVATE_PART" not in text and "DIARY_PRIVATE_TITLE" not in text

    # 5) Milestones require both.
    _set_consent(a, "milestones", True)
    _set_consent(b, "milestones", True)
    r = _chat(a)
    assert "milestones" in r.json()["used_categories"] and "初次同行" in _messages_text(calls[-1])

    # 6) Learning progress is personal: only Alice's consent is needed, and Bob's request does not get it.
    _set_consent(a, "learning_progress", True)
    r = _chat(a)
    assert "learning_progress" in r.json()["used_categories"]
    assert first_lesson_title in _messages_text(calls[-1])
    r_b = _chat(b)
    assert "learning_progress" not in r_b.json()["used_categories"]
    assert "已完成" not in _messages_text(calls[-1])

    # 7) Withdrawing any category removes it from the very next request (no cached old summary).
    _set_consent(a, "plans", False)
    assert "shared_reviews" in _chat(a).json()["used_categories"]
    assert "PLAN_TITLE_SHARED" not in _messages_text(calls[-1])
    _set_consent(a, "shared_reviews", False)
    r = _chat(a)
    assert "shared_reviews" not in r.json()["used_categories"]
    text = _messages_text(calls[-1])
    assert "REVIEW_ALICE_SHARED_感受很好" not in text and "REVIEW_ALICE_PRIVATE" not in text
    # Bob still allowed reviews, but Alice's withdrawal is enough to block the joint category.
    _set_consent(b, "shared_diary", False)
    r = _chat(a)
    assert "shared_diary" not in r.json()["used_categories"]
    assert "DIARY_SHARED_PART" not in _messages_text(calls[-1])
    _set_consent(a, "common_interests", False)
    r = _chat(a)
    assert "common_interests" not in r.json()["used_categories"]
    assert "一起认识 BDSM" not in _messages_text(calls[-1])
    _set_consent(b, "milestones", False)
    r = _chat(a)
    assert "milestones" not in r.json()["used_categories"]
    assert "初次同行" not in _messages_text(calls[-1])

    # A stale tab cannot reintroduce a withdrawn field even with AI consent enabled.
    _set_consent(a, "shared_reviews", True)
    url = f"/api/plans/{pid}/reviews"
    version = a.get(url).json()["my_review"]["updated_at"]
    old = dict(template_id="R01", version=version, fields=fields)
    assert a.put(url, json=dict(old, fields=[dict(f, shared=False) for f in fields])).is_success
    assert a.put(url, json=old).status_code == 409
    assert "shared_reviews" in _chat(b).json()["used_categories"]
    assert "REVIEW_ALICE_SHARED" not in _messages_text(calls[-1])

    # Usage logs store only metadata, never prompt/response bodies.
    db = ai_env.raw_db()
    logs = db.execute("SELECT * FROM ai_usage_logs").fetchall()
    assert len(logs) == len(calls)
    for log in logs:
        assert log["status"] == "ok"
        row_text = json.dumps(dict(log), ensure_ascii=False)
        for secret in ("DIARY_PRIVATE_PART", "REVIEW_ALICE_PRIVATE", "PLAN_TITLE_SHARED", "PSST"):
            assert secret not in row_text
    db.close()
    # The original env fixture is separate; nothing here leaked into it.
    assert env is not ai_env


def test_ai_unavailable_and_timeout_never_break_core_features(env, couple):
    a, b = couple["a"], couple["b"]
    status = a.get("/api/ai/status").json()
    assert status["configured"] is False
    r = _chat(a)
    assert r.status_code == 503
    assert "AI" in r.json()["detail"]
    r = a.post("/api/ai/recommend", json={"note": ""})
    assert r.status_code == 503
    # Core features remain fully usable without any AI configuration.
    assert a.get("/api/home").status_code == 200
    assert len(a.get("/api/lessons").json()["items"]) == 32
    assert len(a.get("/api/creatives").json()["items"]) == 100
    assert a.get("/api/matches").status_code == 200
    plan = create_plan(a, couple["alice"]["id"], couple["bob"]["id"])
    assert ready_plan(a, b, plan["id"])["state"] == "ready"
    assert a.get("/api/timeline").status_code == 200
    # Candidate generation is also cleanly unavailable.
    r = a.post("/api/admin/candidates/generate", json={"kind": "lesson", "instructions": "", "count": 2})
    assert r.status_code == 503

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("mock timeout", request=request)

    t_env, t_calls = make_ai_env(timeout_handler)
    tc = setup_couple(t_env)
    r = _chat(tc["a"])
    assert r.status_code == 504
    assert "超时" in r.json()["detail"] and "5 秒" in r.json()["detail"]
    # After an AI timeout the rest of the app keeps working.
    assert tc["a"].get("/api/home").status_code == 200
    assert tc["a"].get("/api/lessons").status_code == 200
    db = t_env.raw_db()
    log = db.execute("SELECT * FROM ai_usage_logs ORDER BY id DESC LIMIT 1").fetchone()
    assert log["status"] == "error" and log["kind"] == "chat"
    db.close()

    # An upstream HTTP error is reported as a clean 503, not a server crash.
    err_env, _ = make_ai_env(lambda request: httpx.Response(500, json={"error": "upstream down"}))
    ec = setup_couple(err_env)
    r = _chat(ec["a"])
    assert r.status_code == 503 and "AI" in r.json()["detail"]
    # An invalid response body is reported as 502.
    bad_env, _ = make_ai_env(lambda request: httpx.Response(200, json={"unexpected": True}))
    bc = setup_couple(bad_env)
    r = _chat(bc["a"])
    assert r.status_code == 502


def test_assistant_reasoning_and_json_mode_fallback():
    def handler(request):
        body = json.loads(request.content)
        assert body["max_tokens"] in (8192, 16384)
        if "response_format" in body:
            assert body["response_format"] == {"type": "json_object"}
            return httpx.Response(400, json={"error": "unsupported response_format"})
        if "计划草案助手" in body["messages"][0]["content"]:
            return ai_text_response('<think>[推理]</think>{"title":"一起散步"}')
        return ai_text_response("<think>内部推理</think>先一起讨论。")

    env, calls = make_ai_env(handler)
    client = setup_couple(env)["a"]
    assert _chat(client).json()["reply"] == "先一起讨论。"
    assert client.post("/api/ai/summary", json={}).json()["reply"] == "先一起讨论。"
    assert client.post("/api/ai/recommend", json={}).json()["reply"] == "先一起讨论。"
    assert client.post("/api/ai/plan-draft", json={}).json()["draft"]["title"] == "一起散步"
    assert len(calls) == 5


def test_assistant_rejects_truncated_and_reasoning_only_output():
    replies = iter([("length", None), ("length", '{"title":"未完成'), ("stop", "")])

    def handler(request):
        reason, content = next(replies)
        message = {"content": content, "reasoning_content": "PRIVATE_REASONING"}
        return httpx.Response(200, json={"choices": [{"finish_reason": reason, "message": message}]})

    env, calls = make_ai_env(handler, ai_max_tokens=512)
    client = setup_couple(env)["a"]
    for path, expected in [("recommend", "512"), ("plan-draft", "512"), ("recommend", "没有最终回答")]:
        response = client.post("/api/ai/" + path, json={})
        assert response.status_code == 502 and expected in response.json()["detail"]
        assert "PRIVATE_REASONING" not in response.text
        assert calls[-1]["body"]["max_tokens"] == 512
    assert len(calls) == 3


def test_plan_draft_is_only_a_draft_and_filters_invalid_activities():
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        text = "\n".join(m["content"] for m in payload["messages"])
        if "计划草案助手" in text:
            draft = {
                "title": "月光下的轻触",
                "description": "先喝茶聊天，再尝试低强度感官游戏。",
                "boundaries": ["红灯立即停止", "不触碰颈部", "不进行任何呼吸限制"],
                "checklist": ["温水", "毛毯", "确认安全词"],
                "activities": [{"creative_id": "c001"}, {"creative_id": "c999-fake"}, {"creative_id": "c041"}],
                "note": "只是一份建议，请一起商量。",
            }
            return ai_text_response(json.dumps(draft, ensure_ascii=False))
        return ai_text_response("默认回复")

    env, calls = make_ai_env(handler)
    c = setup_couple(env)
    a, b = c["a"], c["b"]
    # Private diary must not be included in the plan draft request (no consent enabled).
    a.post("/api/diary", json={"title": "PRIVATE_DRAFT_TITLE", "content": "PRIVATE_DRAFT_SECRET"})
    r = a.post("/api/ai/plan-draft", json={"topic_id": "t001", "wishes": "想轻松一点"})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["ai_generated"] is True
    draft = data["draft"]
    assert draft["title"] == "月光下的轻触"
    assert draft["boundaries"] == ["红灯立即停止", "不触碰颈部", "不进行任何呼吸限制"]
    assert draft["activities"] == []
    assert "草案" in data["disclaimer"] and "双方分别确认" in data["disclaimer"]
    assert data["used_categories"] == []
    text = _messages_text(calls[-1])
    assert "PRIVATE_DRAFT_SECRET" not in text
    assert "c001" not in text
    assert "一起认识 BDSM" in text  # topic chosen explicitly by the user is public library data
    # Merely generating a draft creates no plan and confirms nothing.
    assert a.get("/api/plans").json()["items"] == []
    assert b.get("/api/plans").json()["items"] == []
    assert a.get(f"/api/plans/whatever").status_code == 404


def test_plan_draft_accepts_prose_and_singleton_but_rejects_activity_list():
    replies = iter([
        '以下是草案：{"title":"散步","boundaries":["随时暂停"]} 请确认。',
        '[{"title":"散步","boundaries":["随时暂停"]}]',
        '[{"creative_id":"c001"}]',
    ])
    env, _ = make_ai_env(lambda _: ai_text_response(next(replies)))
    client = setup_couple(env)["a"]
    for _ in range(2):
        draft = client.post("/api/ai/plan-draft", json={}).json()["draft"]
        assert draft["title"] == "散步" and draft["boundaries"] == ["随时暂停"]
    assert client.post("/api/ai/plan-draft", json={}).status_code == 502


def test_draft_filters_by_consent_topic_and_current_matches():
    def handler(request):
        if "change during request" in request.content.decode():
            assert b.put("/api/preferences/t006", json={"choice": "refuse"}).is_success
        return ai_text_response(json.dumps({"activities": [{"creative_id": cid} for cid in ("c001", "c005", "c041", [])]}))

    env, calls = make_ai_env(handler)
    c = setup_couple(env)
    a, b = c["a"], c["b"]
    for client in (a, b):
        for topic in ("t001", "t005", "t043"):
            assert client.put(f"/api/preferences/{topic}", json={"choice": "interested"}).is_success
    _set_consent(a, "common_interests")

    def ids(topic=None, wishes=""):
        result = a.post("/api/ai/plan-draft", json={"topic_id": topic, "wishes": wishes}).json()
        return [act["creative_id"] for act in result["draft"]["activities"]]

    assert ids() == [] and "c001" not in _messages_text(calls[-1])
    _set_consent(b, "common_interests")
    assert ids("t001") == ["c001"]
    assert ids() == ["c001", "c005", "c041"]
    assert b.put("/api/preferences/t005", json={"choice": "refuse"}).is_success
    assert b.put("/api/preferences/t043", json={"choice": "curious"}).is_success
    assert ids() == ["c001"]
    assert "c005" not in _messages_text(calls[-1]) and "c041" not in _messages_text(calls[-1])
    # c001 also links to t006. A second tag must not bypass a refusal.
    assert ids(wishes="change during request") == []
    assert "c001" in _messages_text(calls[-1])
    assert ids() == []


def test_ai_candidates_require_manual_approval_and_safety_source_verification():
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        text = "\n".join(m["content"] for m in payload["messages"])
        if "候选稿" in text:
            candidates = [
                {
                    "title": "AI 候选：安全地表达拒绝",
                    "category": "信任与沟通",
                    "summary": "练习温和而清楚地拒绝。",
                    "content": "这是一段 AI 生成的候选课程正文。" * 10,
                    "discussion_prompt": "你最想练习拒绝哪一件小事？",
                    "safety_note": "永远尊重对方的停止信号。",
                    "is_safety": True,
                    "level": 1,
                    "duration_min": 6,
                    "sources": [{"title": "AI 编造的来源", "url": "https://fake.example/x"}],
                },
                {
                    "title": "AI 候选：一起整理歌单",
                    "category": "氛围与仪式感",
                    "summary": "用音乐营造氛围。",
                    "content": "这是一段非安全类的 AI 候选正文。" * 10,
                    "discussion_prompt": "你们想放哪三首歌？",
                    "safety_note": "",
                    "is_safety": False,
                    "level": 1,
                    "duration_min": 4,
                    "sources": [],
                },
            ]
            return ai_text_response("```json\n" + json.dumps(candidates, ensure_ascii=False) + "\n```")
        return ai_text_response("默认回复")

    env, calls = make_ai_env(handler)
    c = setup_couple(env)
    a, b = c["a"], c["b"]
    admin_id = c["alice"]["id"]
    # Add private data to make sure candidate generation never includes it.
    a.post("/api/diary", json={"title": "CANDIDATE_PRIVATE", "content": "CANDIDATE_SECRET_不要发送"})
    before = a.get("/api/lessons").json()["items"]
    assert len(before) == 32
    # Only admins may manage content.
    assert b.post("/api/admin/candidates/generate", json={"kind": "lesson", "instructions": "写两节", "count": 2}).status_code == 403
    assert b.get("/api/admin/candidates").status_code == 403
    r = a.post("/api/admin/candidates/generate", json={"kind": "lesson", "instructions": "写两节安全与氛围课程", "count": 2})
    assert r.status_code == 200, r.text
    data = r.json()
    assert len(data["ids"]) == 2 and all(item["status"] == "pending" for item in data["items"])
    # Candidates are not part of the official library yet.
    assert len(a.get("/api/lessons").json()["items"]) == 32
    assert all("AI 候选" not in lesson["title"] for lesson in a.get("/api/lessons").json()["items"])
    # The provider request contains only the admin instruction and public titles, never private data.
    request_text = _messages_text(calls[-1])
    assert "CANDIDATE_SECRET_不要发送" not in request_text and "CANDIDATE_PRIVATE" not in request_text
    assert "写两节安全与氛围课程" in request_text

    first_id, second_id = data["ids"]
    pending = a.get("/api/admin/candidates?status=pending").json()["items"]
    assert len(pending) == 2
    first = next(item for item in pending if item["id"] == first_id)
    # AI-supplied citations are deliberately discarded.
    assert first["payload"]["sources"] == []
    assert first["payload"]["safety_reviewed"] is False

    # Admin edits the candidate before approval.
    edited_payload = dict(first["payload"])
    edited_payload["title"] = "经管理者改写：安全地表达拒绝"
    r = a.put(f"/api/admin/candidates/{first_id}", json={"payload": edited_payload})
    assert r.status_code == 200 and r.json()["payload"]["title"] == "经管理者改写：安全地表达拒绝"
    # Safety lesson cannot be approved without manual source verification + sources.
    r = a.put("/api/admin/candidates/999999", json={"payload": {}})
    assert r.status_code == 404
    r = a.post(f"/api/admin/candidates/{first_id}/approve", json={"payload": {**edited_payload, "safety_reviewed": False}})
    assert r.status_code == 422 and "来源" in r.json()["detail"]
    r = a.post(
        f"/api/admin/candidates/{first_id}/approve",
        json={"payload": {**edited_payload, "is_safety": True, "safety_reviewed": True, "sources": []}},
    )
    assert r.status_code == 422
    # With verified sources it can be approved and then appears in the public library.
    verified = {
        **edited_payload,
        "is_safety": True,
        "safety_reviewed": True,
        "sources": [{"title": "CDC · Sexually Transmitted Infections", "url": "https://www.cdc.gov/sti/"}],
    }
    r = a.post(f"/api/admin/candidates/{first_id}/approve", json={"payload": verified, "note": "已人工核对来源"})
    assert r.status_code == 200, r.text
    approved = r.json()["item"]
    assert approved["title"] == "经管理者改写：安全地表达拒绝"
    assert approved["ai_assisted"] is True and approved["is_builtin"] is False
    assert approved["is_safety"] is True and approved["safety_reviewed"] is True
    assert approved["reviewed_by"] == "小月"
    assert approved["sources"][0]["url"] == "https://www.cdc.gov/sti/"
    assert approved["is_published"] is True
    public = a.get("/api/lessons").json()["items"]
    assert len(public) == 33
    ai_lesson = next(item for item in public if item["id"] == approved["id"])
    assert ai_lesson["ai_assisted"] is True  # AI-assisted content is clearly labelled in the library
    # Re-approval and editing after review are refused.
    assert a.post(f"/api/admin/candidates/{first_id}/approve", json={}).status_code == 409
    assert a.put(f"/api/admin/candidates/{first_id}", json={"payload": {"title": "x"}}).status_code == 409
    # Reject the second candidate: still not in the official library.
    r = a.post(f"/api/admin/candidates/{second_id}/reject", json={"note": "暂不收录"})
    assert r.status_code == 200 and r.json()["candidate"]["status"] == "rejected"
    assert len(a.get("/api/lessons").json()["items"]) == 33
    assert a.post(f"/api/admin/candidates/{second_id}/approve", json={}).status_code == 409
    pending_id = a.post("/api/admin/candidates/generate", json={"kind": "lesson", "count": 1}).json()["ids"][0]
    for cid in (first_id, second_id, pending_id):
        url = f"/api/admin/candidates/{cid}"
        assert b.delete(url).status_code == 403
        assert a.delete(url).is_success
        assert a.delete(url).status_code == 404
    assert a.get("/api/lessons/" + approved["id"]).is_success
    assert a.get("/api/admin/overview").json()["pending_candidates"] == 0
    # Admin can still explicitly create safety content only when reviewed with sources.
    bad = a.post(
        "/api/admin/content/lessons",
        json={"title": "未核验安全课", "category": "安全教育", "content": "内容", "is_safety": True, "is_published": True},
    )
    assert bad.status_code == 422
    good = a.post(
        "/api/admin/content/lessons",
        json={
            "title": "人工新增安全课", "category": "安全教育", "content": "内容" * 30,
            "is_safety": True, "safety_reviewed": True, "is_published": True,
            "sources": [{"title": "WHO", "url": "https://www.who.int/health-topics/sexual-health"}],
        },
    )
    assert good.status_code == 200, good.text
    assert good.json()["reviewed_by"] == "小月"
    # Hidden draft safety content may be saved unreviewed, but publishing is blocked.
    draft = a.post(
        "/api/admin/content/lessons",
        json={"title": "待核验安全草稿", "category": "安全教育", "content": "内容" * 30, "is_safety": True, "is_published": False},
    )
    assert draft.status_code == 200
    assert a.patch(f"/api/admin/content/lessons/{draft.json()['id']}/visibility", json={"is_published": True}).status_code == 409


def test_chat_sends_one_system_message_and_retries_reasoning_model_400():
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if "max_tokens" in body:
            return httpx.Response(
                400,
                json={"error": {"message": "Unsupported parameter: 'max_tokens' is not supported with this model. Use 'max_completion_tokens' instead."}},
            )
        return ai_text_response("兼容重试成功")

    ai_env, calls = make_ai_env(handler)
    c = setup_couple(ai_env)
    r = _chat(c["a"])
    assert r.status_code == 200, r.text
    assert r.json()["reply"] == "兼容重试成功"
    assert len(calls) == 2
    first, second = calls[0]["body"], calls[1]["body"]
    assert "max_tokens" in first
    assert "max_completion_tokens" in second and "max_tokens" not in second
    assert "temperature" not in second
    systems = [m for m in first["messages"] if m["role"] == "system"]
    assert len(systems) == 1
    from app import ai as ai_module
    assert ai_module.SYSTEM_GUARDRAILS in systems[0]["content"]
    assert "<授权摘要>" in systems[0]["content"]


def test_upstream_400_detail_is_surfaced_in_error():
    ai_env, calls = make_ai_env(
        lambda request: httpx.Response(400, json={"error": {"message": "model 'foo' does not exist"}})
    )
    c = setup_couple(ai_env)
    r = _chat(c["a"])
    assert r.status_code == 503
    detail = r.json()["detail"]
    assert "HTTP 400" in detail and "does not exist" in detail
    assert len(calls) == 1  # unrelated 400s are not retried


def test_daily_assistant_quota(monkeypatch):
    from datetime import datetime, timezone
    from app import utc

    env, calls = make_ai_env(lambda _: ai_text_response("ok"))
    pair = setup_couple(env)
    a, b = pair["a"], pair["b"]
    path = "/api/admin/ai-quotas"
    target = f"{path}/{pair['bob']['id']}"
    assert b.get(path).status_code == 403
    assert b.put(target, json={"daily_limit": 99}).status_code == 403
    assert a.put(target, json={"daily_limit": -1}).status_code == 422
    assert b.get("/api/ai/status").json()["quota"]["remaining"] == 10
    # Only patch the quota clock, leaving session expiry unchanged.
    from app import ai_quota
    clock = datetime(2026, 1, 1, 15, 59, 59, tzinfo=timezone.utc)
    monkeypatch.setattr(ai_quota, "local_now", lambda tz: clock.astimezone(utc.ZoneInfo(tz)))
    assert a.put(target, json={"daily_limit": 1}).is_success
    assert _chat(b, " ").status_code == 422
    assert _chat(b).is_success
    assert _chat(b).status_code == 429
    assert b.post("/api/ai/recommend", json={}).status_code == 429
    assert len(calls) == 1
    assert _chat(a).is_success
    assert a.put(target, json={"daily_limit": 2}).json()["used"] == 1
    assert b.get("/api/ai/status").json()["quota"]["remaining"] == 1
    clock = clock.replace(hour=16, minute=0, second=0)
    assert b.get("/api/ai/status").json()["quota"]["remaining"] == 2
    assert _chat(b).is_success
    assert a.put(target, json={"daily_limit": 0}).is_success
    assert _chat(b).status_code == 429


def test_concurrent_assistant_quota():
    from concurrent.futures import ThreadPoolExecutor

    env, calls = make_ai_env(lambda _: ai_text_response("ok"))
    a = setup_couple(env)["a"]
    with ThreadPoolExecutor(max_workers=6) as pool:
        statuses = list(pool.map(lambda _: _chat(a).status_code, range(14)))
    assert statuses.count(200) == len(calls) == 10
    assert statuses.count(429) == 4


def test_default_limit_and_individual_override():
    env, calls = make_ai_env(lambda _: ai_text_response("ok"))
    pair = setup_couple(env)
    a, b = pair["a"], pair["b"]
    path = "/api/admin/ai-quotas"
    target = f"{path}/{pair['bob']['id']}"
    default = path + "/default"
    assert a.get(path).json()["default_limit"] == 10
    assert b.put(default, json={"daily_limit": 5}).status_code == 403
    assert b.delete(target).status_code == 403
    assert a.put(default, json={"daily_limit": -1}).status_code == 422
    assert a.put(default, json={"daily_limit": 0}).is_success
    assert _chat(a).status_code == _chat(b).status_code == 429
    assert not calls
    assert a.put(default, json={"daily_limit": 2}).is_success
    assert _chat(a).is_success
    assert a.put(target, json={"daily_limit": 2}).json()["is_custom"]
    assert a.put(default, json={"daily_limit": 1}).is_success
    assert _chat(a).status_code == 429
    assert _chat(b).is_success
    assert b.get("/api/ai/status").json()["quota"]["remaining"] == 1
    reset = a.delete(target).json()
    assert not reset["is_custom"] and reset["used"] == reset["daily_limit"] == 1
    assert _chat(b).status_code == 429
    assert a.put(default, json={"daily_limit": 3}).is_success
    assert b.get("/api/ai/status").json()["quota"]["remaining"] == 2


def test_candidate_task_budgets_and_counts():
    import re

    def handler(request):
        body = json.loads(request.content)
        prompt = body["messages"][-1]["content"]
        n, kind = re.search(r"请生成 (\d+) 条原创的中文「(\w+)」", prompt).groups()
        assert body["max_tokens"] == int(n) * dict(lesson=6000, creative=3200, topic=1500, template=3200)[kind]
        items = []
        for i in range(int(n)):
            title = f"测试-{kind}-{n}-{i}"
            items.append(dict(title=title, name=title, category="测试", content="课程正文",
                              description="描述", topic_ids=["t001"], intro="简介",
                              items=[dict(type="text", key="test", label="测试")]))
        return ai_text_response(json.dumps(items))

    env, calls = make_ai_env(handler)
    client = setup_couple(env)["a"]
    for kind in ("lesson", "creative", "topic", "template"):
        for count in (1, 3, 5):
            r = client.post("/api/admin/candidates/generate", json=dict(kind=kind, count=count))
            assert r.is_success, r.text
            assert len(r.json()["ids"]) == count
    assert len(calls) == 12


def test_candidate_recovery_and_partial_progress():
    def lessons(*names):
        return ai_text_response(json.dumps([
            dict(title=t, category="信任与沟通", content="测试正文") for t in names]))

    replies = iter([
        httpx.Response(200, json={"choices": [{"finish_reason": "length"}]}),
        lessons("A", "B"), lessons("A", "C"), lessons("D"), lessons("E"),
        lessons("F", "G"), httpx.Response(401),
    ])
    env, calls = make_ai_env(lambda request: next(replies), ai_max_tokens=24000)
    pair = setup_couple(env)
    client = pair["a"]
    url = "/api/admin/candidates/generate"
    batch = "a" * 32
    r = client.post(url, json=dict(kind="lesson", count=5, batch=batch))
    assert r.is_success, r.text
    assert [i["payload"]["title"] for i in r.json()["items"]] == list("ABCDE")
    assert all(c["body"]["max_tokens"] <= 24000 for c in calls)
    progress = "/api/admin/candidates/progress/" + batch
    assert client.get(progress).json()["completed"] == 5
    assert pair["b"].get(progress).status_code == 403
    r = client.post(url, json=dict(kind="lesson", count=5))
    assert [i["payload"]["title"] for i in r.json()["items"]] == ["F", "G"]
    assert len(calls) == 7


def test_chat_context_reduction_and_rate_limit():
    replies = iter([
        httpx.Response(429, headers={"Retry-After": "0"}),
        httpx.Response(400, json={"error": {"message": "maximum context length"}}),
        ai_text_response("成功"),
    ])
    env, calls = make_ai_env(lambda request: next(replies), ai_context_window=32000)
    client = setup_couple(env)["a"]
    r = client.post("/api/ai/chat", json=dict(message="当前问题", prior_questions=["之前问题"]))
    assert r.is_success, r.text
    assert "之前问题" in _messages_text(calls[0])
    assert "之前问题" not in _messages_text(calls[-1])
    assert "当前问题" in _messages_text(calls[-1])
    assert "知情同意" in _messages_text(calls[-1])


def test_long_chat_and_gateway_output_limit():
    def handler(request):
        body = json.loads(request.content)
        if body["max_tokens"] > 4096:
            return httpx.Response(400, json={"error": "max_tokens must be less than 4097"})
        return ai_text_response("成功")

    env, calls = make_ai_env(handler)
    client = setup_couple(env)["a"]
    message = "问题" * 3000
    r = client.post("/api/ai/chat", json={"message": message})
    assert r.is_success, r.text
    assert [call["body"]["max_tokens"] for call in calls] == [16384, 4096]
    assert calls[-1]["body"]["messages"][-1]["content"] == message
    r = client.post("/api/ai/chat", json={"message": "长" * 45000})
    assert r.status_code == 422 and len(calls) == 2
