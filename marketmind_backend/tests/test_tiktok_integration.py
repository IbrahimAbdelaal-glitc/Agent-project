"""TikTok integration (Login Kit for Desktop + Content Posting API photo posts + Display API), tested
against MOCKED TikTok HTTP (httpx.MockTransport).

Proves the MarketMind side: PKCE (hex SHA-256 challenge, verifier sent on exchange), encrypted tokens that
never reach the API, automatic refresh of the 24-hour access token, approval + confirmation gates, photo
URL rules (verified prefix, JPG/WEBP only), private-post behaviour (no public id -> metrics UNAVAILABLE,
never 0), TikTok error mapping, and the unknown-outcome rule while TikTok is still processing.
It does NOT prove that TikTok accepts the requests; that needs the real sandbox run.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from .conftest import BRIEF, FakeSentiment

SECRET = "s" * 40
ACCESS = "TT-ACCESS-should-never-leak-1"
ACCESS2 = "TT-ACCESS-refreshed-2"
REFRESH = "TT-REFRESH-should-never-leak-3"
PREFIX = "https://ibrahim.github.io/marketmind/media/"
PHOTO = PREFIX + "jacket.jpg"


class FakeTikTok:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.token_requests: list[dict] = []
        self.init_bodies: list[dict] = []
        self.status = "PUBLISH_COMPLETE"     # PUBLISH_COMPLETE | PROCESSING_DOWNLOAD | FAILED
        self.public_ids: list[int] = []
        self.init_error: str | None = None
        self.privacy_options = ["FOLLOWER_OF_CREATOR", "MUTUAL_FOLLOW_FRIENDS", "SELF_ONLY"]
        self.valid_tokens = {ACCESS}

    def _err(self, code: str, status: int = 400, msg: str = "") -> httpx.Response:
        return httpx.Response(status, json={"data": {}, "error": {"code": code, "message": msg, "log_id": "L"}})

    def handler(self, req: httpx.Request) -> httpx.Response:
        path = req.url.path
        self.calls.append(f"{req.method} {req.url.host}{path}")
        if req.url.host != "open.tiktokapis.com":
            return httpx.Response(404, json={"error": "unmocked"})
        if path == "/v2/oauth/token/":
            form = {k: v[0] for k, v in parse_qs(req.content.decode()).items()}
            self.token_requests.append(form)
            if form.get("grant_type") == "refresh_token":
                if form.get("refresh_token") != REFRESH:
                    return httpx.Response(400, json={"error": "invalid_grant", "error_description": "bad refresh"})
                self.valid_tokens.add(ACCESS2)
                return httpx.Response(200, json={"access_token": ACCESS2, "refresh_token": REFRESH,
                                                 "expires_in": 86400, "refresh_expires_in": 31536000,
                                                 "open_id": "open-1", "scope": "user.info.basic,video.publish,video.list",
                                                 "token_type": "Bearer"})
            return httpx.Response(200, json={"access_token": ACCESS, "refresh_token": REFRESH, "expires_in": 86400,
                                             "refresh_expires_in": 31536000, "open_id": "open-1",
                                             "scope": "user.info.basic,video.publish,video.list",
                                             "token_type": "Bearer"})
        if path == "/v2/oauth/revoke/":
            return httpx.Response(200, content=b"")
        token = req.headers.get("authorization", "").removeprefix("Bearer ")
        if token not in self.valid_tokens:
            return self._err("access_token_invalid", 401)
        body = json.loads(req.content or b"{}")
        ok = {"code": "ok", "message": "", "log_id": "L"}
        if path == "/v2/post/publish/creator_info/query/":
            return httpx.Response(200, json={"data": {"creator_username": "marketmind.ai0",
                                                      "creator_nickname": "MarketMind AI",
                                                      "privacy_level_options": self.privacy_options,
                                                      "comment_disabled": False}, "error": ok})
        if path == "/v2/post/publish/content/init/":
            self.init_bodies.append(body)
            if self.init_error:
                return self._err(self.init_error, 403)
            return httpx.Response(200, json={"data": {"publish_id": "p_pub_1"}, "error": ok})
        if path == "/v2/post/publish/status/fetch/":
            data = {"status": self.status, "publicaly_available_post_id": self.public_ids}
            if self.status == "FAILED":
                data["fail_reason"] = "photo_pull_failed"
            return httpx.Response(200, json={"data": data, "error": ok})
        if path == "/v2/video/list/":
            return httpx.Response(200, json={"data": {"videos": [], "has_more": False, "cursor": 0}, "error": ok})
        if path == "/v2/video/query/":
            ids = body["filters"]["video_ids"]
            vids = [{"id": i, "like_count": 9, "comment_count": 2, "share_count": 1, "view_count": 120,
                     "share_url": f"https://www.tiktok.com/@marketmind.ai0/photo/{i}", "create_time": 1797360000,
                     "video_description": "x"} for i in ids if i in {str(p) for p in self.public_ids}]
            return httpx.Response(200, json={"data": {"videos": vids}, "error": ok})
        return self._err("unmocked", 404)


@pytest.fixture()
def tt(tmp_path, monkeypatch):
    for k, v in {"DATABASE_PATH": str(tmp_path / "t.db"), "CHECKPOINT_DB_PATH": str(tmp_path / "c.db"),
                 "AUTH_MODE": "token", "AUTH_SECRET_KEY": SECRET, "LLM_MOCK_MODE": "true",
                 "SOCIAL_SIMULATION_MODE": "false", "TOKEN_ENCRYPTION_KEY": Fernet.generate_key().decode(),
                 "TIKTOK_CLIENT_KEY": "ck_test", "TIKTOK_CLIENT_SECRET": "cs-never-leak",
                 "TIKTOK_MEDIA_URL_PREFIX": PREFIX, "TIKTOK_PUBLISH_WAIT_SECONDS": "0",
                 "PUBLIC_BASE_URL": "http://localhost:8000", "SENTIMENT_MIN_COMMENTS": "1"}.items():
        monkeypatch.setenv(k, v)
    from app.core.config import get_settings
    get_settings.cache_clear()
    from app.main import create_app
    from app.orchestrator.service import MarketMindService
    fake = FakeTikTok()
    svc = MarketMindService(get_settings(), sentiment=FakeSentiment())
    svc.connections._client_factory = lambda: httpx.Client(transport=httpx.MockTransport(fake.handler))
    with TestClient(create_app(svc)) as c:
        c.post("/api/auth/register", json={"username": "ibr", "password": "password123"})
        tok = c.post("/api/auth/login", json={"username": "ibr", "password": "password123"}).json()["data"]["token"]
        yield c, {"Authorization": f"Bearer {tok}"}, fake, svc, tmp_path / "t.db"
    svc.close()
    get_settings.cache_clear()


def _connect(c, h):
    start = c.post("/api/connections/tiktok/start", headers=h).json()["data"]
    q = parse_qs(urlparse(start["authorization_url"]).query)
    r = c.get(f"/api/connections/tiktok/callback?state={q['state'][0]}&code=CODE123&scopes=video.publish")
    return start, q, r


def _approved_tiktok_post(c, h, media=PHOTO):
    d = c.post("/api/campaigns/create", json={**BRIEF, "platform": "TikTok"}, headers=h).json()["data"]
    cid, pid = d["campaign"]["id"], d["posts"][0]["id"]
    if media:
        assert c.patch(f"/api/posts/{pid}", json={"media_url": media}, headers=h).status_code == 200
    r = c.post(f"/api/campaigns/{cid}/approve", headers=h,
               json={"decisions": [{"post_id": pid, "decision": "approve"}], "publish_mode": "schedule"})
    assert r.status_code == 200, r.json()
    return cid, pid


def _publish(c, h, pid, confirm=True):
    return c.post("/api/social/publish", json={"post_id": pid, "mode": "live", "confirm_live": confirm},
                  headers=h).json()["data"]


def test_tiktok_connect_uses_pkce_and_encrypts_tokens(tt):
    c, h, fake, svc, db = tt
    start, q, r = _connect(c, h)
    assert start["authorization_url"].startswith("https://www.tiktok.com/v2/auth/authorize/?")
    assert q["client_key"] == ["ck_test"] and q["code_challenge_method"] == ["S256"]
    assert q["redirect_uri"] == ["http://localhost:8000/api/connections/tiktok/callback"]
    assert set(q["scope"][0].split(",")) == {"user.info.basic", "video.publish", "video.list"}
    challenge = q["code_challenge"][0]
    assert len(challenge) == 64 and all(ch in "0123456789abcdef" for ch in challenge)   # hex, not base64url
    assert r.status_code == 200 and "TikTok connected" in r.text and "@marketmind.ai0" in r.text
    exch = fake.token_requests[0]
    assert exch["grant_type"] == "authorization_code" and exch["code"] == "CODE123"
    assert hashlib.sha256(exch["code_verifier"].encode()).hexdigest() == challenge
    status = c.get("/api/connections/", headers=h)
    tik = next(p for p in status.json()["data"]["platforms"] if p["platform"] == "tiktok")
    assert tik["connected"] and tik["account"]["name"] == "marketmind.ai0" and tik["media_url_prefix"] == PREFIX
    for secret in (ACCESS, REFRESH, "cs-never-leak", exch["code_verifier"]):
        assert secret not in status.text
    raw = sqlite3.connect(db).execute("SELECT token_enc, refresh_token_enc FROM platform_connections "
                                      "WHERE platform='tiktok'").fetchone()
    assert ACCESS not in raw[0] and REFRESH not in raw[1]
    # the state is single use
    again = c.get(f"/api/connections/tiktok/callback?state={q['state'][0]}&code=CODE123")
    assert again.status_code == 400


def test_tiktok_needs_client_key(tt, monkeypatch):
    c, h, fake, svc, db = tt
    import dataclasses
    svc.connections.settings = dataclasses.replace(svc.connections.settings, tiktok_client_key="")
    r = c.post("/api/connections/tiktok/start", headers=h)
    assert r.status_code == 400 and "TIKTOK_CLIENT_KEY" in r.json()["error"]["message"]


def test_tiktok_private_photo_post_publishes_once_with_self_only(tt):
    c, h, fake, svc, db = tt
    _connect(c, h)
    cid, pid = _approved_tiktok_post(c, h)
    r = _publish(c, h, pid, confirm=False)
    assert r["outcome"] == "refused" and not fake.init_bodies
    r = _publish(c, h, pid)
    assert r["outcome"] == "published" and r["platform_post_id"] == "publish:p_pub_1" and r["permalink"] is None
    body = fake.init_bodies[0]
    assert body["post_mode"] == "DIRECT_POST" and body["media_type"] == "PHOTO"
    assert body["post_info"]["privacy_level"] == "SELF_ONLY"
    assert body["source_info"] == {"source": "PULL_FROM_URL", "photo_cover_index": 0, "photo_images": [PHOTO]}
    assert len(body["post_info"]["title"]) <= 90
    assert _publish(c, h, pid)["outcome"] == "already_done" and len(fake.init_bodies) == 1


@pytest.mark.parametrize("media,needle", [(None, "photo URL"), (PREFIX + "jacket.png", "JPG"),
                                          ("https://elsewhere.example/a.jpg", "verified")])
def test_tiktok_refuses_bad_or_missing_photo(tt, media, needle):
    c, h, fake, svc, db = tt
    _connect(c, h)
    cid, pid = _approved_tiktok_post(c, h, media=media)
    r = _publish(c, h, pid)
    assert r["outcome"] == "refused" and needle in r["message"] and not fake.init_bodies


def test_tiktok_unaudited_public_account_is_a_clear_failure_not_unknown(tt):
    c, h, fake, svc, db = tt
    _connect(c, h)
    fake.init_error = "unaudited_client_can_only_post_to_private_accounts"
    cid, pid = _approved_tiktok_post(c, h)
    r = _publish(c, h, pid)
    assert r["outcome"] == "failed" and "Private account" in r["message"]
    assert sqlite3.connect(db).execute("SELECT live_outcome_unknown_at FROM posts WHERE id=?", (pid,)
                                       ).fetchone()[0] is None


def test_tiktok_failed_processing_reports_reason(tt):
    c, h, fake, svc, db = tt
    _connect(c, h)
    fake.status = "FAILED"
    cid, pid = _approved_tiktok_post(c, h)
    r = _publish(c, h, pid)
    assert r["outcome"] == "failed" and "photo_pull_failed" in r["message"] and "Nothing was posted" in r["message"]


def test_tiktok_still_processing_is_unknown_and_needs_manual_check(tt):
    c, h, fake, svc, db = tt
    _connect(c, h)
    fake.status = "PROCESSING_DOWNLOAD"
    cid, pid = _approved_tiktok_post(c, h)
    r = _publish(c, h, pid)
    assert r["outcome"] == "unknown" and "p_pub_1" in r["message"]
    assert _publish(c, h, pid)["outcome"] == "refused" and len(fake.init_bodies) == 1   # no blind resend
    v = c.post(f"/api/posts/{pid}/verify-live", json={}, headers=h).json()["data"]
    assert v["status"] == "manual_check_needed"          # private posts cannot be searched: never "not found"


def test_tiktok_private_post_metrics_are_unavailable_not_zero(tt):
    c, h, fake, svc, db = tt
    _connect(c, h)
    cid, pid = _approved_tiktok_post(c, h)
    _publish(c, h, pid)
    out = c.post(f"/api/campaigns/{cid}/sync", headers=h).json()["data"]["posts"][0]
    assert out["unavailable"]["comments"]["kind"] == "unsupported"
    assert out["metrics"] == {} and set(out["unavailable_metrics"]) >= {"likes", "comments", "shares", "reach"}
    # nothing was measured, so no "real" snapshot (that would show as zeros in legacy columns) is stored
    assert sqlite3.connect(db).execute("SELECT COUNT(*) FROM analytics WHERE post_id=?", (pid,)).fetchone()[0] == 0
    assert "private" in out["metrics_note"]


def test_tiktok_public_post_gets_real_counts(tt):
    c, h, fake, svc, db = tt
    _connect(c, h)
    fake.public_ids = [7451234567890123456]
    cid, pid = _approved_tiktok_post(c, h)
    r = _publish(c, h, pid)
    assert r["platform_post_id"] == "7451234567890123456"
    assert r["permalink"] == "https://www.tiktok.com/@marketmind.ai0/photo/7451234567890123456"
    out = c.post(f"/api/campaigns/{cid}/sync", headers=h).json()["data"]["posts"][0]
    assert out["metrics"] == {"likes": 9, "comments": 2, "shares": 1, "impressions": 120}
    assert "reach" in out["unavailable_metrics"]


def test_tiktok_access_token_is_refreshed_automatically(tt):
    c, h, fake, svc, db = tt
    _connect(c, h)
    con = sqlite3.connect(db)
    meta = json.loads(con.execute("SELECT meta_json FROM platform_connections WHERE platform='tiktok'").fetchone()[0])
    meta["access_expires_at"] = "2020-01-01T00:00:00+00:00"
    con.execute("UPDATE platform_connections SET meta_json=? WHERE platform='tiktok'", (json.dumps(meta),))
    con.commit()
    fake.valid_tokens = set()             # the old access token no longer works
    out = c.post("/api/connections/tiktok/validate", headers=h).json()["data"]
    assert out["valid"] is True and fake.token_requests[-1]["grant_type"] == "refresh_token"
    raw = con.execute("SELECT token_enc, meta_json FROM platform_connections WHERE platform='tiktok'").fetchone()
    assert ACCESS2 not in raw[0] and json.loads(raw[1])["access_expires_at"] > "2026"


def test_tiktok_revoked_refresh_asks_to_reconnect(tt):
    c, h, fake, svc, db = tt
    _connect(c, h)
    con = sqlite3.connect(db)
    from app.core.crypto import TokenCipher
    cipher = TokenCipher(svc.settings.token_encryption_key)
    con.execute("UPDATE platform_connections SET refresh_token_enc=?, meta_json=? WHERE platform='tiktok'",
                (cipher.encrypt("revoked"), json.dumps({"access_expires_at": "2020-01-01T00:00:00+00:00"})))
    con.commit()
    out = c.post("/api/connections/tiktok/validate", headers=h).json()["data"]
    assert out["valid"] is False and out["error"]["kind"] == "auth_expired"
    tik = next(p for p in c.get("/api/connections/", headers=h).json()["data"]["platforms"] if p["platform"] == "tiktok")
    assert tik["status"] == "expired"


def test_tiktok_disconnect_revokes_and_deletes(tt):
    c, h, fake, svc, db = tt
    _connect(c, h)
    assert c.delete("/api/connections/tiktok", headers=h).status_code == 200
    assert any(x.endswith("/v2/oauth/revoke/") for x in fake.calls)
    assert sqlite3.connect(db).execute("SELECT COUNT(*) FROM platform_connections WHERE platform='tiktok'"
                                       ).fetchone()[0] == 0


def test_migration_v4_keeps_meta_connections(tmp_path):
    """A database created before TikTok (migration 3 CHECK without 'tiktok') keeps its Facebook rows."""
    from app.db.repository import MIGRATIONS, MarketMindRepository
    import app.db.repository as repo_mod
    path = str(tmp_path / "old.db")
    old = [m for m in MIGRATIONS if m[0] <= 3]
    orig = repo_mod.MIGRATIONS
    repo_mod.MIGRATIONS = old
    try:
        r = MarketMindRepository(path)
        r.upsert_connection("admin", "facebook", status="connected", account_id="1", account_name="Page",
                            account_type="facebook_page", scopes=["a"], token_enc="enc")
        with pytest.raises(sqlite3.IntegrityError):
            r.upsert_connection("admin", "tiktok", status="connected", account_id="o", account_name="t",
                                account_type="tiktok_creator", scopes=[], token_enc="enc")
    finally:
        repo_mod.MIGRATIONS = orig
    r = MarketMindRepository(path)
    assert r.applied_migrations() == [1, 2, 3, 4]
    assert r.get_platform_connection("admin", "facebook")["account_name"] == "Page"
    r.upsert_connection("admin", "tiktok", status="connected", account_id="o", account_name="t",
                        account_type="tiktok_creator", scopes=[], token_enc="enc")
    assert r.get_platform_connection("admin", "tiktok")["account_id"] == "o"


def test_tiktok_clear_refusal_can_be_retried_once_fixed(tt):
    """A definite refusal (account not private) marks the post Failed; after the user fixes the cause a new
    confirmed attempt is allowed and publishes exactly once. (An UNKNOWN outcome is never retried this way.)"""
    c, h, fake, svc, db = tt
    _connect(c, h)
    fake.init_error = "unaudited_client_can_only_post_to_private_accounts"
    cid, pid = _approved_tiktok_post(c, h)
    assert _publish(c, h, pid)["outcome"] == "failed"
    fake.init_error = None                       # user switched the account to Private
    r = _publish(c, h, pid)
    assert r["outcome"] == "published" and r["post_status"] == "Published"
    assert _publish(c, h, pid)["outcome"] == "already_done"
    assert len(fake.init_bodies) == 2            # one refused request + one successful post
