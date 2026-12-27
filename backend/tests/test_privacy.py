from contextlib import closing

from support import ALICE_PASSWORD, BOB_PASSWORD, create_plan

from app import cleanup
from app.backup import create_backup, restore_backup
from app.db import connect
from app.utc import now_iso
from app.vault import deadline

P = "/api/privacy"
BOB = {"password": BOB_PASSWORD, "confirm_username": "bob"}


def diary(b):
    r = b.post("/api/diary", json={"title": "私人原件", "content": "hidden diary secret"})
    assert r.is_success, r.text
    return r.json()["id"]


def dissolve(a):
    space = a.get("/api/auth/me").json()["spaces"][0]
    r = a.request("DELETE", "/api/spaces/1", json={"confirm_name": space["name"], "password": ALICE_PASSWORD})
    assert r.is_success, r.text


def expire(env, kind):
    with closing(connect(env.settings.db_path)) as db:
        ts = deadline(-1)
        table = {"space": "spaces", "user": "users", "membership": "space_memberships"}[kind]
        field = "retention_until" if kind == "membership" else "purge_at"
        db.execute(
            f"UPDATE {table} SET {field}=? WHERE id IN (SELECT target FROM data_cleanup_jobs WHERE kind=?)",
            (ts, kind),
        )
        db.execute("UPDATE data_cleanup_jobs SET scheduled_at=? WHERE kind=?", (ts, kind))
        db.commit()
        cleanup.run_due(db, env.app.state.cipher)
        cleanup.run_due(db, env.app.state.cipher)
        assert not db.execute("SELECT * FROM data_cleanup_jobs WHERE status='failed'").fetchall()
        assert not db.execute("PRAGMA foreign_key_check").fetchall()


def test_freeze_recover_and_purge(env, couple):
    a, b = couple["a"], couple["b"]
    diary(b)
    plan = create_plan(a, 1, 2)
    with env.raw_db() as db:
        db.execute(
            "INSERT INTO ai_usage_logs(user_id,space_id,kind,status,created_at) VALUES(2,1,'test','ok',?)",
            (now_iso(),),
        )
    dissolve(a)
    assert not b.get("/api/auth/me").json()["spaces"]
    assert b.get("/api/spaces/1/diary").status_code == 404
    assert a.get("/api/diary").status_code == 404
    assert "hidden diary secret" not in a.get(P + "/export").text
    assert "hidden diary secret" in b.get(P + "/export").text
    assert (
        b.post(P + "/memberships/2", json={"action": "restore", "password": BOB_PASSWORD}).status_code == 403
    )
    assert a.post(P + "/memberships/1", json={"action": "restore", "password": ALICE_PASSWORD}).is_success
    assert a.get("/api/plans/" + plan["id"]).json()["state"] == "paused"
    dissolve(a)
    assert b.post(P + "/memberships/2", json={"action": "save"}).is_success
    expire(env, "space")
    assert "hidden diary secret" in b.get(P + "/export").text
    with env.raw_db() as db:
        for table in ("spaces", "plans", "diary_entries", "ai_usage_logs", "space_memberships"):
            assert not db.execute("SELECT * FROM " + table).fetchall()
        assert db.execute("SELECT count(*) FROM users").fetchone()[0] == 2


def test_removal_rejoin_and_retention(env, couple):
    a, b = couple["a"], couple["b"]
    eid = diary(b)
    assert b.post(
        f"/api/diary/{eid}/share", json={"mode": "excerpt", "text": "hidden diary secret"}
    ).is_success
    assert a.delete("/api/spaces/1/members/2").is_success
    assert a.get("/api/snapshots").json()["items"] == []
    item = b.get(P).json()["items"][0]
    assert item["expires"]
    url = P + "/items/" + str(item["id"])
    assert a.get(url).status_code == 404
    assert a.post(url, json={"action": "save"}).status_code == 404
    assert b.get(url).json()["content"] == "hidden diary secret"
    token = a.post("/api/spaces/1/invitations", json={}).json()["token"]
    assert b.post(f"/api/invitations/{token}/accept").is_success
    assert not b.get("/api/diary").json()["items"]
    diary(b)
    expire(env, "membership")
    assert b.get(url).status_code == 404
    assert b.get("/api/diary").json()["items"]


