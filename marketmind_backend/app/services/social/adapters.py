"""Social publishing adapters.

SimulationAdapter: validates and records; never contacts a platform.
FacebookPagesAdapter: real Graph API call (POST /{page-id}/feed). Used only
when SOCIAL_SIMULATION_MODE=false, credentials are set, the post is approved
and the request carries confirm_live=true (checked by Agent 2).

Retries: only connection errors that happen before the request reaches the
server are retried. Timeouts are NOT retried, because the post may already
exist and a retry could publish it twice.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Optional, Protocol

import httpx

from app.core.config import Settings

log = logging.getLogger(__name__)

PLATFORM_TEXT_LIMITS = {"Facebook": 63206, "Instagram": 2200, "TikTok": 4000}   # TikTok photo description


@dataclass
class AdapterResult:
    ok: bool
    simulated: bool
    platform_post_id: Optional[str] = None
    response: dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None
    permalink: Optional[str] = None
    outcome_unknown: bool = False      # sent, but the platform's answer was lost: the post MAY exist
    error_kind: Optional[str] = None


class SocialAdapter(Protocol):
    name: str
    simulated: bool

    def publish(self, platform: str, text: str) -> AdapterResult: ...


def validate_text(platform: str, text: str) -> Optional[str]:
    if not text or not text.strip():
        return "Post text is empty."
    limit = PLATFORM_TEXT_LIMITS.get(platform)
    if limit is None:
        return f"Platform '{platform}' is not supported for execution."
    if len(text) > limit:
        return f"{platform} allows at most {limit} characters; this post has {len(text)}."
    return None


class SimulationAdapter:
    name = "simulation"
    simulated = True

    def publish(self, platform: str, text: str) -> AdapterResult:
        error = validate_text(platform, text)
        if error:
            return AdapterResult(ok=False, simulated=True, error=error)
        return AdapterResult(
            ok=True, simulated=True,
            response={"simulated": True, "note": "No request was sent to any social platform.",
                      "characters": len(text)},
        )


class FacebookPagesAdapter:
    name = "facebook_pages"
    simulated = False

    def __init__(self, settings: Settings, client: Optional[httpx.Client] = None) -> None:
        if not settings.facebook_page_id or not settings.facebook_page_access_token:
            raise ValueError("FACEBOOK_PAGE_ID and FACEBOOK_PAGE_ACCESS_TOKEN are required for live publishing.")
        self.page_id = settings.facebook_page_id
        self.token = settings.facebook_page_access_token
        self.url = f"https://graph.facebook.com/{settings.facebook_graph_version}/{self.page_id}/feed"
        self.client = client or httpx.Client(timeout=20)

    def publish(self, platform: str, text: str) -> AdapterResult:
        if platform != "Facebook":
            return AdapterResult(ok=False, simulated=False, error="FacebookPagesAdapter only publishes to Facebook.")
        error = validate_text(platform, text)
        if error:
            return AdapterResult(ok=False, simulated=False, error=error)
        for attempt in range(3):
            try:
                resp = self.client.post(self.url, data={"message": text, "access_token": self.token})
                break
            except httpx.ConnectError as exc:  # request never reached the server: safe to retry
                if attempt == 2:
                    return AdapterResult(ok=False, simulated=False, error=f"Connection failed: {exc}")
                time.sleep(1.5 * (attempt + 1))
            except httpx.HTTPError as exc:  # timeout etc.: outcome unknown, do not retry
                return AdapterResult(ok=False, simulated=False, outcome_unknown=True, error_kind="outcome_unknown",
                                     error=f"{exc.__class__.__name__}: outcome unknown, check the Page before retrying")
        try:
            body = resp.json()
        except ValueError:
            body = {"raw": resp.text[:500]}
        if resp.status_code == 200 and isinstance(body, dict) and body.get("id"):
            return AdapterResult(ok=True, simulated=False, platform_post_id=str(body["id"]), response=body)
        message = body.get("error", {}).get("message") if isinstance(body, dict) else None
        return AdapterResult(ok=False, simulated=False, response=body,
                             error=f"Facebook API HTTP {resp.status_code}: {message or 'unknown error'}")


def live_adapter_for(platform: str, settings: Settings) -> SocialAdapter:
    if platform == "Facebook":
        return FacebookPagesAdapter(settings)
    raise ValueError(f"Live publishing is not implemented for {platform}.")


class ProviderAdapter:
    """Bridges a connected platform provider (app/services/social/providers) to Agent 2."""
    simulated = False

    def __init__(self, provider) -> None:
        self.provider = provider
        self.name = f"{provider.platform}_api"

    def publish(self, platform: str, text: str, media_url: Optional[str] = None) -> AdapterResult:
        from app.services.social.providers.base import ProviderError
        error = validate_text(platform, text)
        if error:
            return AdapterResult(ok=False, simulated=False, error=error, error_kind="invalid_input")
        try:
            out = self.provider.publish(text, media_url=media_url)
        except ProviderError as exc:
            return AdapterResult(ok=False, simulated=False, error=str(exc), error_kind=exc.kind,
                                 outcome_unknown=exc.kind == "outcome_unknown", response=exc.as_dict())
        return AdapterResult(ok=True, simulated=False, platform_post_id=out.platform_post_id,
                             permalink=out.permalink, response={"id": out.platform_post_id,
                                                                "permalink": out.permalink})
