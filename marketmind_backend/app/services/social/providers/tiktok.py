"""TikTok: Login Kit for Desktop (OAuth v2 + PKCE), Content Posting API (photo posts), Display API.

Official endpoints (TikTok for Developers docs, checked 2026-12-15):
  Authorize      https://www.tiktok.com/v2/auth/authorize/  (client_key, scope, response_type=code,
                 redirect_uri, state, code_challenge, code_challenge_method=S256)
                 Desktop apps: redirect host must be localhost/127.0.0.1 with a port; PKCE required and
                 the code challenge is the HEX encoding of SHA-256(code_verifier) (not base64url).
  Token          POST https://open.tiktokapis.com/v2/oauth/token/  (form-encoded)
                 access_token valid 24 h, refresh_token valid 365 days (may rotate on refresh).
  Revoke         POST https://open.tiktokapis.com/v2/oauth/revoke/
  Creator info   POST /v2/post/publish/creator_info/query/   (scope video.publish; call before every post)
  Photo post     POST /v2/post/publish/content/init/  media_type=PHOTO, post_mode=DIRECT_POST,
                 source_info.source=PULL_FROM_URL, photo_images=[urls on a VERIFIED domain/URL prefix]
  Status         POST /v2/post/publish/status/fetch/  {publish_id} -> PUBLISH_COMPLETE | FAILED | PROCESSING_*
  Video list     POST /v2/video/list/?fields=...      (scope video.list; PUBLIC posts only)
  User info      GET  /v2/user/info/?fields=open_id,display_name,avatar_url  (scope user.info.basic)

Limits that MarketMind reports honestly instead of hiding:
  * Unaudited apps can post only to PRIVATE accounts, and posts are private (SELF_ONLY).
  * Private posts get no public post id and are not returned by the video list, so their
    metrics are UNAVAILABLE (never 0). Public posts (after TikTok's audit) get real counts.
  * There is no comments API for this access level: comments are unsupported.
  * Photos must be JPG/JPEG/WEBP (PNG is rejected by TikTok).
"""

from __future__ import annotations

import hashlib
import secrets
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional
from urllib.parse import urlencode

import httpx

from .base import (MARKETMIND_METRICS, Account, Capability, HttpCaller, PostMetrics, ProviderError, PublishedPost,
                   unsupported)

AUTH_URL = "https://www.tiktok.com/v2/auth/authorize/"
API = "https://open.tiktokapis.com"
PHOTO_EXTENSIONS = (".jpg", ".jpeg", ".webp")
VIDEO_FIELDS = "id,title,video_description,create_time,share_url,like_count,comment_count,share_count,view_count"
DESCRIPTION_LIMIT = 4000
TITLE_LIMIT = 90

_AUTH_CODES = {"access_token_invalid", "invalid_token", "token_expired", "invalid_grant"}
_PERMISSION_CODES = {"scope_not_authorized", "scope_permission_missed"}
_RATE_CODES = {"rate_limit_exceeded"}
_FRIENDLY = {
    "unaudited_client_can_only_post_to_private_accounts":
        "TikTok only lets unaudited apps post to PRIVATE accounts. In the TikTok app: Profile → Settings and "
        "privacy → Privacy → turn on 'Private account', then try again.",
    "url_ownership_unverified":
        "TikTok has not verified the photo URL. Use a photo under the URL prefix verified in the TikTok "
        "developer portal (TIKTOK_MEDIA_URL_PREFIX).",
    "privacy_level_option_mismatch":
        "The privacy level is not allowed for this account (TikTok creator_info).",
    "spam_risk_too_many_posts": "TikTok's daily post limit for this account was reached. Try again tomorrow.",
    "spam_risk_user_banned_from_posting": "TikTok does not allow this account to post right now.",
    "reached_active_user_cap": "The app reached TikTok's daily limit of posting users.",
}


def pkce_pair() -> tuple[str, str]:
    """(code_verifier, code_challenge) for TikTok desktop: challenge = hex(SHA-256(verifier))."""
    verifier = secrets.token_urlsafe(64)[:96]           # 43-128 unreserved characters
    return verifier, hashlib.sha256(verifier.encode("ascii")).hexdigest()