def test_closed_account_restricted_reversible_and_anonymized(env, couple):
    a, b = couple["a"], couple["b"]
    diary(b)
    create_plan(a, 1, 2)
    assert (
        a.post(P + "/close", json={"password": ALICE_PASSWORD, "confirm_username": "alice"}).status_code
        == 409
    )
    assert b.post(P + "/close", json=BOB).is_success
    assert b.get("/api/auth/me").status_code == 401
    login = {"username": "bob", "password": BOB_PASSWORD}
    assert b.post("/api/auth/login", json=login).json()["user"]["purge_at"]
    assert b.get("/api/spaces").status_code == 403
    assert "hidden diary secret" in b.get(P + "/export").text
    assert b.post(P + "/cancel").is_success
    assert b.post("/api/auth/login", json=login).is_success
    assert b.get("/api/diary").json()["items"]
    assert b.post(P + "/close", json=BOB).is_success
    expire(env, "user")
    assert b.post("/api/auth/login", json=login).status_code == 401
    with env.raw_db() as db:
        assert not db.execute("SELECT * FROM users WHERE id=2").fetchall()
        assert not db.execute("SELECT * FROM diary_entries").fetchall()
        data = env.app.state.cipher.decrypt_json(
            db.execute("SELECT snapshot_enc FROM plan_versions").fetchone()[0]
        )
        assert 2 not in data["participant_ids"] and "2" not in data["roles"]


def test_deletion_survives_restore(env, couple):
    b = couple["b"]
    diary(b)
    file = create_backup(env.settings.db_path, env.backup_key, env.base / "archives")
    assert b.post(P + "/close", json=dict(BOB, immediate=True)).is_success
    restore_backup(file, env.backup_key, env.settings.db_path)
    env.new_app()
    with env.raw_db() as db:
        assert not db.execute("SELECT * FROM users WHERE id=2").fetchall()
        assert not db.execute("SELECT * FROM diary_entries").fetchall()


def test_legacy_departures_get_new_window(env, couple):
    diary(couple["b"])
    with env.raw_db() as db:
        db.execute("UPDATE space_memberships SET left_at=? WHERE id=2", (now_iso(),))
        db.execute("UPDATE schema_meta SET value='7' WHERE key='schema_version'")
    env.new_app()
    env.new_app()
    with env.raw_db() as db:
        assert db.execute("SELECT retention_until FROM space_memberships WHERE id=2").fetchone()[
            0
        ] > deadline(29)
        rows = db.execute("SELECT * FROM vault_items").fetchall()
        assert len(rows) == 1 and "hidden diary secret" not in rows[0]["payload_enc"]


def test_saved_after_space_purge_and_housekeeping(env, couple):
    a, b = couple["a"], couple["b"]
    diary(b)
    assert a.delete("/api/spaces/1/members/2").is_success
    dissolve(a)
    expire(env, "space")
    item = b.get(P).json()["items"][0]
    assert b.post(P + "/items/" + str(item["id"]), json={"action": "save"}).is_success
    cleanup.maintain(env.settings, env.app.state.cipher)
    assert not b.get(P).json()["items"][0]["expires"]
    assert a.get(P + "/maintenance").json()["backups"] == 1


def test_removal_preserves_saved_copies_and_other_space(env, couple):
    a, b = couple["a"], couple["b"]
    eid = diary(b)
    assert a.get(P + "/originals/2").status_code == 404
    assert (
        b.get(P + "/originals/2", params={"kind": "diary_entries", "source": eid}).json()["content"]
        == "hidden diary secret"
    )
    assert b.post(P + "/memberships/2", json={"action": "save"}).is_success
    diary(b)
    b.post("/api/spaces", json={"name": "第二空间"})
    assert b.post("/api/spaces/2/diary", json={"title": "其他空间", "content": "other"}).is_success
    assert a.delete("/api/spaces/1/members/2").is_success
    items = b.get(P).json()["items"]
    assert len(items) == 2 and sum(bool(i["expires"]) for i in items) == 1
    expire(env, "membership")
    assert len(b.get(P).json()["items"]) == 1
    assert b.get("/api/spaces/2/diary").json()["items"][0]["content"] == "other"


