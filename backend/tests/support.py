from __future__ import annotations

import json
import uuid
from pathlib import Path

import httpx
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

ROOT = Path(__file__).resolve().parents[2]
TESTDATA = ROOT / ".testdata"
TESTDATA.mkdir(parents=True, exist_ok=True)

ALICE_PASSWORD = "alicepass123"
BOB_PASSWORD = "bobpass12345"


class Env:
    """An isolated app instance on disk. Avoids tempfile.mkdtemp, which is blocked by the local sandbox."""

    def __init__(self, name: str = "env", **overrides):
        base = TESTDATA / f"{name}-{uuid.uuid4().hex[:8]}"
        base.mkdir(parents=True, exist_ok=True)
        self.base = base
        self.encryption_key = overrides.pop("encryption_key", Fernet.generate_key().decode())
        self.backup_key = overrides.pop("backup_key", Fernet.generate_key().decode())
        defaults = dict(
            data_dir=base,
            db_path=base / "between.sqlite3",
            encryption_key=self.encryption_key,
            static_dir=base / "static",
            backup_key=self.backup_key,
            ai_base_url="",
            ai_api_key="",
            ai_model="",
            ai_timeout=5.0,
            login_max_failures=5,
            login_lock_seconds=300,
        )
        defaults.update(overrides)
        self.settings = Settings(**defaults)
        self.app = create_app(self.settings)

    def client(self) -> TestClient:
        return TestClient(self.app)

    def raw_db(self):
        import sqlite3

        conn = sqlite3.connect(str(self.settings.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def new_app(self, **overrides):
        settings = self.settings
        kwargs = dict(
            data_dir=settings.data_dir,
            db_path=settings.db_path,
            encryption_key=settings.encryption_key,
            static_dir=settings.static_dir,
            backup_key=settings.backup_key,
            ai_base_url=settings.ai_base_url,
            ai_api_key=settings.ai_api_key,
            ai_model=settings.ai_model,
            ai_timeout=settings.ai_timeout,
            ai_transport=settings.ai_transport,
            wechat_app_id=settings.wechat_app_id,
            wechat_app_secret=settings.wechat_app_secret,
            wechat_template_id=settings.wechat_template_id,
            wechat_redirect_uri=settings.wechat_redirect_uri,
            public_base_url=settings.public_base_url,
            wechat_timeout=settings.wechat_timeout,
            wechat_transport=settings.wechat_transport,
            notification_worker_enabled=settings.notification_worker_enabled,
            notification_poll_seconds=settings.notification_poll_seconds,
        )
        kwargs.update(overrides)
        app = create_app(Settings(**kwargs))
        return TestClient(app)


def setup_couple(env: Env, alice_name: str = "小月", bob_name: str = "阿川") -> dict:
    a = env.client()
    r = a.post("/api/auth/setup", json={"username": "alice", "password": ALICE_PASSWORD, "display_name": alice_name})
    assert r.status_code == 200, r.text
    alice = r.json()["user"]
    code = r.json()["space"]["invite_code"]
    b = env.client()
    r = b.post(
        "/api/auth/join",
        json={"username": "bob", "password": BOB_PASSWORD, "display_name": bob_name, "invite_code": code},
    )
    assert r.status_code == 200, r.text
    bob = r.json()["user"]
    return {"a": a, "b": b, "alice": alice, "bob": bob, "invite": code}


def create_plan(client: TestClient, alice_id: int, bob_id: int, **overrides) -> dict:
    body = {
        "title": "周六的温柔探索",
        "description": "一起放慢节奏，先聊天再尝试一点新东西。",
        "topic_id": "t001",
        "scheduled_at": "2030-01-05T12:00:00Z",
        "activities": [{"creative_id": "c036", "title": ""}],
        "boundaries": "红灯即停；不触碰颈部；任何不适立即结束。",
        "checklist": ["准备温水", "放好毛毯", "确认安全词"],
        "roles": {str(alice_id): "lead", str(bob_id): "follow"},
    }
    body.update(overrides)
    r = client.post("/api/plans", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def confirm(client: TestClient, plan_id: str, round_no: int) -> dict:
    version = client.get(f"/api/plans/{plan_id}").json()["version"]
    r = client.post(f"/api/plans/{plan_id}/confirmations", json={"round": round_no, "version": version})
    assert r.status_code == 200, r.text
    return r.json()


def agree_plan(a: TestClient, b: TestClient, plan_id: str) -> dict:
    confirm(a, plan_id, 1)
    return confirm(b, plan_id, 1)


def ready_plan(a: TestClient, b: TestClient, plan_id: str) -> dict:
    agree_plan(a, b, plan_id)
    confirm(a, plan_id, 2)
    return confirm(b, plan_id, 2)


def start_plan(a: TestClient, b: TestClient, plan_id: str) -> dict:
    ready_plan(a, b, plan_id)
    r = a.post(f"/api/plans/{plan_id}/start")
    assert r.status_code == 200, r.text
    return r.json()


def ended_plan(a: TestClient, b: TestClient, alice_id: int, bob_id: int, **overrides) -> dict:
    plan = create_plan(a, alice_id, bob_id, **overrides)
    start_plan(a, b, plan["id"])
    r = b.post(f"/api/plans/{plan['id']}/end")
    assert r.status_code == 200, r.text
    return r.json()


def make_review_fields(template_items: list[dict], values: dict, shared_keys: list[str]) -> list[dict]:
    fields = []
    for item in template_items:
        value = values.get(item["key"])
        if value is None:
            value = 3 if item["type"] == "scale" else ""
        fields.append({"key": item["key"], "value": value, "shared": item["key"] in shared_keys})
    return fields


def submit_review(
    client: TestClient,
    plan_id: str,
    values: dict,
    shared_keys: list[str],
    template_id: str = "R01",
    template_items: list[dict] | None = None,
) -> dict:
    if template_items is None:
        template_items = client.get("/api/review-templates").json()["items"]
        template_items = next(t["items"] for t in template_items if t["id"] == template_id)
    fields = make_review_fields(template_items, values, shared_keys)
    r = client.put(f"/api/plans/{plan_id}/reviews", json={"template_id": template_id, "fields": fields})
    assert r.status_code == 200, r.text
    r = client.post(f"/api/plans/{plan_id}/reviews/submit")
    assert r.status_code == 200, r.text
    return r.json()


def make_ai_env(handler, **overrides) -> tuple[Env, list[dict]]:
    calls: list[dict] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        calls.append(
            {
                "url": str(request.url),
                "headers": dict(request.headers),
                "body": json.loads(request.content.decode("utf-8")),
            }
        )
        return handler(request)

    transport = httpx.MockTransport(wrapped)
    env = Env(
        "ai",
        ai_base_url="https://mock-llm.example/v1",
        ai_api_key="test-api-key",
        ai_model="mock-model",
        ai_transport=transport,
        **overrides,
    )
    return env, calls


def ai_text_response(text: str) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": text}}]})