def _tiktok_error(resp: httpx.Response, body: Any) -> Optional[ProviderError]:
    """Maps TikTok's {error:{code,message,log_id}} (and OAuth's {error, error_description}) to ProviderError."""
    code, msg = None, ""
    if isinstance(body, dict):
        err = body.get("error")
        if isinstance(err, dict):
            code, msg = err.get("code"), err.get("message") or ""
        elif isinstance(err, str):                       # OAuth endpoints
            code, msg = err, body.get("error_description") or ""
    if not code or code == "ok":
        return None
    text = _FRIENDLY.get(code, f"TikTok error {code}: {msg}".strip())
    if code in _AUTH_CODES:
        return ProviderError("auth_expired", f"TikTok: access token invalid or expired ({code}). Reconnect.",
                             status=resp.status_code, platform_code=code)
    if code in _PERMISSION_CODES or code == "unaudited_client_can_only_post_to_private_accounts":
        return ProviderError("permission_denied", f"TikTok: {text}", status=resp.status_code, platform_code=code)
    if code in _RATE_CODES:
        return ProviderError("rate_limited", "TikTok: rate limit reached", status=resp.status_code,
                             platform_code=code)
    if code in ("url_ownership_unverified", "invalid_param", "privacy_level_option_mismatch"):
        return ProviderError("invalid_input", f"TikTok: {text}", status=resp.status_code, platform_code=code)
    return ProviderError("api_error", f"TikTok: {text}", status=resp.status_code, platform_code=code)


def _ok(resp: httpx.Response, body: Any) -> Any:
    """TikTok sometimes answers HTTP 200 with error.code != 'ok' (e.g. creator_info spam limits)."""
    mapped = _tiktok_error(resp, body)
    if mapped:
        raise mapped
    return body


def _expiry(seconds: Any) -> Optional[str]:
    try:
        return (datetime.now(timezone.utc) + timedelta(seconds=int(seconds))).isoformat(timespec="seconds")
    except (TypeError, ValueError):
        return None


class TikTokOAuth:
    def __init__(self, client_key: str, client_secret: str, redirect_uri: str, scopes: str,
                 client: Optional[httpx.Client] = None, timeout: float = 20.0) -> None:
        if not client_key or not client_secret:
            raise ProviderError("not_configured", "TIKTOK_CLIENT_KEY and TIKTOK_CLIENT_SECRET are not set.")
        self.key, self.secret, self.redirect_uri, self.scopes = client_key, client_secret, redirect_uri, scopes
        self.http = HttpCaller("TikTok", client, timeout, _tiktok_error)

    def authorization_url(self, state: str, code_challenge: str) -> str:
        q = {"client_key": self.key, "scope": self.scopes, "response_type": "code", "redirect_uri": self.redirect_uri,
             "state": state, "code_challenge": code_challenge, "code_challenge_method": "S256"}
        return f"{AUTH_URL}?{urlencode(q)}"

    def _token(self, data: dict[str, str]) -> dict[str, Any]:
        body, resp = self.http.read("POST", f"{API}/v2/oauth/token/", data=data,
                                    headers={"Content-Type": "application/x-www-form-urlencoded"})
        body = _ok(resp, body)
        if not body.get("access_token"):
            raise ProviderError("api_error", "TikTok returned no access token.")
        return {"access_token": body["access_token"], "refresh_token": body.get("refresh_token"),
                "open_id": body.get("open_id"),
                "scopes": sorted(s for s in (body.get("scope") or "").split(",") if s),
                "expires_at": _expiry(body.get("expires_in")),
                "refresh_expires_at": _expiry(body.get("refresh_expires_in"))}

    def exchange_code(self, code: str, code_verifier: str) -> dict[str, Any]:
        return self._token({"client_key": self.key, "client_secret": self.secret, "code": code,
                            "grant_type": "authorization_code", "redirect_uri": self.redirect_uri,
                            "code_verifier": code_verifier})

    def refresh(self, refresh_token: str) -> dict[str, Any]:
        return self._token({"client_key": self.key, "client_secret": self.secret, "grant_type": "refresh_token",
                            "refresh_token": refresh_token})

    def revoke(self, access_token: str) -> None:
        self.http.read("POST", f"{API}/v2/oauth/revoke/", data={"client_key": self.key,
                                                                "client_secret": self.secret, "token": access_token},
                       headers={"Content-Type": "application/x-www-form-urlencoded"})


