from __future__ import annotations

import re
from typing import Any, Optional

from fastapi import Header, Request

from app.core.errors import AppError
from app.core.security import verify_token
from app.orchestrator.service import MarketMindService

_OWNER_RE = re.compile(r"^[A-Za-z0-9_.@-]{1,64}$")


def get_service(request: Request) -> MarketMindService:
    return request.app.state.service


def get_owner(request: Request,
              authorization: Optional[str] = Header(default=None),
              x_user_id: str = Header(default="default", alias="X-User-Id")) -> str:
    """Resolve the caller.

    token mode: identity ONLY from a valid bearer token; X-User-Id is ignored.
    dev mode:   X-User-Id development identity (not authentication; disabled in production).
    """
    settings = request.app.state.service.settings
    if settings.auth_mode == "token":
        if not authorization or not authorization.lower().startswith("bearer "):
            raise AppError(401, "auth_required", "Log in to use this endpoint")
        return verify_token(authorization.split(" ", 1)[1].strip(), settings.auth_secret_key)
    if not _OWNER_RE.match(x_user_id):
        raise AppError(400, "bad_user_id", "X-User-Id may only contain letters, digits and _ . @ -")
    return x_user_id


def ok(data: Any) -> dict[str, Any]:
    return {"success": True, "data": data, "error": None}
