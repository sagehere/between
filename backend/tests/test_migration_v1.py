from __future__ import annotations

import sqlite3
import uuid

from fastapi.testclient import TestClient

from app.config import Settings
from app.db import SCHEMA_VERSION
from app.crypto import Cipher
from app.main import create_app
from app.migrations import migrate
from app.security import hash_password

from support import TESTDATA


OLD = """
CREATE TABLE spaces (
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL DEFAULT '我们的小空间',
  invite_code TEXT, created_at TEXT NOT NULL
);
CREATE TABLE users (
  id INTEGER PRIMARY KEY AUTOINCREMENT, space_id INTEGER NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
  username TEXT NOT NULL UNIQUE COLLATE NOCASE, display_name TEXT NOT NULL, password_hash TEXT NOT NULL,
  is_admin INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL
);
CREATE TABLE preferences (
  user_id INTEGER NOT NULL, topic_id TEXT NOT NULL, choice_enc TEXT NOT NULL, updated_at TEXT NOT NULL,
  PRIMARY KEY (user_id, topic_id)
);
CREATE TABLE preference_history (
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, topic_id TEXT NOT NULL,
  choice_enc TEXT NOT NULL, changed_at TEXT NOT NULL
);
CREATE TABLE revisit_marks (
  user_id INTEGER NOT NULL, topic_id TEXT NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY (user_id, topic_id)
);
CREATE TABLE ai_consents (
  user_id INTEGER NOT NULL, category TEXT NOT NULL, allowed INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL, PRIMARY KEY (user_id, category)
);
CREATE TABLE plans (
  id TEXT PRIMARY KEY, space_id INTEGER NOT NULL, title_enc TEXT NOT NULL, description_enc TEXT NOT NULL,
  boundaries_enc TEXT NOT NULL, checklist_enc TEXT NOT NULL, activities_enc TEXT NOT NULL, topic_id TEXT,
  scheduled_at TEXT, version INTEGER NOT NULL DEFAULT 1, lifecycle TEXT NOT NULL DEFAULT 'active',
  started_at TEXT, ended_at TEXT, paused_at TEXT, paused_by INTEGER, cancelled_at TEXT, cancelled_by INTEGER,
  created_by INTEGER NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE plan_roles (
  plan_id TEXT NOT NULL, user_id INTEGER NOT NULL, role TEXT NOT NULL, PRIMARY KEY (plan_id, user_id)
);
"""


