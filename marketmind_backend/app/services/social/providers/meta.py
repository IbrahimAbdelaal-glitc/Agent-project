"""Meta: Facebook Pages + Instagram Professional (Instagram API with Facebook Login).

One Facebook Login gives a long-lived user token. /me/accounts returns the Pages the
user can manage, each with a Page access token and (if linked) its Instagram
Professional account. Personal Instagram accounts are not supported by Meta's API.

Endpoints (Graph API, version from FACEBOOK_GRAPH_VERSION, default v26.0):
  OAuth dialog   https://www.facebook.com/{v}/dialog/oauth
  Token          GET /oauth/access_token (code -> short-lived), fb_exchange_token -> long-lived (~60 days)
  Token check    GET /debug_token?input_token=...&access_token={app-id}|{app-secret}
  Pages          GET /me/accounts?fields=id,name,access_token,tasks,instagram_business_account{id,username}
  FB publish     POST /{page-id}/feed  message=...
  FB post        GET /{post-id}?fields=id,message,created_time,permalink_url,shares,
                     reactions.summary(total_count).limit(0),comments.summary(true).limit(0)
  FB comments    GET /{post-id}/comments?fields=id,message,created_time,from
  FB insights    GET /{post-id}/insights?metric=<one metric>   (names configured, see below)
  IG publish     POST /{ig-id}/media (image_url, caption) -> container; GET /{container}?fields=status_code;
                 POST /{ig-id}/media_publish creation_id=...
  IG media       GET /{media-id}?fields=id,caption,permalink,timestamp,like_count,comments_count,media_type
  IG comments    GET /{media-id}/comments?fields=id,text,timestamp,username
  IG insights    GET /{media-id}/insights?metric=<one metric>

Insight metric NAMES change over time (Meta replaced impressions with views in Nov 2025),
so they are configured, not hard-coded:
  FACEBOOK_POST_INSIGHT_METRICS="reach=<metric>,impressions=<metric>,clicks=<metric>"
  INSTAGRAM_MEDIA_INSIGHT_METRICS="reach=<metric>,impressions=<metric>,shares=<metric>"
Each metric is requested separately, so one renamed metric cannot break the others; a metric
Meta rejects is reported UNAVAILABLE with its error, never filled with 0.
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional
from urllib.parse import urlencode

import httpx

from .base import (MARKETMIND_METRICS, Account, Capability, HttpCaller, PostMetrics, ProviderError, PublishedPost)

GRAPH = "https://graph.facebook.com"
MAX_COMMENTS = 500


def _meta_error(resp: httpx.Response, body: Any) -> Optional[ProviderError]:
    err = body.get("error") if isinstance(body, dict) else None
    if not isinstance(err, dict):
        return None
    code, sub = err.get("code"), err.get("error_subcode")
    msg = err.get("message") or "error"
    if code == 190 or code == 102:
        return ProviderError("auth_expired", f"Meta: access token invalid or expired ({msg}). Reconnect.",
                             status=resp.status_code, platform_code=code)
    if code in (4, 17, 32, 613, 80001, 80002, 80004) or (code == 368):
        return ProviderError("rate_limited", f"Meta: rate limit / temporary block ({msg})",
                             status=resp.status_code, platform_code=code)
    if code == 10 or (isinstance(code, int) and 200 <= code <= 299):
        return ProviderError("permission_denied", f"Meta: missing permission ({msg})",
                             status=resp.status_code, platform_code=code)
    return ProviderError("api_error", f"Meta API error {code}/{sub}: {msg}", status=resp.status_code,
                         platform_code=code)


def parse_metric_map(spec: str) -> dict[str, str]:
    """'reach=post_x,impressions=post_y' -> {'reach': 'post_x', ...}; unknown MarketMind keys are ignored."""
    out = {}
    for part in (spec or "").split(","):
        if "=" in part:
            k, v = (x.strip() for x in part.split("=", 1))
            if k in MARKETMIND_METRICS and v:
                out[k] = v
    return out


class MetaOAuth:
    def __init__(self, app_id: str, app_secret: str, version: str, redirect_uri: str, scopes: str,
                 client: Optional[httpx.Client] = None, timeout: float = 20.0, config_id: str = "") -> None:
        if not app_id or not app_secret:
            raise ProviderError("not_configured", "META_APP_ID and META_APP_SECRET are not set.")
        self.app_id, self.app_secret, self.v = app_id, app_secret, version
        self.redirect_uri, self.scopes, self.config_id = redirect_uri, scopes, config_id
        self.http = HttpCaller("Meta", client, timeout, _meta_error)

    def authorization_url(self, state: str) -> str:
        q = {"client_id": self.app_id, "redirect_uri": self.redirect_uri, "state": state, "response_type": "code"}
        # Facebook Login for Business: a configuration (config_id) defines the permissions and replaces scope.
        if self.config_id:
            q["config_id"] = self.config_id
        else:
            q["scope"] = self.scopes
        return f"https://www.facebook.com/{self.v}/dialog/oauth?{urlencode(q)}"

    def exchange_code(self, code: str) -> dict[str, Any]:
        short, _ = self.http.read("GET", f"{GRAPH}/{self.v}/oauth/access_token", params={
            "client_id": self.app_id, "client_secret": self.app_secret, "redirect_uri": self.redirect_uri,
            "code": code})
        long, _ = self.http.read("GET", f"{GRAPH}/{self.v}/oauth/access_token", params={
            "grant_type": "fb_exchange_token", "client_id": self.app_id, "client_secret": self.app_secret,
            "fb_exchange_token": short["access_token"]})
        expires_at = None
        if long.get("expires_in"):
            expires_at = (datetime.now(timezone.utc) + timedelta(seconds=int(long["expires_in"]))).isoformat()
        return {"user_token": long["access_token"], "expires_at": expires_at}

    def debug_token(self, token: str) -> dict[str, Any]:
        body, _ = self.http.read("GET", f"{GRAPH}/{self.v}/debug_token", params={
            "input_token": token, "access_token": f"{self.app_id}|{self.app_secret}"})
        return body.get("data", {})

    def user(self, user_token: str) -> dict[str, Any]:
        body, _ = self.http.read("GET", f"{GRAPH}/{self.v}/me", params={"fields": "id,name",
                                                                          "access_token": user_token})
        return body

    def pages(self, user_token: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        url, params = f"{GRAPH}/{self.v}/me/accounts", {
            "fields": "id,name,access_token,tasks,instagram_business_account{id,username}",
            "limit": 100, "access_token": user_token}
        for _ in range(10):                       # bounded pagination
            body, _ = self.http.read("GET", url, params=params)
            out.extend(body.get("data", []))
            nxt = (body.get("paging") or {}).get("next")
            if not nxt:
                break
            url, params = nxt, None
        return out


class FacebookPageProvider:
    platform = "facebook"
    capabilities = {Capability.IDENTITY, Capability.PUBLISH_TEXT, Capability.GET_POST, Capability.COMMENTS,
                    Capability.INSIGHTS, Capability.FIND_RECENT, Capability.VALIDATE_TOKEN}

    def __init__(self, page_id: str, page_token: str, version: str, metric_spec: str = "",
                 client: Optional[httpx.Client] = None, timeout: float = 20.0,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.page_id, self.token, self.v = page_id, page_token, version
        self.metric_map = parse_metric_map(metric_spec)
        self.http = HttpCaller("Facebook", client, timeout, _meta_error, sleep)

    def _p(self, **kw) -> dict[str, Any]:
        return {**kw, "access_token": self.token}

    def get_authenticated_account(self) -> Account:
        body, _ = self.http.read("GET", f"{GRAPH}/{self.v}/{self.page_id}", params=self._p(fields="id,name,link"))
        return Account(id=str(body["id"]), name=body.get("name", ""), type="facebook_page",
                       extra={"link": body.get("link")})

    def publish(self, text: str, media_url: Optional[str] = None) -> PublishedPost:
        if media_url:
            raise ProviderError("unsupported", "Facebook image posts are not implemented yet; remove the image "
                                "or publish text only.")
        body, _ = self.http.write("POST", f"{GRAPH}/{self.v}/{self.page_id}/feed", data=self._p(message=text))
        pid = str(body.get("id") or "")
        if not pid:
            raise ProviderError("outcome_unknown", "Facebook answered without a post id; verify on the Page.")
        permalink = None
        try:
            permalink = self.get_post(pid).get("permalink")
        except ProviderError:
            pass
        return PublishedPost(platform_post_id=pid, permalink=permalink, raw={"id": pid})

    def get_post(self, post_id: str) -> dict[str, Any]:
        body, _ = self.http.read("GET", f"{GRAPH}/{self.v}/{post_id}", params=self._p(
            fields="id,message,created_time,permalink_url,shares,"
                   "reactions.summary(total_count).limit(0),comments.summary(true).limit(0)"))
        return {"id": body.get("id"), "text": body.get("message"), "created_at": body.get("created_time"),
                "permalink": body.get("permalink_url"),
                "counts": {"reactions": ((body.get("reactions") or {}).get("summary") or {}).get("total_count"),
                           "comments": ((body.get("comments") or {}).get("summary") or {}).get("total_count"),
                           "shares": (body.get("shares") or {}).get("count", 0 if "shares" not in body else None)}}

    def get_comments(self, post_id: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        url, params = f"{GRAPH}/{self.v}/{post_id}/comments", self._p(fields="id,message,created_time,from",
                                                                      limit=100, filter="stream")
        while url and len(out) < MAX_COMMENTS:
            body, _ = self.http.read("GET", url, params=params)
            for c in body.get("data", []):
                if c.get("message"):
                    out.append({"platform_comment_id": str(c["id"]), "text": c["message"],
                                "created_at": c.get("created_time"),
                                "author": (c.get("from") or {}).get("name")})
            url, params = (body.get("paging") or {}).get("next"), None
        return out[:MAX_COMMENTS]

    def get_insights(self, post_id: str) -> PostMetrics:
        post = self.get_post(post_id)
        counts = post["counts"]
        values: dict[str, int] = {}
        raw: dict[str, Any] = {"post_fields": counts, "insights": {}}
        if counts.get("reactions") is not None:
            values["likes"] = int(counts["reactions"])          # Facebook: total reactions
        if counts.get("comments") is not None:
            values["comments"] = int(counts["comments"])
        if counts.get("shares") is not None:
            values["shares"] = int(counts["shares"])
        for mm_key, metric in self.metric_map.items():
            try:
                body, _ = self.http.read("GET", f"{GRAPH}/{self.v}/{post_id}/insights",
                                         params=self._p(metric=metric))
                data = body.get("data") or []
                value = (data[0].get("values") or [{}])[-1].get("value") if data else None
                raw["insights"][metric] = value
                if isinstance(value, (int, float)):
                    values[mm_key] = int(value)
            except ProviderError as exc:
                raw["insights"][metric] = {"error": str(exc)}
        unavailable = [m for m in MARKETMIND_METRICS if m not in values]
        return PostMetrics(values=values, unavailable=unavailable, raw=raw)

    def probe_metrics(self, post_id: str, candidates: list[str]) -> dict[str, Any]:
        """Asks Meta for each candidate insight metric on a real post; reports value or Meta's error.
        Used once during setup to choose FACEBOOK_POST_INSIGHT_METRICS (names change over time)."""
        out: dict[str, Any] = {}
        for metric in candidates[:20]:
            try:
                body, _ = self.http.read("GET", f"{GRAPH}/{self.v}/{post_id}/insights", params=self._p(metric=metric))
                data = body.get("data") or []
                out[metric] = {"ok": True, "value": (data[0].get("values") or [{}])[-1].get("value") if data else None,
                               "period": data[0].get("period") if data else None}
            except ProviderError as exc:
                out[metric] = {"ok": False, "error": str(exc)[:200]}
        return out

    def find_recent_post(self, text: str, since_iso: str) -> Optional[str]:
        body, _ = self.http.read("GET", f"{GRAPH}/{self.v}/{self.page_id}/posts",
                                 params=self._p(fields="id,message,created_time", limit=25))
        for p in body.get("data", []):
            if (p.get("message") or "").strip() == text.strip() and (p.get("created_time") or "") >= since_iso[:19]:
                return str(p["id"])
        return None


class InstagramProvider:
    platform = "instagram"
    capabilities = {Capability.IDENTITY, Capability.PUBLISH_IMAGE, Capability.GET_POST, Capability.COMMENTS,
                    Capability.INSIGHTS, Capability.FIND_RECENT, Capability.VALIDATE_TOKEN}

    def __init__(self, ig_user_id: str, token: str, version: str, metric_spec: str = "",
                 client: Optional[httpx.Client] = None, timeout: float = 20.0,
                 sleep: Callable[[float], None] = time.sleep, container_wait_seconds: int = 90) -> None:
        self.ig, self.token, self.v = ig_user_id, token, version
        self.metric_map = parse_metric_map(metric_spec)
        self.http = HttpCaller("Instagram", client, timeout, _meta_error, sleep)
        self.sleep, self.wait = sleep, container_wait_seconds

    def _p(self, **kw) -> dict[str, Any]:
        return {**kw, "access_token": self.token}

    def get_authenticated_account(self) -> Account:
        body, _ = self.http.read("GET", f"{GRAPH}/{self.v}/{self.ig}", params=self._p(fields="id,username,name"))
        return Account(id=str(body["id"]), name=body.get("username", ""), type="instagram_business",
                       extra={"display_name": body.get("name")})

    def publish(self, text: str, media_url: Optional[str] = None) -> PublishedPost:
        if not media_url:
            raise ProviderError("invalid_input", "Instagram cannot publish text-only posts: add a public JPEG "
                                "image URL to the post first.")
        if not media_url.lower().startswith("https://"):
            raise ProviderError("invalid_input", "The Instagram image must be a public https:// URL.")
        # Step 1: container. Not a publish yet: safe to retry on any failure.
        body, _ = self.http.read("POST", f"{GRAPH}/{self.v}/{self.ig}/media",
                                 data=self._p(image_url=media_url, caption=text))
        container = str(body["id"])
        deadline = time.monotonic() + self.wait
        status = None
        while True:
            st, _ = self.http.read("GET", f"{GRAPH}/{self.v}/{container}", params=self._p(fields="status_code"))
            status = st.get("status_code")
            if status in ("FINISHED", "ERROR", "EXPIRED", "PUBLISHED") or time.monotonic() > deadline:
                break
            self.sleep(5)
        if status != "FINISHED":
            raise ProviderError("api_error", f"Instagram media container status {status}; nothing was published.")
        # Step 2: publish. From here an unclear result means the post may exist.
        pub, _ = self.http.write("POST", f"{GRAPH}/{self.v}/{self.ig}/media_publish",
                                 data=self._p(creation_id=container))
        media_id = str(pub.get("id") or "")
        if not media_id:
            raise ProviderError("outcome_unknown", "Instagram answered without a media id; verify on the account.")
        permalink = None
        try:
            permalink = self.get_post(media_id).get("permalink")
        except ProviderError:
            pass
        return PublishedPost(platform_post_id=media_id, permalink=permalink, raw={"id": media_id,
                                                                                 "container": container})

    def get_post(self, media_id: str) -> dict[str, Any]:
        body, _ = self.http.read("GET", f"{GRAPH}/{self.v}/{media_id}", params=self._p(
            fields="id,caption,permalink,timestamp,like_count,comments_count,media_type"))
        return {"id": body.get("id"), "text": body.get("caption"), "created_at": body.get("timestamp"),
                "permalink": body.get("permalink"),
                "counts": {"likes": body.get("like_count"), "comments": body.get("comments_count")}}

    def get_comments(self, media_id: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        url, params = f"{GRAPH}/{self.v}/{media_id}/comments", self._p(fields="id,text,timestamp,username", limit=50)
        while url and len(out) < MAX_COMMENTS:
            body, _ = self.http.read("GET", url, params=params)
            for c in body.get("data", []):
                if c.get("text"):
                    out.append({"platform_comment_id": str(c["id"]), "text": c["text"],
                                "created_at": c.get("timestamp"), "author": c.get("username")})
            url, params = (body.get("paging") or {}).get("next"), None
        return out[:MAX_COMMENTS]

    def get_insights(self, media_id: str) -> PostMetrics:
        post = self.get_post(media_id)
        values: dict[str, int] = {}
        raw: dict[str, Any] = {"media_fields": post["counts"], "insights": {}}
        if post["counts"].get("likes") is not None:      # may be hidden by the owner -> unavailable
            values["likes"] = int(post["counts"]["likes"])
        if post["counts"].get("comments") is not None:
            values["comments"] = int(post["counts"]["comments"])
        for mm_key, metric in self.metric_map.items():
            try:
                body, _ = self.http.read("GET", f"{GRAPH}/{self.v}/{media_id}/insights", params=self._p(metric=metric))
                data = body.get("data") or []
                value = None
                if data:
                    value = data[0].get("total_value", {}).get("value") if "total_value" in data[0] else \
                        (data[0].get("values") or [{}])[-1].get("value")
                raw["insights"][metric] = value
                if isinstance(value, (int, float)):
                    values[mm_key] = int(value)
            except ProviderError as exc:
                raw["insights"][metric] = {"error": str(exc)}
        unavailable = [m for m in MARKETMIND_METRICS if m not in values]
        return PostMetrics(values=values, unavailable=unavailable, raw=raw)

    def probe_metrics(self, media_id: str, candidates: list[str]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for metric in candidates[:20]:
            try:
                body, _ = self.http.read("GET", f"{GRAPH}/{self.v}/{media_id}/insights", params=self._p(metric=metric))
                data = body.get("data") or []
                value = None
                if data:
                    value = data[0].get("total_value", {}).get("value") if "total_value" in data[0] else \
                        (data[0].get("values") or [{}])[-1].get("value")
                out[metric] = {"ok": True, "value": value, "period": data[0].get("period") if data else None}
            except ProviderError as exc:
                out[metric] = {"ok": False, "error": str(exc)[:200]}
        return out

    def find_recent_post(self, text: str, since_iso: str) -> Optional[str]:
        body, _ = self.http.read("GET", f"{GRAPH}/{self.v}/{self.ig}/media",
                                 params=self._p(fields="id,caption,timestamp", limit=25))
        for m in body.get("data", []):
            if (m.get("caption") or "").strip() == text.strip() and (m.get("timestamp") or "") >= since_iso[:19]:
                return str(m["id"])
        return None
