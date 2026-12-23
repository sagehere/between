from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
from datetime import timedelta

from .utc import now_iso, now_utc, to_iso

SCRYPT_N = 2 ** 14
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 32


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=SCRYPT_DKLEN
    )
    return (
        f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}$"
        f"{base64.b64encode(salt).decode('ascii')}${base64.b64encode(digest).decode('ascii')}"
    )


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt_b64, digest_b64 = stored.split("$")
        if scheme != "scrypt":
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(digest_b64)
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=int(n),
            r=int(r),
            p=int(p),
            dklen=len(expected),
        )
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


# A fixed hash used to keep unknown-user logins roughly as expensive as known ones.
DUMMY_PASSWORD_HASH = hash_password("between-dummy-password-not-usable")


def validate_password(password: str) -> None:
    if not isinstance(password, str) or len(password) < 10:
        raise ValueError("密码至少需要 10 个字符")
    if len(password) > 200:
        raise ValueError("密码过长")
    if not re.search(r"[A-Za-z]", password) or not re.search(r"[0-9]", password):
        raise ValueError("密码需要同时包含字母和数字")


def new_session_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_invite_code() -> str:
    # Human-readable, high-entropy invite code, e.g. MOON-7K2Q-WX9P
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    chunk = lambda: "".join(secrets.choice(alphabet) for _ in range(4))
    return f"MOON-{chunk()}-{chunk()}"


def session_expiry(days: int) -> str:
    return to_iso(now_utc() + timedelta(days=days))


def record_failure(db, key: str, max_failures: int, lock_seconds: int) -> None:
    now = now_iso()
    row = db.execute("SELECT failures, locked_until FROM login_attempts WHERE key = ?", (key,)).fetchone()
    if row is None:
        db.execute(
            "INSERT INTO login_attempts(key, failures, locked_until, updated_at) VALUES (?, 1, NULL, ?)",
            (key, now),
        )
    else:
        failures = row["failures"] + 1
        locked_until = None
        if failures >= max_failures:
            locked_until = to_iso(now_utc() + timedelta(seconds=lock_seconds))
            failures = 0  # restart counting after the lock window
        db.execute(
            "UPDATE login_attempts SET failures = ?, locked_until = ?, updated_at = ? WHERE key = ?",
            (failures, locked_until, now, key),
        )
    db.commit()


def is_locked(db, key: str) -> tuple[bool, int]:
    row = db.execute("SELECT locked_until FROM login_attempts WHERE key = ?", (key,)).fetchone()
    if row is None or not row["locked_until"]:
        return False, 0
    from .utc import parse_dt

    remaining = (parse_dt(row["locked_until"]) - now_utc()).total_seconds()
    if remaining <= 0:
        db.execute("UPDATE login_attempts SET locked_until = NULL, failures = 0 WHERE key = ?", (key,))
        db.commit()
        return False, 0
    return True, int(remaining) + 1


def clear_attempts(db, key: str) -> None:
    db.execute("DELETE FROM login_attempts WHERE key = ?", (key,))
    db.commit()