def test_owner_close_never_shortens_other_users_window(env, couple):
    a, b = couple["a"], couple["b"]
    diary(b)
    body = {"password": ALICE_PASSWORD, "confirm_username": "alice", "immediate": True}
    assert a.post(P + "/promote", json={"username": "bob", "password": ALICE_PASSWORD}).is_success
    assert a.post(P + "/close", json=body).status_code == 409
    dissolve(a)
    assert a.post(P + "/close", json=body).is_success
    assert "hidden diary secret" in b.get(P + "/export").text
    assert b.post(P + "/memberships/2", json={"action": "save"}).is_success
    expire(env, "space")
    assert "hidden diary secret" in b.get(P + "/export").text


def test_v7_physical_upgrade_and_idempotency(tmp_path):
    import sqlite3

    from app.db import init_db

    path = tmp_path / "old.db"
    with sqlite3.connect(path) as db:
        db.executescript("""
        CREATE TABLE users(id INTEGER PRIMARY KEY AUTOINCREMENT,username TEXT,display_name TEXT,
            password_hash TEXT,is_admin INTEGER,created_at TEXT);
        CREATE TABLE spaces(id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT NOT NULL,
            owner_id INTEGER NOT NULL REFERENCES users(id),max_members INTEGER,created_at TEXT,updated_at TEXT);
        CREATE TABLE schema_meta(key TEXT PRIMARY KEY,value TEXT);
        INSERT INTO schema_meta VALUES('schema_version','7');
        INSERT INTO users VALUES(1,'a','A','x',1,'t');
        INSERT INTO spaces VALUES(8,'保留',1,3,'t','t');
        UPDATE sqlite_sequence SET seq=20 WHERE name='spaces';
        """)
    init_db(path)
    init_db(path)
    with closing(connect(path)) as db:
        assert db.execute("SELECT seq FROM sqlite_sequence WHERE name='spaces'").fetchone()[0] == 20
        assert tuple(db.execute("SELECT name,owner_id,status FROM spaces").fetchone()) == (
            "保留",
            1,
            "active",
        )
        assert not db.execute("PRAGMA foreign_key_check").fetchall()


def test_exit_permanent_and_expired_access(env, couple):
    b = couple["b"]
    diary(b)
    assert b.post("/api/spaces/1/leave", json={"mode": "erase", "password": "bad"}).status_code == 403
    assert b.post("/api/spaces/1/leave", json={"mode": "erase", "password": BOB_PASSWORD}).is_success
    assert "hidden diary secret" not in b.get(P + "/export").text
    with env.raw_db() as db:
        assert not db.execute("SELECT * FROM vault_items").fetchall()
        assert not db.execute("SELECT * FROM diary_entries").fetchall()


def test_failed_job_retries_and_stale_job_cannot_purge(env, couple):
    a = couple["a"]
    dissolve(a)
    with closing(connect(env.settings.db_path)) as db:
        ts = deadline(-1)
        db.execute("UPDATE data_cleanup_jobs SET scheduled_at=?", (ts,))
        db.commit()
        cleanup.run_due(db, env.app.state.cipher)
        assert db.execute("SELECT attempts FROM data_cleanup_jobs").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM spaces").fetchone()[0] == 1
        db.execute("UPDATE spaces SET purge_at=?", (ts,))
        db.commit()
        cleanup.run_due(db, env.app.state.cipher)
        assert db.execute("SELECT count(*) FROM spaces").fetchone()[0] == 0


def test_old_write_after_rejoin_denied(env, couple):
    from types import SimpleNamespace

    import pytest
    from fastapi import HTTPException

    from app.deps import RequestConnection

    a, b = couple["a"], couple["b"]
    with closing(connect(env.settings.db_path, factory=RequestConnection)) as db:
        token = db.execute("SELECT token_hash FROM sessions WHERE user_id=2").fetchone()[0]
        auth = {
            "id": 2,
            "token_hash": token,
            "status": "active",
            "membership_id": 2,
            "space_id": 1,
            "space_role": "member",
        }
        db.request = SimpleNamespace(state=SimpleNamespace(authorized=auth))
        assert b.post("/api/spaces/1/leave").is_success
        code = a.post("/api/spaces/1/invitations", json={}).json()["token"]
        assert b.post(f"/api/invitations/{code}/accept").is_success
        with pytest.raises(HTTPException) as err:
            db.execute("DELETE FROM diary_entries")
        assert err.value.status_code == 409