def test_v1_database_migrates_and_still_logs_in(tmp_path):
    key = "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="
    path = tmp_path / "legacy.sqlite3"
    raw = sqlite3.connect(str(path))
    raw.executescript(OLD)
    now = "2025-02-01T10:00:00Z"
    raw.execute("INSERT INTO spaces(id,name,invite_code,created_at) VALUES (1,'旧空间','MOON-OLD1-OLD2',?)", (now,))
    for uid, username in ((1, "alice"), (2, "bob")):
        raw.execute(
            "INSERT INTO users(id,space_id,username,display_name,password_hash,is_admin,created_at) VALUES (?,1,?,?,?,?,?)",
            (uid, username, username.title(), hash_password("legacyPass123"), 1 if uid == 1 else 0, now),
        )
    cipher = Cipher(key)
    raw.execute(
        "INSERT INTO preferences(user_id,topic_id,choice_enc,updated_at) VALUES (1,'t001',?,?)",
        (cipher.encrypt_text("interested"), now),
    )
    raw.execute(
        "INSERT INTO preference_history(user_id,topic_id,choice_enc,changed_at) VALUES (1,'t001',?,?)",
        (cipher.encrypt_text("interested"), now),
    )
    raw.execute(
        "INSERT INTO ai_consents(user_id,category,allowed,updated_at) VALUES (1,'common_interests',1,?)",
        (now,),
    )
    plan_id = "p_legacy" + uuid.uuid4().hex[:6]
    raw.execute(
        "INSERT INTO plans(id,space_id,title_enc,description_enc,boundaries_enc,checklist_enc,activities_enc,version,lifecycle,created_by,created_at,updated_at) "
        "VALUES (?,1,?,?,?,?,?,1,'active',1,?,?)",
        (
            plan_id, cipher.encrypt_text("旧计划"), cipher.encrypt_text("说明"), cipher.encrypt_text("边界"),
            cipher.encrypt_json([]), cipher.encrypt_json([]), now, now,
        ),
    )
    raw.execute("INSERT INTO plan_roles(plan_id,user_id,role) VALUES (?,1,'lead')", (plan_id,))
    raw.execute("INSERT INTO plan_roles(plan_id,user_id,role) VALUES (?,2,'follow')", (plan_id,))
    raw.commit()
    raw.close()

    migrate(path)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    assert conn.execute("SELECT value FROM schema_meta WHERE key='schema_version'").fetchone()[0] == str(SCHEMA_VERSION)
    assert "space_id" not in [r["name"] for r in conn.execute("PRAGMA table_info(users)")]
    assert conn.execute("SELECT COUNT(*) FROM space_memberships").fetchone()[0] == 2
    assert conn.execute("SELECT COUNT(*) FROM plan_participants WHERE plan_id=?", (plan_id,)).fetchone()[0] == 2
    pref = conn.execute("SELECT space_id,choice_enc FROM preferences").fetchone()
    assert pref["space_id"] == 1 and cipher.decrypt_text(pref["choice_enc"]) == "interested"
    assert conn.execute("SELECT COUNT(*) FROM ai_consents WHERE space_id=1").fetchone()[0] == 1
    invite = conn.execute("SELECT * FROM space_invitations").fetchone()
    assert invite is not None and invite["max_uses"] == 1
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    conn.close()

    settings = Settings(
        data_dir=tmp_path,
        db_path=path,
        encryption_key=key,
        static_dir=tmp_path / "static",
        backup_key="unused",
    )
    client = TestClient(create_app(settings))
    login = client.post("/api/auth/login", json={"username": "alice", "password": "legacyPass123"})
    assert login.status_code == 200, login.text
    assert client.get("/api/preferences/me").json()["items"][0]["choice"] == "interested"
    assert client.get(f"/api/plans/{plan_id}").status_code == 200


def test_v4_push_tables_upgrade_without_replaying_old_jobs(env):
    from support import setup_couple
    setup_couple(env)
    db = env.raw_db()
    db.executescript("""
        UPDATE schema_meta SET value='4' WHERE key='schema_version';
        DROP TABLE user_push_preferences;
        CREATE TABLE user_push_preferences(space_id INTEGER, user_id INTEGER, category TEXT);
        ALTER TABLE notification_outbox DROP COLUMN channel;
        INSERT INTO notification_outbox(dedupe_key, space_id, user_id, event_type, category,
            title_enc, next_attempt_at, created_at) VALUES ('old',1,1,'plan_created','plan_action','old','','');
    """)
    db.close()
    migrate(env.settings.db_path)
    migrate(env.settings.db_path)
    db = env.raw_db()
    assert tuple(db.execute("SELECT status,title_enc FROM notification_outbox").fetchone()) == ("cancelled", "")
    assert "channel" in [r[1] for r in db.execute("PRAGMA table_info(user_push_preferences)")]
    db.close()


def test_v6_preserves_subscriptions_without_enabling_body(env):
    from support import setup_couple
    setup_couple(env)
    db = env.raw_db()
    db.executescript("""
        UPDATE schema_meta SET value='6' WHERE key='schema_version';
        DROP TABLE inbox;
        ALTER TABLE notification_outbox DROP COLUMN comment_id;
        ALTER TABLE notification_outbox DROP COLUMN detail;
        ALTER TABLE space_push_policies DROP COLUMN detail;
        ALTER TABLE user_push_preferences DROP COLUMN detail;
        ALTER TABLE lessons DROP COLUMN deleted_at;
        INSERT INTO user_push_preferences(channel,space_id,user_id,category,enabled,include_title,updated_at)
        VALUES ('telegram',1,1,'plan_action',1,1,'');
    """)
    db.close()
    migrate(env.settings.db_path)
    migrate(env.settings.db_path)
    db = env.raw_db()
    assert tuple(db.execute("SELECT enabled,include_title,detail FROM user_push_preferences").fetchone()) == (1,1,0)
    assert db.execute("SELECT count(*) FROM inbox").fetchone()[0] == 0
    assert db.execute("SELECT count(*) FROM lessons WHERE deleted_at IS NULL").fetchone()[0] == 32
    db.close()
