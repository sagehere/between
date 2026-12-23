from __future__ import annotations

import json
from typing import Any

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

PREFIX = "enc:v1:"


class Cipher:
    """Field-level envelope encryption using Fernet (AES-128-CBC + HMAC-SHA256).

    ``key_spec`` may contain several comma-separated keys. The first key encrypts new
    values; every key is tried when decrypting, which allows key rotation.
    """

    def __init__(self, key_spec: str):
        keys = [part.strip() for part in key_spec.replace("\r", "").replace("\n", ",").split(",") if part.strip()]
        if not keys:
            raise ValueError("encryption key is empty")
        self._fernet = MultiFernet([Fernet(k.encode("ascii")) for k in keys])

    def encrypt_text(self, text: str) -> str:
        if not isinstance(text, str):
            raise TypeError("only text can be encrypted")
        token = self._fernet.encrypt(text.encode("utf-8")).decode("ascii")
        return PREFIX + token

    def decrypt_text(self, token: str) -> str:
        if not isinstance(token, str) or not token.startswith(PREFIX):
            raise ValueError("invalid encrypted payload")
        try:
            return self._fernet.decrypt(token[len(PREFIX):].encode("ascii")).decode("utf-8")
        except InvalidToken as exc:  # pragma: no cover - surfaced as generic failure
            raise ValueError("encrypted payload cannot be decrypted with the configured key") from exc

    def encrypt_json(self, value: Any) -> str:
        return self.encrypt_text(json.dumps(value, ensure_ascii=False, separators=(",", ":")))

    def decrypt_json(self, token: str) -> Any:
        return json.loads(self.decrypt_text(token))

    @staticmethod
    def generate_key() -> str:
        return Fernet.generate_key().decode("ascii")
