from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 8

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    status TEXT NOT NULL DEFAULT 'active',
    requested_at TEXT,
    purge_at TEXT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    display_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    is_admin INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ai_quotas (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    daily_limit INTEGER NOT NULL CHECK(daily_limit >= 0),
    is_custom INTEGER NOT NULL DEFAULT 0,
    day TEXT NOT NULL DEFAULT '',
    used INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS spaces (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    status TEXT NOT NULL DEFAULT 'active',
    requested_at TEXT,
    purge_at TEXT,
    name TEXT NOT NULL,
    owner_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    max_members INTEGER NOT NULL DEFAULT 2,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS space_memberships (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    space_id INTEGER NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role TEXT NOT NULL DEFAULT 'member',
    joined_at TEXT NOT NULL,
    left_at TEXT,
    leave_reason TEXT,
    removed_by INTEGER,
    retention_until TEXT,
    data_status TEXT NOT NULL DEFAULT 'active'
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_active_membership
    ON space_memberships(space_id, user_id) WHERE left_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_memberships_user ON space_memberships(user_id, left_at);

CREATE TABLE IF NOT EXISTS space_invitations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    space_id INTEGER NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
    token_hash TEXT NOT NULL UNIQUE,
    created_by INTEGER NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    expires_at TEXT,
    max_uses INTEGER NOT NULL DEFAULT 1,
    used_count INTEGER NOT NULL DEFAULT 0,
    revoked_at TEXT
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS login_attempts (
    key TEXT PRIMARY KEY,
    failures INTEGER NOT NULL DEFAULT 0,
    locked_until TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS topics (
    deleted_at TEXT,
    id TEXT PRIMARY KEY,
    space_id INTEGER REFERENCES spaces(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    category TEXT NOT NULL,
    intro TEXT NOT NULL,
    caution TEXT NOT NULL DEFAULT '',
    discussion TEXT NOT NULL DEFAULT '',
    lesson_ids TEXT NOT NULL DEFAULT '[]',
    sort_order INTEGER NOT NULL DEFAULT 0,
    is_builtin INTEGER NOT NULL DEFAULT 0,
    is_published INTEGER NOT NULL DEFAULT 1,
    ai_assisted INTEGER NOT NULL DEFAULT 0,
    archived_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS lessons (
    deleted_at TEXT,
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    category TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL,
    discussion_prompt TEXT NOT NULL DEFAULT '',
    safety_note TEXT NOT NULL DEFAULT '',
    sources TEXT NOT NULL DEFAULT '[]',
    is_safety INTEGER NOT NULL DEFAULT 0,
    safety_reviewed INTEGER NOT NULL DEFAULT 0,
    reviewed_by TEXT,
    reviewed_at TEXT,
    level INTEGER NOT NULL DEFAULT 1,
    duration_min INTEGER NOT NULL DEFAULT 6,
    ai_assisted INTEGER NOT NULL DEFAULT 0,
    is_builtin INTEGER NOT NULL DEFAULT 0,
    is_published INTEGER NOT NULL DEFAULT 1,
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS creatives (
    deleted_at TEXT,
    id TEXT PRIMARY KEY,
    space_id INTEGER REFERENCES spaces(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    topic_ids TEXT NOT NULL DEFAULT '[]',
    category TEXT NOT NULL,
    intensity INTEGER NOT NULL DEFAULT 1,
    caution TEXT NOT NULL DEFAULT '',
    tags TEXT NOT NULL DEFAULT '[]',
    ai_assisted INTEGER NOT NULL DEFAULT 0,
    is_builtin INTEGER NOT NULL DEFAULT 0,
    is_published INTEGER NOT NULL DEFAULT 1,
    sort_order INTEGER NOT NULL DEFAULT 0,
    archived_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS review_templates (
    deleted_at TEXT,
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    items TEXT NOT NULL DEFAULT '[]',
    is_builtin INTEGER NOT NULL DEFAULT 0,
    is_published INTEGER NOT NULL DEFAULT 1,
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS space_content_hides (
    space_id INTEGER NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    item_id TEXT NOT NULL,
    hidden_at TEXT NOT NULL,
    PRIMARY KEY (space_id, kind, item_id)
);

CREATE TABLE IF NOT EXISTS preferences (
    space_id INTEGER NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    topic_id TEXT NOT NULL,
    choice_enc TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (space_id, user_id, topic_id)
);

CREATE TABLE IF NOT EXISTS preference_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    space_id INTEGER NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    topic_id TEXT NOT NULL,
    choice_enc TEXT NOT NULL,
    changed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS lesson_progress (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    lesson_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'started',
    started_at TEXT NOT NULL,
    completed_at TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, lesson_id)
);

CREATE TABLE IF NOT EXISTS plans (
    id TEXT PRIMARY KEY,
    space_id INTEGER NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
    title_enc TEXT NOT NULL,
    description_enc TEXT NOT NULL,
    boundaries_enc TEXT NOT NULL,
    checklist_enc TEXT NOT NULL,
    activities_enc TEXT NOT NULL,
    topic_id TEXT,
    scheduled_at TEXT,
    version INTEGER NOT NULL DEFAULT 1,
    lifecycle TEXT NOT NULL DEFAULT 'active',
    started_at TEXT,
    ended_at TEXT,
    paused_at TEXT,
    paused_by INTEGER,
    cancelled_at TEXT,
    cancelled_by INTEGER,
    created_by INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS plan_participants (
    plan_id TEXT NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    joined_version INTEGER NOT NULL DEFAULT 1,
    joined_at TEXT NOT NULL,
    left_at TEXT,
    PRIMARY KEY (plan_id, user_id)
);

CREATE TABLE IF NOT EXISTS plan_roles (
    plan_id TEXT NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    PRIMARY KEY (plan_id, user_id)
);

CREATE TABLE IF NOT EXISTS plan_confirmations (
    plan_id TEXT NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    round INTEGER NOT NULL,
    confirmed_at TEXT NOT NULL,
    PRIMARY KEY (plan_id, version, user_id, round)
);

CREATE TABLE IF NOT EXISTS plan_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id TEXT NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    snapshot_enc TEXT NOT NULL,
    change_flags TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    created_by INTEGER
);

CREATE TABLE IF NOT EXISTS plan_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id TEXT NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
    space_id INTEGER NOT NULL,
    actor_id INTEGER,
    type TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    meta TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id TEXT NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    template_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    submitted_at TEXT,
    UNIQUE (plan_id, user_id)
);

CREATE TABLE IF NOT EXISTS review_values (
    review_id INTEGER NOT NULL REFERENCES reviews(id) ON DELETE CASCADE,
    field_key TEXT NOT NULL,
    value_enc TEXT NOT NULL,
    shared INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (review_id, field_key)
);

CREATE TABLE IF NOT EXISTS diary_entries (
    extra_enc TEXT,
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    space_id INTEGER NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
    title_enc TEXT NOT NULL,
    content_enc TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS shared_snapshots (
    extra_enc TEXT, discussion INTEGER DEFAULT 0,
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    space_id INTEGER NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
    author_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    source_entry_id INTEGER REFERENCES diary_entries(id) ON DELETE SET NULL,
    kind TEXT NOT NULL DEFAULT 'diary_excerpt',
    text_enc TEXT NOT NULL,
    created_at TEXT NOT NULL,
    revoked_at TEXT
);

CREATE TABLE IF NOT EXISTS photos (
 id INTEGER PRIMARY KEY AUTOINCREMENT, space_id INTEGER REFERENCES spaces ON DELETE CASCADE,
 owner INTEGER REFERENCES users ON DELETE CASCADE, created TEXT, attached INTEGER DEFAULT 0, data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS comments (
 id INTEGER PRIMARY KEY AUTOINCREMENT, snapshot INTEGER REFERENCES shared_snapshots ON DELETE CASCADE,
 author INTEGER REFERENCES users ON DELETE CASCADE, parent INTEGER REFERENCES comments ON DELETE SET NULL,
 body TEXT NOT NULL, created TEXT
);
CREATE INDEX IF NOT EXISTS comments_snapshot ON comments(snapshot);
CREATE TABLE IF NOT EXISTS space_notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    space_id INTEGER NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
    author_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK(kind IN ('lesson','topic')),
    target TEXT NOT NULL,
    body_enc TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS notes_target ON space_notes(space_id,kind,target,created_at);

CREATE TABLE IF NOT EXISTS moments (
 id INTEGER PRIMARY KEY AUTOINCREMENT, space_id INTEGER REFERENCES spaces ON DELETE CASCADE,
 owner INTEGER REFERENCES users ON DELETE CASCADE, created TEXT, revision INTEGER DEFAULT 1, data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS diary_drafts (
 space_id INTEGER REFERENCES spaces ON DELETE CASCADE, owner INTEGER REFERENCES users ON DELETE CASCADE,
 joined TEXT, entry INTEGER, data TEXT NOT NULL, PRIMARY KEY(space_id,owner,joined,entry)
);

CREATE TABLE IF NOT EXISTS revisit_marks (
    space_id INTEGER NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    topic_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (space_id, user_id, topic_id)
);

CREATE TABLE IF NOT EXISTS badges (
    code TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL,
    icon TEXT NOT NULL DEFAULT 'star',
    sort_order INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS space_badges (
    space_id INTEGER NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
    code TEXT NOT NULL REFERENCES badges(code) ON DELETE CASCADE,
    awarded_at TEXT NOT NULL,
    PRIMARY KEY (space_id, code)
);

CREATE TABLE IF NOT EXISTS ai_consents (
    space_id INTEGER NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    category TEXT NOT NULL,
    allowed INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (space_id, user_id, category)
);

CREATE TABLE IF NOT EXISTS ai_usage_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    space_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    used_categories TEXT NOT NULL DEFAULT '[]',
    sent_chars INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS content_candidates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    payload TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    batch TEXT NOT NULL DEFAULT '',
    created_by INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    reviewed_by INTEGER,
    reviewed_at TEXT,
    review_note TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS play_guides (
    id TEXT PRIMARY KEY,
    space_id INTEGER NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
    created_by INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    target_kind TEXT NOT NULL,
    target_id TEXT NOT NULL,
    target_updated_at TEXT NOT NULL DEFAULT '',
    target_title_enc TEXT NOT NULL DEFAULT '',
    title_enc TEXT NOT NULL,
    body_enc TEXT NOT NULL,
    model TEXT NOT NULL DEFAULT '',
    shared_at TEXT,
    revoked_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS push_config (
    channel TEXT PRIMARY KEY,
    mode TEXT NOT NULL,
    credentials_enc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS push_bindings (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    channel TEXT NOT NULL,
    sender TEXT NOT NULL,
    target_enc TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY(user_id, channel)
);

CREATE TABLE IF NOT EXISTS push_requests (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    channel TEXT NOT NULL,
    sender TEXT NOT NULL,
    state_hash TEXT UNIQUE NOT NULL,
    expires INTEGER NOT NULL,
    target_enc TEXT,
    code_hash TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(user_id, channel)
);

CREATE TABLE IF NOT EXISTS space_push_policies (
    detail INTEGER NOT NULL DEFAULT 0,
    space_id INTEGER NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
    category TEXT NOT NULL,
    allowed INTEGER NOT NULL DEFAULT 1,
    allow_title INTEGER NOT NULL DEFAULT 0,
    updated_by INTEGER,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (space_id, category)
);

CREATE TABLE IF NOT EXISTS user_push_preferences (
    detail INTEGER NOT NULL DEFAULT 0,
    channel TEXT NOT NULL,
    space_id INTEGER NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    category TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 0,
    include_title INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (space_id, user_id, category, channel)
);

CREATE TABLE IF NOT EXISTS inbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    space_id INTEGER NOT NULL REFERENCES spaces ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
    event_key TEXT NOT NULL,
    event_type TEXT NOT NULL,
    resource_type TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    comment_id INTEGER,
    created_at TEXT NOT NULL,
    read_at TEXT,
    UNIQUE(space_id,user_id,event_key)
);

CREATE TABLE IF NOT EXISTS notification_settings (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    quiet_enabled INTEGER NOT NULL DEFAULT 0,
    quiet_start TEXT NOT NULL DEFAULT '22:00',
    quiet_end TEXT NOT NULL DEFAULT '08:00',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS notification_outbox (
    comment_id INTEGER,
    detail INTEGER NOT NULL DEFAULT 0,
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dedupe_key TEXT NOT NULL UNIQUE,
    channel TEXT NOT NULL,
    space_id INTEGER NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    event_type TEXT NOT NULL,
    category TEXT NOT NULL,
    resource_type TEXT NOT NULL DEFAULT '',
    resource_id TEXT NOT NULL DEFAULT '',
    title_enc TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0,
    next_attempt_at TEXT NOT NULL,
    locked_until TEXT,
    created_at TEXT NOT NULL,
    sent_at TEXT,
    last_error TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS vault_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    membership_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    source TEXT NOT NULL,
    payload_enc TEXT NOT NULL,
    saved_at TEXT NOT NULL,
    temporary INTEGER NOT NULL DEFAULT 0,
    UNIQUE(user_id,membership_id,kind,source,temporary)
);
CREATE TABLE IF NOT EXISTS data_cleanup_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    target INTEGER NOT NULL,
    scheduled_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'waiting',
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    completed_at TEXT,
    UNIQUE(kind,target)
);
CREATE INDEX IF NOT EXISTS cleanup_due ON data_cleanup_jobs(status,scheduled_at);
CREATE TABLE IF NOT EXISTS privacy_audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    action TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS privacy_notices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    message TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS schema_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

INDEXES = """
CREATE INDEX IF NOT EXISTS idx_events_space ON plan_events(space_id, created_at);
CREATE INDEX IF NOT EXISTS idx_snapshots_space ON shared_snapshots(space_id, created_at);
CREATE INDEX IF NOT EXISTS idx_confirmations_plan ON plan_confirmations(plan_id, version);
CREATE INDEX IF NOT EXISTS idx_pref_history_user ON preference_history(user_id, changed_at);
CREATE INDEX IF NOT EXISTS idx_preferences_space ON preferences(space_id, topic_id);
CREATE INDEX IF NOT EXISTS idx_plans_space ON plans(space_id, updated_at);
CREATE INDEX IF NOT EXISTS idx_guides_space ON play_guides(space_id, created_at);
CREATE INDEX IF NOT EXISTS idx_inbox ON inbox(space_id,user_id,id DESC);
CREATE INDEX IF NOT EXISTS idx_outbox_ready ON notification_outbox(status, next_attempt_at);
"""


def connect(db_path: str | Path, *, factory=sqlite3.Connection) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), timeout=20, check_same_thread=False, factory=factory)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA secure_delete = ON")
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
    except sqlite3.DatabaseError:
        pass
    return conn


def init_db(db_path: str | Path) -> None:
    """Create a fresh database or migrate a legacy single-space database.

    Migration is intentionally performed by ``migrations.migrate`` so that a
    partial upgrade never leaves the application serving a half-changed schema.
    """
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    from .migrations import migrate

    migrate(db_path)


def row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None