class TikTokProvider:
    platform = "tiktok"
    capabilities = {Capability.IDENTITY, Capability.PUBLISH_IMAGE, Capability.GET_POST, Capability.INSIGHTS,
                    Capability.FIND_RECENT, Capability.REFRESH_TOKEN, Capability.VALIDATE_TOKEN}

    def __init__(self, open_id: str, token: str, media_url_prefix: str = "", privacy_level: str = "SELF_ONLY",
                 client: Optional[httpx.Client] = None, timeout: float = 20.0,
                 sleep: Callable[[float], None] = time.sleep, publish_wait_seconds: int = 90) -> None:
        self.open_id, self.token = open_id, token
        self.prefix, self.privacy = media_url_prefix.strip(), (privacy_level or "SELF_ONLY").upper()
        self.http = HttpCaller("TikTok", client, timeout, _tiktok_error, sleep)
        self.sleep, self.wait = sleep, publish_wait_seconds

    def _h(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}", "Content-Type": "application/json; charset=UTF-8"}

    def _post(self, path: str, payload: dict[str, Any], params: Optional[dict] = None) -> dict[str, Any]:
        body, resp = self.http.read("POST", f"{API}{path}", json=payload, params=params, headers=self._h())
        return _ok(resp, body).get("data") or {}

    # ---------- identity ----------

    def creator_info(self) -> dict[str, Any]:
        return self._post("/v2/post/publish/creator_info/query/", {})

    def get_authenticated_account(self) -> Account:
        info = self.creator_info()
        name = info.get("creator_username") or info.get("creator_nickname") or self.open_id
        return Account(id=self.open_id, name=name, type="tiktok_creator",
                       extra={"nickname": info.get("creator_nickname"),
                              "privacy_level_options": info.get("privacy_level_options") or []})

    # ---------- publishing (photo posts) ----------

    def check_media_url(self, media_url: Optional[str]) -> str:
        if not media_url:
            raise ProviderError("invalid_input", "TikTok cannot publish text-only posts: add a JPG or WEBP photo "
                                "URL from your verified site to the post first.")
        url = media_url.strip()
        if not url.lower().startswith("https://"):
            raise ProviderError("invalid_input", "The TikTok photo must be a public https:// URL.")
        if not url.lower().split("?")[0].endswith(PHOTO_EXTENSIONS):
            raise ProviderError("invalid_input", "TikTok photo posts accept JPG, JPEG or WEBP only (PNG is rejected).")
        if not self.prefix:
            raise ProviderError("not_configured", "TIKTOK_MEDIA_URL_PREFIX is not set: TikTok only pulls photos "
                                "from a URL prefix you verified in its developer portal.")
        if not url.startswith(self.prefix):
            raise ProviderError("invalid_input", f"The photo must be under your verified TikTok URL prefix "
                                f"({self.prefix}).")
        return url

    def publish(self, text: str, media_url: Optional[str] = None) -> PublishedPost:
        url = self.check_media_url(media_url)
        if len(text) > DESCRIPTION_LIMIT:
            raise ProviderError("invalid_input", f"TikTok descriptions allow at most {DESCRIPTION_LIMIT} characters.")
        # Required before every direct post: the allowed privacy levels depend on the account.
        info = self.creator_info()
        options = info.get("privacy_level_options") or []
        if self.privacy not in options:
            raise ProviderError("invalid_input", f"TikTok does not allow privacy level {self.privacy} for this "
                                f"account (allowed: {', '.join(options) or 'none'}). For an unaudited app, set the "
                                "TikTok account to Private and use SELF_ONLY.")
        title = text.strip().splitlines()[0][:TITLE_LIMIT] if text.strip() else ""
        payload = {
            "post_info": {"title": title, "description": text, "privacy_level": self.privacy,
                          "disable_comment": bool(info.get("comment_disabled")), "auto_add_music": True,
                          "brand_content_toggle": False, "brand_organic_toggle": False},
            "source_info": {"source": "PULL_FROM_URL", "photo_cover_index": 0, "photo_images": [url]},
            "post_mode": "DIRECT_POST", "media_type": "PHOTO",
        }
        # From here the request may create a post: a lost answer is "outcome unknown", never a retry.
        body, resp = self.http.write("POST", f"{API}/v2/post/publish/content/init/", json=payload, headers=self._h())
        publish_id = (_ok(resp, body).get("data") or {}).get("publish_id")
        if not publish_id:
            raise ProviderError("outcome_unknown", "TikTok answered without a publish_id; check the account before "
                                "retrying.")
        status, data = self._wait_for(publish_id)
        if status == "FAILED":
            raise ProviderError("api_error", f"TikTok could not publish the photo: {data.get('fail_reason') or 'failed'}. "
                                "Nothing was posted.", platform_code=data.get("fail_reason"))
        if status != "PUBLISH_COMPLETE":
            raise ProviderError("outcome_unknown", f"TikTok is still processing the post (status {status}, publish_id "
                                f"{publish_id}). Check the TikTok app, then use 'Verify on platform'.")
        ids = [str(i) for i in (data.get("publicaly_available_post_id") or [])]   # TikTok's spelling
        permalink = None
        if ids and info.get("creator_username"):
            permalink = f"https://www.tiktok.com/@{info['creator_username']}/photo/{ids[0]}"
        # Private (SELF_ONLY) posts have no public post id: keep TikTok's publish_id as the reference.
        return PublishedPost(platform_post_id=ids[0] if ids else f"publish:{publish_id}", permalink=permalink,
                             raw={"publish_id": publish_id, "status": status, "public_post_ids": ids,
                                  "privacy_level": self.privacy})

    def _wait_for(self, publish_id: str) -> tuple[str, dict[str, Any]]:
        deadline = time.monotonic() + self.wait
        while True:
            data = self.publish_status(publish_id)
            status = data.get("status") or "UNKNOWN"
            if status in ("PUBLISH_COMPLETE", "FAILED") or time.monotonic() > deadline:
                return status, data
            self.sleep(5)                                 # status/fetch allows 30 requests per minute

    def publish_status(self, publish_id: str) -> dict[str, Any]:
        return self._post("/v2/post/publish/status/fetch/", {"publish_id": publish_id})

    # ---------- reading ----------

    def list_videos(self, max_pages: int = 5) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        cursor = None
        for _ in range(max_pages):
            payload: dict[str, Any] = {"max_count": 20}
            if cursor:
                payload["cursor"] = cursor
            data = self._post("/v2/video/list/", payload, params={"fields": VIDEO_FIELDS})
            out.extend(data.get("videos") or [])
            if not data.get("has_more"):
                break
            cursor = data.get("cursor")
        return out

    def _video(self, post_id: str) -> dict[str, Any]:
        if post_id.startswith("publish:"):
            raise ProviderError("unsupported", "This TikTok post is private (SELF_ONLY), so TikTok gives no public "
                                "post id and its API does not return it. Its data is unavailable until it is public.")
        data = self._post("/v2/video/query/", {"filters": {"video_ids": [post_id]}}, params={"fields": VIDEO_FIELDS})
        videos = data.get("videos") or []
        if not videos:
            raise ProviderError("api_error", "TikTok did not return this post (it may be private or deleted).")
        return videos[0]

    def get_post(self, post_id: str) -> dict[str, Any]:
        v = self._video(post_id)
        return {"id": str(v.get("id")), "text": v.get("video_description") or v.get("title"),
                "created_at": datetime.fromtimestamp(v["create_time"], timezone.utc).isoformat()
                if v.get("create_time") else None,
                "permalink": v.get("share_url"),
                "counts": {k: v.get(k) for k in ("like_count", "comment_count", "share_count", "view_count")}}

    def get_comments(self, post_id: str) -> list[dict[str, Any]]:
        raise unsupported("TikTok", "reading comments")

    def get_insights(self, post_id: str) -> PostMetrics:
        values: dict[str, int] = {}
        raw: dict[str, Any] = {}
        try:
            v = self._video(post_id)
        except ProviderError as exc:
            if exc.kind not in ("unsupported", "api_error"):
                raise
            return PostMetrics(values={}, unavailable=list(MARKETMIND_METRICS), raw={"reason": str(exc)})
        raw["video_fields"] = {k: v.get(k) for k in ("like_count", "comment_count", "share_count", "view_count")}
        for mm, field_name in (("likes", "like_count"), ("comments", "comment_count"), ("shares", "share_count"),
                               ("impressions", "view_count")):          # TikTok views ~ impressions
            if isinstance(v.get(field_name), (int, float)):
                values[mm] = int(v[field_name])
        return PostMetrics(values=values, unavailable=[m for m in MARKETMIND_METRICS if m not in values], raw=raw)

    def find_recent_post(self, text: str, since_iso: str) -> Optional[str]:
        """Public posts only (the video list does not return private posts). For private posting the search
        cannot prove absence, so it is reported unsupported and the user checks the TikTok app instead."""
        if self.privacy == "SELF_ONLY":
            raise unsupported("TikTok", "searching private posts")
        since = datetime.fromisoformat(since_iso.replace("Z", "+00:00")).timestamp()
        for v in self.list_videos(max_pages=2):
            desc = (v.get("video_description") or v.get("title") or "").strip()
            if desc == text.strip() and (v.get("create_time") or 0) >= since:
                return str(v["id"])
        return None
