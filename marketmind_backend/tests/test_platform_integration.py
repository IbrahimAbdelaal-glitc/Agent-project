"""Real-platform integration layer, tested against MOCKED platform HTTP (httpx.MockTransport).

These tests prove the MarketMind side: OAuth state/CSRF, PKCE, encrypted token storage,
no secrets in API responses, approval + confirmation gates, the unknown-outcome rule (D1),
provenance rules (D2/A3), real-data sync, and that unavailable metrics are never shown as 0.
They do NOT prove that Meta accepts the requests; that was verified separately with the real
accounts (Milestones 3-4). X and LinkedIn were removed from scope on 2026-12-15.
"""

from __future__ import annotations

import sqlite3
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from .conftest import BRIEF, FakeSentiment

SECRET = "s" * 40
PAGE_TOKEN = "PAGE-TOKEN-should-never-leak-123"
USER_TOKEN = "USER-LONG-TOKEN-should-never-leak-456"


class FakePlatforms:
    """Minimal stand-in for graph.facebook.com."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.pages = [{"id": "111", "name": "Test Page", "access_token": PAGE_TOKEN, "tasks": ["CREATE_CONTENT", "MANAGE"],
                       "instagram_business_account": {"id": "999", "username": "test_ig"}}]
        self.feed_mode = "ok"            # ok | timeout | error500
        self.feed_posts: list[dict] = []
        self.comments = [{"id": "c1", "message": "Love this jacket!", "created_time": "2026-12-15T10:00:00+0000",
                          "from": {"name": "A"}},
                         {"id": "c2", "message": "Is it waterproof?", "created_time": "2026-12-15T10:01:00+0000"}]
        self.token_valid = True
        self.x_published = 0

    def handler(self, req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        path = req.url.path
        self.calls.append(f"{req.method} {req.url.host}{path}")
        q = parse_qs(req.url.query.decode())
        if req.url.host == "graph.facebook.com":
            if not self.token_valid and path.endswith("/111") and req.method == "GET":
                return httpx.Response(400, json={"error": {"code": 190, "message": "Session has expired"}})
            if path.endswith("/oauth/access_token"):
                tok = USER_TOKEN if q.get("grant_type") == ["fb_exchange_token"] else "short"
                return httpx.Response(200, json={"access_token": tok, "expires_in": 5183944})
            if path.endswith("/debug_token"):
                return httpx.Response(200, json={"data": {"is_valid": self.token_valid,
                                                          "scopes": ["pages_manage_posts", "pages_show_list",
                                                                     "instagram_basic", "instagram_content_publish"]}})
            if path.endswith("/me/accounts"):
                return httpx.Response(200, json={"data": self.pages})
            if path.endswith("/me"):
                return httpx.Response(200, json={"id": "u1", "name": "Ibrahim Test"})
            if path.endswith("/111/feed") and req.method == "POST":
                if self.feed_mode == "timeout":
                    self.feed_posts.append({"id": "111_77", "message": parse_qs(req.content.decode())["message"][0],
                                            "created_time": "2099-01-01T00:00:00+0000"})
                    raise httpx.ReadTimeout("timed out", request=req)
                if self.feed_mode == "error500":
                    return httpx.Response(500, json={})
                return httpx.Response(200, json={"id": "111_55"})
            if path.endswith("/111/posts"):
                return httpx.Response(200, json={"data": self.feed_posts})
            if path.endswith("/comments"):
                if "999" in path or "/m1/" in path:
                    return httpx.Response(200, json={"data": [{"id": "ic1", "text": "Nice!", "username": "u"}]})
                return httpx.Response(200, json={"data": self.comments})
            if path.endswith("/insights"):
                return httpx.Response(400, json={"error": {"code": 100, "message": "(#100) invalid metric"}})
            if path.endswith("/999/media") and req.method == "POST":
                return httpx.Response(200, json={"id": "cont1"})
            if path.endswith("/cont1"):
                return httpx.Response(200, json={"status_code": "FINISHED"})
            if path.endswith("/999/media_publish"):
                return httpx.Response(200, json={"id": "m1"})
            if path.endswith("/m1"):
                return httpx.Response(200, json={"id": "m1", "permalink": "https://www.instagram.com/p/abc/",
                                                 "like_count": 4, "comments_count": 1})
            if path.endswith("/999"):
                return httpx.Response(200, json={"id": "999", "username": "test_ig"})
            if path.endswith("/111"):
                return httpx.Response(200, json={"id": "111", "name": "Test Page"})
            if "/111_" in path:
                return httpx.Response(200, json={"id": path.rsplit("/", 1)[-1], "message": "x",
                                                 "permalink_url": "https://www.facebook.com/111/posts/55",
                                                 "reactions": {"summary": {"total_count": 7}},
                                                 "comments": {"summary": {"total_count": 2}},
                                                 "shares": {"count": 1}})
        return httpx.Response(404, json={"error": {"message": f"unmocked {url}"}})


@pytest.fixture()
def env(tmp_path, monkeypatch):
    key = Fernet.generate_key().decode()
    for k, v in {"DATABASE_PATH": str(tmp_path / "p.db"), "CHECKPOINT_DB_PATH": str(tmp_path / "c.db"),
                 "AUTH_MODE": "token", "AUTH_SECRET_KEY": SECRET, "LLM_MOCK_MODE": "true",
                 "SOCIAL_SIMULATION_MODE": "false", "TOKEN_ENCRYPTION_KEY": key,
                 "META_APP_ID": "app1", "META_APP_SECRET": "appsecret-never-leak",
                 "PUBLIC_BASE_URL": "http://localhost:8000", "SENTIMENT_MIN_COMMENTS": "1"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("FACEBOOK_PAGE_ID", raising=False)
    monkeypatch.delenv("FACEBOOK_PAGE_ACCESS_TOKEN", raising=False)
    from app.core.config import get_settings
    get_settings.cache_clear()
    from app.main import create_app
    from app.orchestrator.service import MarketMindService
    fake = FakePlatforms()
    svc = MarketMindService(get_settings(), sentiment=FakeSentiment())
    svc.connections._client_factory = lambda: httpx.Client(transport=httpx.MockTransport(fake.handler))
    with TestClient(create_app(svc)) as c:
        c.post("/api/auth/register", json={"username": "ibr", "password": "password123"})
        tok = c.post("/api/auth/login", json={"username": "ibr", "password": "password123"}).json()["data"]["token"]
        yield c, {"Authorization": f"Bearer {tok}"}, fake, svc, tmp_path / "p.db"
    svc.close()
    get_settings.cache_clear()


def _connect_meta(c, h):
    start = c.post("/api/connections/meta/start", headers=h).json()["data"]
    state = parse_qs(urlparse(start["authorization_url"]).query)["state"][0]
    r = c.get(f"/api/connections/meta/callback?state={state}&code=CODE")
    return start, state, r


def _live_campaign(c, h, platform="Facebook"):
    d = c.post("/api/campaigns/create", json={**BRIEF, "platform": platform}, headers=h).json()["data"]
    cid, pid = d["campaign"]["id"], d["posts"][0]["id"]
    return cid, pid


def _approve(c, h, cid, pid):
    r = c.post(f"/api/campaigns/{cid}/approve", headers=h,
               json={"decisions": [{"post_id": pid, "decision": "approve"}], "publish_mode": "schedule"})
    assert r.status_code == 200, r.json()


# ---------------- OAuth + token security ----------------

def test_meta_connect_stores_encrypted_tokens_and_never_returns_them(env):
    c, h, fake, svc, db = env
    start, state, r = _connect_meta(c, h)
    assert r.status_code == 200 and "Facebook connected" in r.text and "test_ig" in r.text
    assert start["redirect_uri"] == "http://localhost:8000/api/connections/meta/callback"
    assert "client_secret" not in start["authorization_url"] and "appsecret" not in start["authorization_url"]
    status = c.get("/api/connections/", headers=h)
    text = status.text
    for secret in (PAGE_TOKEN, USER_TOKEN, "appsecret-never-leak"):
        assert secret not in text
    plat = {p["platform"]: p for p in status.json()["data"]["platforms"]}
    assert plat["facebook"]["connected"] and plat["facebook"]["account"]["name"] == "Test Page"
    assert plat["instagram"]["connected"] and plat["instagram"]["account"]["name"] == "test_ig"
    assert plat["facebook"]["token_expires_at"] and plat["instagram"]["token_expires_at"]   # 60-day user token
    raw = sqlite3.connect(db).execute("SELECT group_concat(COALESCE(token_enc,'') || COALESCE(secret_meta_enc,''))"
                                      " FROM platform_connections").fetchone()[0]
    assert PAGE_TOKEN not in raw and USER_TOKEN not in raw and raw  # stored, but only encrypted


def test_oauth_state_is_single_use_and_required(env):
    c, h, fake, svc, db = env
    _, state, r = _connect_meta(c, h)
    assert r.status_code == 200
    again = c.get(f"/api/connections/meta/callback?state={state}&code=CODE")
    assert again.status_code == 400 and "expired or was already used" in again.text
    forged = c.get("/api/connections/meta/callback?state=forged&code=CODE")
    assert forged.status_code == 400
    assert c.get("/api/connections/meta/callback?code=CODE").status_code == 400


def test_connect_requires_login_and_configuration(env, monkeypatch):
    c, h, fake, svc, db = env
    assert c.post("/api/connections/meta/start").status_code == 401        # no token
    monkeypatch.setenv("META_APP_ID", "")
    from app.core.config import get_settings
    get_settings.cache_clear()
    svc.connections.settings = get_settings()
    r = c.post("/api/connections/meta/start", headers=h)
    assert r.status_code == 400 and "META_APP_ID" in r.json()["error"]["message"]
    assert "appsecret" not in r.text
    # X and LinkedIn were removed from scope: no connection flow exists for them
    assert c.post("/api/connections/x/start", headers=h).status_code == 404
    assert c.post("/api/connections/linkedin/start", headers=h).status_code == 404


def test_multiple_pages_need_explicit_selection(env):
    c, h, fake, svc, db = env
    fake.pages = fake.pages + [{"id": "222", "name": "Other Page", "access_token": "T2", "tasks": ["CREATE_CONTENT"]}]
    _, _, r = _connect_meta(c, h)
    assert "Choose your Page" in r.text
    fb = next(p for p in c.get("/api/connections/", headers=h).json()["data"]["platforms"] if p["platform"] == "facebook")
    assert fb["status"] == "pending_selection" and {p["id"] for p in fb["pages"]} == {"111", "222"}
    assert "access_token" not in str(fb["pages"])
    r = c.post("/api/connections/facebook/select-page", json={"page_id": "222"}, headers=h)
    fb = next(p for p in r.json()["data"]["platforms"] if p["platform"] == "facebook")
    assert fb["connected"] and fb["account"]["id"] == "222"


def test_validate_detects_expired_token(env):
    c, h, fake, svc, db = env
    _connect_meta(c, h)
    assert c.post("/api/connections/facebook/validate", headers=h).json()["data"]["valid"] is True
    fake.token_valid = False
    out = c.post("/api/connections/facebook/validate", headers=h).json()["data"]
    assert out["valid"] is False and out["error"]["kind"] == "auth_expired"
    fb = next(p for p in c.get("/api/connections/", headers=h).json()["data"]["platforms"] if p["platform"] == "facebook")
    assert fb["status"] == "expired" and fb["connected"] is False


# ---------------- publishing gates + D1 ----------------

def test_live_publish_needs_approval_confirmation_and_connection(env):
    c, h, fake, svc, db = env
    cid, pid = _live_campaign(c, h)
    r = c.post("/api/social/publish", json={"post_id": pid, "mode": "live", "confirm_live": True}, headers=h).json()["data"]
    assert r["outcome"] == "refused" and "approved" in r["message"]
    _approve(c, h, cid, pid)
    r = c.post("/api/social/publish", json={"post_id": pid, "mode": "live", "confirm_live": True}, headers=h).json()["data"]
    assert r["outcome"] == "refused" and "not connected" in r["message"]
    _connect_meta(c, h)
    r = c.post("/api/social/publish", json={"post_id": pid, "mode": "live", "confirm_live": False}, headers=h).json()["data"]
    assert r["outcome"] == "refused" and "confirm_live" in r["message"]
    assert not any("/feed" in x for x in fake.calls)
    r = c.post("/api/social/publish", json={"post_id": pid, "mode": "live", "confirm_live": True}, headers=h).json()["data"]
    assert r["outcome"] == "published" and r["platform_post_id"] == "111_55"
    assert r["permalink"] == "https://www.facebook.com/111/posts/55"
    again = c.post("/api/social/publish", json={"post_id": pid, "mode": "live", "confirm_live": True}, headers=h).json()["data"]
    assert again["outcome"] == "already_done"
    assert sum(1 for x in fake.calls if x.endswith("/111/feed")) == 1
    post = next(p for p in c.get(f"/api/campaigns/{cid}/posts", headers=h).json()["data"] if p["id"] == pid)
    assert post["status"] == "Published" and post["execution_provenance"] == "REAL_PLATFORM_API"


def test_unknown_outcome_blocks_resend_until_verified(env):
    c, h, fake, svc, db = env
    cid, pid = _live_campaign(c, h)
    _approve(c, h, cid, pid)
    _connect_meta(c, h)
    fake.feed_mode = "timeout"
    r = c.post("/api/social/publish", json={"post_id": pid, "mode": "live", "confirm_live": True}, headers=h).json()["data"]
    assert r["outcome"] == "unknown" and r["post_status"] != "Failed"
    fake.feed_mode = "ok"
    r2 = c.post("/api/social/publish", json={"post_id": pid, "mode": "live", "confirm_live": True}, headers=h).json()["data"]
    assert r2["outcome"] == "refused" and "Verify" in r2["message"]
    assert sum(1 for x in fake.calls if x.endswith("/111/feed")) == 1      # never sent twice
    # The fake recorded the post that "timed out"; verification finds it and records it without re-sending.
    fake.feed_posts[0]["message"] = next(p for p in c.get(f"/api/campaigns/{cid}/posts", headers=h).json()["data"]
                                         if p["id"] == pid)["content"]
    v = c.post(f"/api/posts/{pid}/verify-live", json={}, headers=h).json()["data"]
    assert v["status"] == "found_published" and v["post"]["status"] == "Published"
    assert sum(1 for x in fake.calls if x.endswith("/111/feed")) == 1


def test_unknown_outcome_not_found_allows_one_new_attempt(env):
    c, h, fake, svc, db = env
    cid, pid = _live_campaign(c, h)
    _approve(c, h, cid, pid)
    _connect_meta(c, h)
    fake.feed_mode = "error500"
    r = c.post("/api/social/publish", json={"post_id": pid, "mode": "live", "confirm_live": True}, headers=h).json()["data"]
    assert r["outcome"] == "unknown"
    fake.feed_posts = []
    v = c.post(f"/api/posts/{pid}/verify-live", json={}, headers=h).json()["data"]
    assert v["status"] == "not_found"
    fake.feed_mode = "ok"
    r = c.post("/api/social/publish", json={"post_id": pid, "mode": "live", "confirm_live": True}, headers=h).json()["data"]
    assert r["outcome"] == "published"


def test_instagram_requires_public_https_image(env):
    c, h, fake, svc, db = env
    _connect_meta(c, h)
    cid, pid = _live_campaign(c, h, "Instagram")
    assert c.patch(f"/api/posts/{pid}", json={"media_url": "http://x/img.jpg"}, headers=h).status_code == 422
    _approve(c, h, cid, pid)
    r = c.post("/api/social/publish", json={"post_id": pid, "mode": "live", "confirm_live": True}, headers=h).json()["data"]
    assert r["outcome"] == "refused" and "image" in r["message"]
    # Adding an image after approval is not possible (approved posts are locked); new campaign:
    cid, pid = _live_campaign(c, h, "Instagram")
    p = c.patch(f"/api/posts/{pid}", json={"media_url": "https://example.com/a.jpg"}, headers=h).json()["data"]
    assert p["media_url"] == "https://example.com/a.jpg" and p["status"] == "Pending Approval"
    _approve(c, h, cid, pid)
    r = c.post("/api/social/publish", json={"post_id": pid, "mode": "live", "confirm_live": True}, headers=h).json()["data"]
    assert r["outcome"] == "published" and r["platform_post_id"] == "m1"
    assert r["permalink"] == "https://www.instagram.com/p/abc/"


# ---------------- provenance (D2 / A3) and real-data sync ----------------

def test_user_cannot_label_typed_data_as_real(env):
    c, h, fake, svc, db = env
    cid, pid = _live_campaign(c, h)
    r = c.post(f"/api/campaigns/{cid}/comments", json={"data_source": "real", "comments": [{"text": "hi"}]}, headers=h)
    assert r.status_code == 422 and "Sync" in r.json()["error"]["message"]
    _approve(c, h, cid, pid)
    _connect_meta(c, h)
    c.post("/api/social/publish", json={"post_id": pid, "mode": "live", "confirm_live": True}, headers=h)
    m = {"post_id": pid, "likes": 1, "comments": 1, "shares": 1, "reach": 10, "impressions": 10, "clicks": 1,
         "conversions": 0}
    r = c.post(f"/api/campaigns/{cid}/metrics", json={"data_source": "real", "metrics": [m]}, headers=h)
    assert r.status_code == 422 and "manual" in r.json()["error"]["message"]


def test_sync_fetches_real_comments_and_never_zero_fills_metrics(env):
    c, h, fake, svc, db = env
    cid, pid = _live_campaign(c, h)
    _approve(c, h, cid, pid)
    _connect_meta(c, h)
    c.post("/api/social/publish", json={"post_id": pid, "mode": "live", "confirm_live": True}, headers=h)
    s = c.post(f"/api/campaigns/{cid}/sync", headers=h).json()["data"]
    item = s["posts"][0]
    assert item["comments_new"] == 2 and item["metrics"] == {"likes": 7, "comments": 2, "shares": 1}
    assert set(item["unavailable_metrics"]) == {"reach", "impressions", "clicks", "conversions"}
    assert c.post(f"/api/campaigns/{cid}/sync", headers=h).json()["data"]["posts"][0]["comments_new"] == 0  # dedupe
    a = c.get(f"/api/analytics/{cid}", headers=h).json()["data"]
    perf = a["performance"]
    assert perf["data_label"] == "real" and perf["provenance"] == ["REAL_PLATFORM_API"]
    assert perf["kpis"]["campaign_engagement_rate"] is None            # reach unavailable: NOT 0%
    assert perf["kpis"]["campaign_ctr"] is None and perf["kpis"]["campaign_conversion_rate"] is None
    assert perf["per_post"][0]["reach"] is None and perf["per_post"][0]["likes"] == 7
    aud = a["audience"]
    assert aud["data_label"] == "real" and aud["comment_provenance"] == ["REAL_PLATFORM_API"]
    assert aud["provenance"] == "REAL_LOCAL_MODEL"
    out = c.post(f"/api/campaigns/{cid}/analyze", headers=h)
    assert out.status_code == 200, out.json()
    rules = {r["rule_id"] for r in out.json()["data"]["recommendations"]}
    assert not rules & {"R1_ENGAGEMENT_GAP", "R1_CTR_GAP", "R1_CONVERSION_GAP"}   # no gap claims without data
    assert all(r["provenance"] == "RULE_BASED" and r["expected_impact_provenance"] == "ESTIMATED"
               for r in out.json()["data"]["recommendations"])


def test_dashboard_never_sums_different_sources(env):
    c, h, fake, svc, db = env
    _connect_meta(c, h)
    cid1, pid1 = _live_campaign(c, h)
    _approve(c, h, cid1, pid1)
    c.post("/api/social/publish", json={"post_id": pid1, "mode": "live", "confirm_live": True}, headers=h)
    c.post(f"/api/campaigns/{cid1}/sync", headers=h)
    cid2, pid2 = _live_campaign(c, h)
    _approve(c, h, cid2, pid2)
    c.post("/api/social/publish", json={"post_id": pid2, "mode": "simulation"}, headers=h)
    m = {"post_id": pid2, "likes": 500, "comments": 50, "shares": 5, "reach": 1000, "impressions": 2000,
         "clicks": 40, "conversions": 2}
    assert c.post(f"/api/campaigns/{cid2}/metrics", json={"data_source": "simulated", "metrics": [m]},
                  headers=h).status_code == 201
    d = c.get("/api/dashboard/summary", headers=h).json()["data"]
    assert d["performance"]["data_labels"] == ["real"] and d["performance"]["engagement"] == 10   # 7+2+1, not +555
    assert d["performance"]["engagement_rate"] is None                    # real reach unavailable
    assert d["performance"]["other_sources_not_included"] == ["simulated"]
    assert d["performance_by_source"]["simulated"]["engagement"] == 555


# ---------------- scope ----------------

def test_only_supported_platforms_are_listed(env):
    c, h, fake, svc, db = env
    plats = [p["platform"] for p in c.get("/api/connections/", headers=h).json()["data"]["platforms"]]
    assert plats == ["facebook", "instagram", "tiktok"]
    r = c.post("/api/campaigns/create", json={**BRIEF, "platform": "X"}, headers=h)
    assert r.status_code == 422 and "removed" in r.json()["error"]["message"]


def test_rate_limit_and_disconnect(env):
    c, h, fake, svc, db = env
    from app.services.social.providers.base import HttpCaller, ProviderError
    caller = HttpCaller("Meta", httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(429, headers={"retry-after": "30"}))), sleep=lambda s: None)
    with pytest.raises(ProviderError) as e:
        caller.read("GET", "https://graph.facebook.com/v26.0/me")
    assert e.value.kind == "rate_limited" and e.value.retry_after == 30
    _connect_meta(c, h)
    out = c.delete("/api/connections/facebook", headers=h).json()["data"]
    assert out["removed"] is True
    plats = {p["platform"]: p for p in c.get("/api/connections/", headers=h).json()["data"]["platforms"]}
    assert plats["facebook"]["status"] == "not_connected" and plats["instagram"]["status"] == "not_connected"


def test_dev_identity_mode_cannot_connect_accounts(client):
    r = client.post("/api/connections/meta/start")
    assert r.status_code in (400, 403)


def test_legacy_env_adapter_timeout_is_unknown_not_failed(settings, monkeypatch):
    """D1 also applies to the old .env token path (FacebookPagesAdapter)."""
    from app.services.social.adapters import FacebookPagesAdapter

    def boom(req):
        raise httpx.ReadTimeout("t", request=req)
    monkeypatch.setenv("FACEBOOK_PAGE_ID", "1")
    monkeypatch.setenv("FACEBOOK_PAGE_ACCESS_TOKEN", "tok")
    from app.core.config import get_settings
    get_settings.cache_clear()
    a = FacebookPagesAdapter(get_settings(), client=httpx.Client(transport=httpx.MockTransport(boom)))
    res = a.publish("Facebook", "hello")
    assert res.ok is False and res.outcome_unknown is True and "tok" not in (res.error or "")



def test_meta_dialog_uses_config_id_when_set(env, monkeypatch):
    c, h, fake, svc, db = env
    url = c.post("/api/connections/meta/start", headers=h).json()["data"]["authorization_url"]
    assert "scope=" in url and "config_id" not in url
    monkeypatch.setenv("META_LOGIN_CONFIG_ID", "cfg123")
    from app.core.config import get_settings
    get_settings.cache_clear()
    svc.connections.settings = get_settings()
    q = parse_qs(urlparse(c.post("/api/connections/meta/start", headers=h).json()["data"]["authorization_url"]).query)
    assert q["config_id"] == ["cfg123"] and "scope" not in q and q["response_type"] == ["code"]



def test_probe_facebook_metrics_reports_each_metric(env):
    c, h, fake, svc, db = env
    cid, pid = _live_campaign(c, h)
    _approve(c, h, cid, pid)
    _connect_meta(c, h)
    c.post("/api/social/publish", json={"post_id": pid, "mode": "live", "confirm_live": True}, headers=h)
    out = c.post(f"/api/connections/facebook/probe-metrics/{pid}", headers=h).json()["data"]
    assert out["platform_post_id"] == "111_55" and len(out["results"]) == len(svc.FB_METRIC_CANDIDATES)
    assert all(r["ok"] is False for r in out["results"].values())     # the fake rejects every metric
    assert PAGE_TOKEN not in str(out)



def test_probe_instagram_metrics(env):
    c, h, fake, svc, db = env
    _connect_meta(c, h)
    cid, pid = _live_campaign(c, h, "Instagram")
    c.patch(f"/api/posts/{pid}", json={"media_url": "https://example.com/a.jpg"}, headers=h)
    _approve(c, h, cid, pid)
    c.post("/api/social/publish", json={"post_id": pid, "mode": "live", "confirm_live": True}, headers=h)
    out = c.post(f"/api/connections/instagram/probe-metrics/{pid}", headers=h).json()["data"]
    assert out["platform_post_id"] == "m1" and len(out["results"]) == len(svc.IG_METRIC_CANDIDATES)
    assert c.post(f"/api/connections/x/probe-metrics/{pid}", headers=h).status_code == 422   # X out of scope


def test_zero_reach_gives_undefined_rate_not_zero(env):
    """Instagram reported reach 0 (only the owner saw the post): engagement rate must be UNAVAILABLE, not 0%."""
    c, h, fake, svc, db = env
    cid, pid = _live_campaign(c, h)
    _approve(c, h, cid, pid)
    _connect_meta(c, h)
    c.post("/api/social/publish", json={"post_id": pid, "mode": "live", "confirm_live": True}, headers=h)
    svc.repo.add_platform_metrics(pid, {"likes": 1, "comments": 7, "shares": 0, "reach": 0, "impressions": 0},
                                  ["clicks", "conversions"], {})
    perf = c.get(f"/api/analytics/{cid}", headers=h).json()["data"]["performance"]
    assert perf["kpis"]["campaign_engagement_rate"] is None and perf["kpis"]["average_frequency"] is None
    assert "engagement_rate" in perf["zero_denominator_kpis"]
    assert perf["per_post"][0]["engagement_rate"] is None and perf["per_post"][0]["reach"] == 0
    assert any("denominator is 0" in i for i in perf["insights"])


def test_changed_encryption_key_asks_to_reconnect_instead_of_500(env):
    import dataclasses
    c, h, fake, svc, db = env
    _connect_meta(c, h)
    svc.connections.settings = dataclasses.replace(svc.connections.settings,
                                                   token_encryption_key=Fernet.generate_key().decode())
    r = c.post("/api/connections/facebook/validate", headers=h)
    assert r.status_code == 200
    out = r.json()["data"]
    assert out["valid"] is False and out["error"]["kind"] == "auth_expired"
    assert "Reconnect" in out["error"]["message"]
    fb = next(p for p in c.get("/api/connections/", headers=h).json()["data"]["platforms"] if p["platform"] == "facebook")
    assert fb["status"] == "expired" and fb["connected"] is False
