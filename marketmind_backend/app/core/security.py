"""Authentication.

AUTH_MODE=dev (default, development only)
    The caller's identity comes from the X-User-Id header. This is NOT authentication: anyone can
    claim any id. It exists so the demo runs without accounts. Refused when APP_ENV=production.

AUTH_MODE=token
    Users log in with username + password (scrypt-hashed, per-user salt) and receive a signed,
    expiring bearer token (HMAC-SHA256 with AUTH_SECRET_KEY). The X-User-Id header is ignored, so
    nobody can read another user's campaigns by changing a header. Every protected endpoint derives
    the owner from the token; ownership is then checked on campaigns, posts, approvals, publishing
    and recommendations by the service layer.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import time
from typing import Optional

from .errors import AppError

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.@-]{3,64}$")


def hash_password(password: str, salt: Optional[bytes] = None) -> str:
    salt = salt or os.urandom(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)
    return f"scrypt${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, salt_b64, digest_b64 = stored.split("$")
        expected = hash_password(password, base64.b64decode(salt_b64)).split("$")[2]
        return hmac.compare_digest(expected, digest_b64)
    except (ValueError, TypeError):
        return False


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _unb64(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def issue_token(username: str, secret: str, ttl_seconds: int) -> str:
    payload = _b64(json.dumps({"sub": username, "exp": int(time.time()) + ttl_seconds}).encode())
    sig = _b64(hmac.new(secret.encode(), payload.encode(), hashlib.sha256).digest())
    return f"{payload}.{sig}"


def verify_token(token: str, secret: str) -> str:
    try:
        payload, sig = token.split(".")
    except ValueError as exc:
        raise AppError(401, "invalid_token", "Malformed token") from exc
    expected = _b64(hmac.new(secret.encode(), payload.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(expected, sig):
        raise AppError(401, "invalid_token", "Invalid token")
    data = json.loads(_unb64(payload))
    if data.get("exp", 0) < time.time():
        raise AppError(401, "token_expired", "Session expired; please log in again")
    return str(data["sub"])
