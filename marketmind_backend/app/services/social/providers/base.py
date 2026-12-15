"""Shared pieces for the real platform providers.

Each provider declares the capabilities its official API supports. Unsupported
operations raise ProviderError(kind="unsupported"): they are never faked.

HTTP rules (one place, used by every provider):
  * Reads (GET) are retried on connection errors and HTTP 5xx, at most 2 extra times.
  * Writes (publish) are retried ONLY on connect errors (the request never reached the
    server). A timeout or a dropped connection after sending raises kind="outcome_unknown":
    the post may exist, so the caller must verify before any retry.
  * HTTP 429 / platform rate-limit codes raise kind="rate_limited" with retry_after when known.
  * Token errors raise kind="auth_expired"; missing permissions raise kind="permission_denied".
Secrets never appear in error messages (query strings are not echoed).
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Optional

import httpx

log = logging.getLogger(__name__)


class Capability(str, Enum):
    IDENTITY = "identity"
    PUBLISH_TEXT = "publish_text"
    PUBLISH_IMAGE = "publish_image"
    GET_POST = "get_post"
    COMMENTS = "comments"
    INSIGHTS = "insights"
    FIND_RECENT = "find_recent_post"      # used to verify an unknown publishing outcome
    REFRESH_TOKEN = "refresh_token"
    VALIDATE_TOKEN = "validate_token"


class ProviderError(Exception):
    """kind: auth_expired | permission_denied | rate_limited | api_error | network | outcome_unknown |
    unsupported | invalid_input | not_configured"""

    def __init__(self, kind: str, message: str, *, status: Optional[int] = None,
                 retry_after: Optional[float] = None, platform_code: Optional[Any] = None) -> None:
        super().__init__(message)
        self.kind, self.status, self.retry_after, self.platform_code = kind, status, retry_after, platform_code

    def as_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "message": str(self), "status": self.status,
                "retry_after": self.retry_after, "platform_code": self.platform_code}


@dataclass
class Account:
    id: str
    name: str
    type: str                     # facebook_page | instagram_business
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class PublishedPost:
    platform_post_id: str
    permalink: Optional[str]
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class PostMetrics:
    """values: MarketMind metric -> int. unavailable: metrics the platform did not provide (never 0-filled)."""
    values: dict[str, int]
    unavailable: list[str]
    raw: dict[str, Any] = field(default_factory=dict)


MARKETMIND_METRICS = ("likes", "comments", "shares", "reach", "impressions", "clicks", "conversions")


class HttpCaller:
    def __init__(self, platform: str, client: Optional[httpx.Client] = None, timeout: float = 20.0,
                 error_mapper: Optional[Callable[[httpx.Response, Any], Optional[ProviderError]]] = None,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.platform = platform
        self.client = client or httpx.Client(timeout=timeout)
        self.error_mapper = error_mapper
        self.sleep = sleep

    @staticmethod
    def _body(resp: httpx.Response) -> Any:
        try:
            return resp.json()
        except ValueError:
            return {"raw": resp.text[:300]}

    def _check(self, resp: httpx.Response) -> Any:
        body = self._body(resp)
        if 200 <= resp.status_code < 300:
            return body
        if self.error_mapper:
            mapped = self.error_mapper(resp, body)
            if mapped:
                raise mapped
        retry_after = resp.headers.get("retry-after") or resp.headers.get("x-rate-limit-reset")
        if resp.status_code == 429:
            raise ProviderError("rate_limited", f"{self.platform}: rate limit reached", status=429,
                                retry_after=_float(retry_after))
        if resp.status_code == 401:
            raise ProviderError("auth_expired", f"{self.platform}: access token rejected; reconnect the account",
                                status=401)
        if resp.status_code == 403:
            raise ProviderError("permission_denied", f"{self.platform}: permission denied (HTTP 403)", status=403)
        raise ProviderError("api_error", f"{self.platform}: HTTP {resp.status_code}", status=resp.status_code)

    def read(self, method: str, url: str, **kw) -> tuple[Any, httpx.Response]:
        last: Optional[Exception] = None
        for attempt in range(3):
            try:
                resp = self.client.request(method, url, **kw)
            except httpx.HTTPError as exc:
                last = exc
                self.sleep(0.5 * (attempt + 1))
                continue
            if resp.status_code >= 500 and attempt < 2:
                self.sleep(0.5 * (attempt + 1))
                continue
            return self._check(resp), resp
        raise ProviderError("network", f"{self.platform}: network error ({type(last).__name__})")

    def write(self, method: str, url: str, **kw) -> tuple[Any, httpx.Response]:
        for attempt in range(3):
            try:
                resp = self.client.request(method, url, **kw)
                break
            except httpx.ConnectError as exc:      # never reached the server: safe to retry
                if attempt == 2:
                    raise ProviderError("network", f"{self.platform}: could not connect ({type(exc).__name__})")
                self.sleep(1.0 * (attempt + 1))
            except httpx.HTTPError as exc:         # sent, but no answer: the post may exist
                raise ProviderError("outcome_unknown", f"{self.platform}: {type(exc).__name__} after sending; "
                                    "the post may have been created. Verify before retrying.")
        if resp.status_code >= 500:
            raise ProviderError("outcome_unknown", f"{self.platform}: HTTP {resp.status_code} after sending; "
                                "the post may have been created. Verify before retrying.", status=resp.status_code)
        return self._check(resp), resp


def _float(v: Optional[str]) -> Optional[float]:
    try:
        return float(v) if v is not None else None
    except ValueError:
        return None


def unsupported(platform: str, what: str) -> ProviderError:
    return ProviderError("unsupported", f"{platform}: {what} is not available through the official API "
                         "with the access this app has.")
