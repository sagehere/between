from __future__ import annotations


def test_builtin_content_refreshes_on_seed_upgrade(env):
    """Pre-versioning databases keep stale built-in topics forever under INSERT OR IGNORE.

    Upgrading must refresh is_builtin=1 rows from the current seed data, preserve the
    admin's hidden/shown choice, and leave non-built-in content untouched.
    """
    from app.seed import CONTENT_SEED_VERSION

    db = env.raw_db()
    original = db.execute("SELECT title, intro FROM topics WHERE id = 't001'").fetchone()
    # Simulate a database seeded before versioning, with tip-like stale topic text.
    db.execute("DELETE FROM meta")
    db.execute("UPDATE topics SET title = '小提示', intro = '只是一句小提示' WHERE id = 't001'")
    db.execute("UPDATE topics SET is_published = 0 WHERE id = 't002'")
    db.execute(
        "INSERT INTO topics(id, title, category, intro, caution, discussion, lesson_ids, sort_order,"
        " is_builtin, is_published, ai_assisted, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("custom-topic", "自定义主题", "自定义", "自定义介绍", "", "", "[]", 999, 0, 1, 0, "2020-01-01", "2020-01-01"),
    )
    db.commit()
    db.close()

    env.new_app()  # a restart runs seed_all()

    db = env.raw_db()
    row = db.execute("SELECT title, intro FROM topics WHERE id = 't001'").fetchone()
    assert row["title"] == original["title"] and row["intro"] == original["intro"]
    # is_published is an admin choice and must survive the refresh.
    assert db.execute("SELECT is_published FROM topics WHERE id = 't002'").fetchone()["is_published"] == 0
    # Non-built-in content must not be touched.
    assert db.execute("SELECT title FROM topics WHERE id = 'custom-topic'").fetchone()["title"] == "自定义主题"
    version = db.execute("SELECT value FROM meta WHERE key = 'content_seed_version'").fetchone()["value"]
    assert version == str(CONTENT_SEED_VERSION)
    db.close()