def test_move_all_private_types_and_restore_solo(env, couple):
    a, b = couple["a"], couple["b"]
    diary(b)
    pid = create_plan(a, 1, 2)["id"]
    c = env.app.state.cipher
    ts = now_iso()
    with env.raw_db() as db:
        db.execute(
            "INSERT INTO photos(space_id,owner,created,data,attached) VALUES(1,2,?,?,1)",
            (ts, c.encrypt_text("abc")),
        )
        db.execute(
            "INSERT INTO diary_drafts SELECT 1,2,joined_at,0,? FROM space_memberships WHERE id=2",
            (c.encrypt_json({"title": "my draft"}),),
        )
        db.execute(
            "INSERT INTO moments(space_id,owner,created,data) VALUES(1,2,?,?)",
            (ts, c.encrypt_json({"title": "my moment", "scope": "space", "viewers": [], "editors": []})),
        )
        db.execute(
            """INSERT INTO play_guides(id,space_id,created_by,target_kind,target_id,title_enc,body_enc,created_at)
            VALUES('g',1,2,'topic','t001',?,?,?)""",
            (c.encrypt_text("guide"), c.encrypt_json({"hint": "a"}), ts),
        )
        db.execute(
            "INSERT INTO reviews(plan_id,user_id,template_id,created_at,updated_at) VALUES(?,2,'a',?,?)",
            (pid, ts, ts),
        )
        db.execute("INSERT INTO review_values VALUES(1,'k',?,1,?)", (c.encrypt_json("answer"), ts))
    assert b.post("/api/spaces/1/leave").is_success
    items = b.get(P + "/export").json()["vault"]
    assert len(items) == 6
    assert next(i["data"] for i in items if i["kind"] == "reviews")["answers"] == {"k": "answer"}
    assert "my draft" not in a.get(P + "/export").text
    assert b.post("/api/spaces", json={"name": "独立空间"}).is_success
    assert b.post(P + "/close", json=BOB).is_success
    creds = {"username": "bob", "password": BOB_PASSWORD}
    assert b.post("/api/auth/login", json=creds).is_success
    assert b.post(P + "/cancel").is_success
    assert b.post("/api/auth/login", json=creds).json()["spaces"][0]["name"] == "独立空间"


def test_expiry_denied_before_worker_and_no_early_backup_loss(env, couple):
    import os
    import time

    a, b = couple["a"], couple["b"]
    diary(b)
    assert a.delete("/api/spaces/1/members/2").is_success
    item = b.get(P).json()["items"][0]
    with env.raw_db() as db:
        past = deadline(-2)
        db.execute("UPDATE data_cleanup_jobs SET scheduled_at=?", (past,))
        db.execute("UPDATE space_memberships SET retention_until=? WHERE id=2", (past,))
        db.execute("INSERT INTO photos(space_id,owner,created,data) VALUES(1,1,?,'test')", (past,))
    assert b.get(P + "/items/" + str(item["id"])).status_code == 404
    assert not b.get(P).json()["items"]
    folder = env.base / "backups" / "automatic"
    folder.mkdir(parents=True)
    old = folder / "between-backup-20200101-000000.enc"
    manual = folder.parent / old.name
    for f in (manual, old):
        f.write_bytes(b"test")
        os.utime(f, (time.time() - 31 * 86400,) * 2)
    cleanup.maintain(env.settings, env.app.state.cipher)
    cleanup.maintain(env.settings, env.app.state.cipher)
    assert not old.exists() and manual.exists()
    assert len(list(folder.glob("*.enc"))) == 1
    with env.raw_db() as db:
        assert not db.execute("SELECT * FROM photos").fetchall()


def test_restored_backup_cannot_recreate_erased_membership_or_saved_copy(env, couple):
    b = couple["b"]
    diary(b)
    assert b.post(P + "/memberships/2", json={"action": "save"}).is_success
    file = create_backup(env.settings.db_path, env.backup_key, env.base / "archives")
    assert b.post("/api/spaces/1/leave", json={"mode": "erase", "password": BOB_PASSWORD}).is_success
    restore_backup(file, env.backup_key, env.settings.db_path)
    env.new_app()
    with env.raw_db() as db:
        assert db.execute("SELECT left_at FROM space_memberships WHERE id=2").fetchone()[0]
        assert not db.execute("SELECT * FROM diary_entries").fetchall()
        assert not db.execute("SELECT * FROM vault_items").fetchall()
