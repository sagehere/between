from __future__ import annotations

import os
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any


def _bool_env(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _read_secret(env_key: str, file_env_key: str, default_path: Path | None = None) -> str:
    """Read a secret from env, from a *_FILE path, or from a well-known default file."""
    value = os.environ.get(env_key, "").strip()
    if value:
        return value
    path_value = os.environ.get(file_env_key, "").strip()
    if path_value:
        path = Path(path_value)
    elif default_path is not None and default_path.exists():
        path = default_path
    else:
        return ""
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


@dataclass
class Settings:
    data_dir: Path
    db_path: Path
    encryption_key: str
    static_dir: Path
    backup_key: str = ""
    setup_token: str = field(default="", repr=False)
    cookie_name: str = "between_session"
    cookie_secure: bool = False
    session_days: int = 14
    timezone: str = "Asia/Shanghai"
    ai_base_url: str = ""
    ai_api_key: str = ""
    ai_model: str = ""
    ai_timeout: float = 180.0
    ai_context_window: int = 128000
    ai_max_tokens: int = 0
    ai_transport: Any = None
    pushplus_token: str = field(default="", repr=False)
    pushplus_secret: str = field(default="", repr=False)
    telegram_token: str = field(default="", repr=False)
    public_base_url: str = ""
    push_transport: Any = None
    notification_worker_enabled: bool = False
    notification_poll_seconds: int = 60
    login_max_failures: int = 5
    login_lock_seconds: int = 300
    extra: dict = field(default_factory=dict)

    @property
    def ai_configured(self) -> bool:
        return bool(self.ai_base_url and self.ai_model)

    def with_changes(self, **kwargs: Any) -> "Settings":
        return replace(self, **kwargs)


def repo_root() -> Path:
    # backend/app/config.py -> repository root
    return Path(__file__).resolve().parents[2]


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, str(default)))
    except ValueError:
        return default


def _float_env(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, str(default)))
    except ValueError:
        return default


def load_settings() -> Settings:
    data_dir = Path(os.environ.get("APP_DATA_DIR", str(repo_root() / "data"))).resolve()
    db_path = Path(os.environ.get("APP_DB_PATH", str(data_dir / "between.sqlite3"))).resolve()
    static_dir = Path(os.environ.get("APP_STATIC_DIR", str(repo_root() / "frontend" / "dist"))).resolve()

    encryption_key = _read_secret(
        "APP_ENCRYPTION_KEY", "APP_ENCRYPTION_KEY_FILE", data_dir / "keys" / "encryption.key"
    )
    if not encryption_key:
        raise RuntimeError(
            "未找到加密密钥。请设置 APP_ENCRYPTION_KEY 或 APP_ENCRYPTION_KEY_FILE，"
            "或先运行：python -m app.cli generate-key --out data/keys/encryption.key"
        )

    backup_key = _read_secret(
        "APP_BACKUP_KEY", "APP_BACKUP_KEY_FILE", data_dir / "keys" / "backup.key"
    )

    return Settings(
        data_dir=data_dir,
        db_path=db_path,
        encryption_key=encryption_key,
        static_dir=static_dir,
        backup_key=backup_key,
        setup_token=os.environ.get("APP_SETUP_TOKEN", "").strip(),
        cookie_secure=_bool_env("APP_COOKIE_SECURE", False),
        session_days=_int_env("APP_SESSION_DAYS", 14),
        timezone=os.environ.get("APP_TIMEZONE", "Asia/Shanghai"),
        ai_base_url=os.environ.get("AI_BASE_URL", "").strip(),
        ai_api_key=os.environ.get("AI_API_KEY", "").strip(),
        ai_model=os.environ.get("AI_MODEL", "").strip(),
        ai_timeout=_float_env("AI_TIMEOUT_SECONDS", Settings.ai_timeout),
        ai_context_window=max(1024, _int_env("AI_CONTEXT_WINDOW", 128000)),
        ai_max_tokens=max(0, _int_env("AI_MAX_TOKENS", 0)),
        pushplus_token=_read_secret("PUSHPLUS_TOKEN", "PUSHPLUS_TOKEN_FILE"),
        pushplus_secret=_read_secret("PUSHPLUS_SECRET_KEY", "PUSHPLUS_SECRET_KEY_FILE"),
        telegram_token=_read_secret("TELEGRAM_BOT_TOKEN", "TELEGRAM_BOT_TOKEN_FILE"),
        public_base_url=os.environ.get("PUBLIC_BASE_URL", "").strip().rstrip("/"),
        notification_worker_enabled=_bool_env("PUSH_WORKER_ENABLED", True),
        notification_poll_seconds=max(10, _int_env("PUSH_POLL_SECONDS", 60)),
        login_max_failures=_int_env("APP_LOGIN_MAX_FAILURES", 5),
        login_lock_seconds=_int_env("APP_LOGIN_LOCK_SECONDS", 300),
    )
