from __future__ import annotations

import base64
import hashlib
from typing import Any

try:
    from cryptography.fernet import Fernet, InvalidToken
except ImportError:  # pragma: no cover
    Fernet = None  # type: ignore[assignment]
    InvalidToken = Exception  # type: ignore[assignment]

_ENC_PREFIX = "enc:v1:"
_SECRET_KEYS = ("api_key", "login_password")


class SecretCipher:
    """Transparent Fernet at-rest encryption for sensitive Agent credentials."""

    def __init__(self, raw_key: str = "") -> None:
        key_str = (raw_key or "").strip()
        self._fernet: Any = None
        if key_str and Fernet is not None:
            # Accept either a valid Fernet key or derive a deterministic 32-byte key via SHA-256
            try:
                self._fernet = Fernet(key_str.encode("utf-8"))
            except Exception:
                derived = base64.urlsafe_b64encode(hashlib.sha256(key_str.encode("utf-8")).digest())
                self._fernet = Fernet(derived)

    @property
    def enabled(self) -> bool:
        return self._fernet is not None

    def encrypt(self, plaintext: str) -> str:
        val = str(plaintext or "")
        if not val or not self._fernet or val.startswith(_ENC_PREFIX):
            return val
        token = self._fernet.encrypt(val.encode("utf-8")).decode("utf-8")
        return f"{_ENC_PREFIX}{token}"

    def decrypt(self, value: str) -> str:
        val = str(value or "")
        if not val.startswith(_ENC_PREFIX):
            return val
        if not self._fernet:
            return val
        try:
            return self._fernet.decrypt(val[len(_ENC_PREFIX) :].encode("utf-8")).decode("utf-8")
        except InvalidToken:
            return ""

    def encrypt_config(self, cfg: dict[str, Any]) -> dict[str, Any]:
        out = dict(cfg or {})
        for k in _SECRET_KEYS:
            if k in out and isinstance(out[k], str) and out[k].strip():
                out[k] = self.encrypt(out[k].strip())
        return out

    def decrypt_config(self, cfg: dict[str, Any]) -> dict[str, Any]:
        out = dict(cfg or {})
        for k in _SECRET_KEYS:
            if k in out and isinstance(out[k], str) and out[k]:
                out[k] = self.decrypt(out[k])
        return out
