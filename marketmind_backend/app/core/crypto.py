"""Encryption at rest for platform tokens (Fernet: AES-128-CBC + HMAC-SHA256).

TOKEN_ENCRYPTION_KEY must be a Fernet key. Generate one with:
    python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
Tokens are never stored in plain text and never returned by the API. If the key
is missing, platform connections are disabled (no silent plain-text fallback).
"""

from __future__ import annotations

from typing import Optional

from cryptography.fernet import Fernet, InvalidToken


class TokenCryptoError(RuntimeError):
    pass


class TokenCipher:
    def __init__(self, key: str) -> None:
        if not key:
            raise TokenCryptoError("TOKEN_ENCRYPTION_KEY is not set; platform connections are disabled.")
        try:
            self._f = Fernet(key.encode() if isinstance(key, str) else key)
        except (ValueError, TypeError) as exc:
            raise TokenCryptoError("TOKEN_ENCRYPTION_KEY is not a valid Fernet key "
                                   "(44 URL-safe base64 characters).") from exc

    def encrypt(self, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return self._f.encrypt(value.encode("utf-8")).decode("ascii")

    def decrypt(self, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        try:
            return self._f.decrypt(value.encode("ascii")).decode("utf-8")
        except InvalidToken as exc:
            raise TokenCryptoError("A stored token cannot be decrypted (TOKEN_ENCRYPTION_KEY changed?). "
                                   "Reconnect the platform.") from exc
