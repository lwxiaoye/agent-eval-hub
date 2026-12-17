from __future__ import annotations

import base64
import hashlib
import logging
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

logger = logging.getLogger("eval_hub.crypto")

_ENC_PREFIX = "enc:v1:"
_SECRET_KEYS = ("api_key", "login_password")


class SecretDecryptionError(RuntimeError):
    """Raised when an encrypted secret cannot be decrypted (wrong or missing EVAL_HUB_ENCRYPTION_KEY)."""


class SecretEncryptionRequiredError(RuntimeError):
    """Raised when attempting to store credentials while plaintext secrets are forbidden."""


class SecretCipher:
    """Transparent Fernet at-rest encryption for sensitive Agent and LLM credentials."""

    def __init__(self, raw_key: str = "", *, allow_plaintext: bool = True) -> None:
        key_str = (raw_key or "").strip()
        self.allow_plaintext = allow_plaintext
        self._fernet: Fernet | None = None
        if key_str:
            try:
                self._fernet = Fernet(key_str.encode("utf-8"))
            except Exception:
                derived = base64.urlsafe_b64encode(hashlib.sha256(key_str.encode("utf-8")).digest())
                self._fernet = Fernet(derived)
        elif not allow_plaintext:
            logger.warning("EVAL_HUB_ENCRYPTION_KEY is empty and plaintext secrets are disabled.")

    @property
    def enabled(self) -> bool:
        return self._fernet is not None

    def encrypt(self, plaintext: str) -> str:
        val = str(plaintext or "")
        if not val or val.startswith(_ENC_PREFIX):
            return val
        if not self._fernet:
            if not self.allow_plaintext:
                raise SecretEncryptionRequiredError(
                    "EVAL_HUB_ENCRYPTION_KEY must be configured to store API keys or passwords."
                )
            return val
        token = self._fernet.encrypt(val.encode("utf-8")).decode("utf-8")
        return f"{_ENC_PREFIX}{token}"

    def decrypt(self, value: str) -> str:
        val = str(value or "")
        if not val.startswith(_ENC_PREFIX):
            return val
        if not self._fernet:
            raise SecretDecryptionError(
                "Encrypted secret found in database (enc:v1:) but EVAL_HUB_ENCRYPTION_KEY is not configured."
            )
        try:
            return self._fernet.decrypt(val[len(_ENC_PREFIX) :].encode("utf-8")).decode("utf-8")
        except InvalidToken as exc:
            raise SecretDecryptionError(
                "Failed to decrypt stored secret: EVAL_HUB_ENCRYPTION_KEY does not match the key used at write time."
            ) from exc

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
