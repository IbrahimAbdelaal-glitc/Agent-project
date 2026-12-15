import pytest
from fastapi.testclient import TestClient

from app.core.security import issue_token, verify_token
from app.core.errors import AppError

from .conftest import BRIEF, FakeSentiment

SECRET = "s" * 40


@pytest.fixture()
def token_client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "a.db"))
    monkeypatch.setenv("CHECKPOINT_DB_PATH", str(tmp_path / "c.db"))
    monkeypatch.setenv("AUTH_MODE", "token")
    monkeypatch.setenv("AUTH_SECRET_KEY", SECRET)
    monkeypatch.setenv("LLM_MOCK_MODE", "true")
    from app.core.config import get_settings
    get_settings.cache_clear()
    from app.main import create_app
    from app.orchestrator.service import MarketMindService
    svc = MarketMindService(get_settings(), sentiment=FakeSentiment())
    with TestClient(create_app(svc)) as c:
        yield c
    svc.close()
    get_settings.cache_clear()


def login(c, user, pw="password123"):
    c.post("/api/auth/register", json={"username": user, "password": pw})
    r = c.post("/api/auth/login", json={"username": user, "password": pw})
    assert r.status_code == 200, r.json()
    return {"Authorization": f"Bearer {r.json()['data']['token']}"}


def test_protected_endpoints_require_token(token_client):
    assert token_client.get("/api/campaigns/").status_code == 401
    assert token_client.post("/api/social/publish", json={"post_id": 1}).status_code == 401
    assert token_client.post("/api/campaigns/1/approve", json={"approve_all": True}).status_code == 401
    assert token_client.get("/api/health").status_code == 200  # health stays public


def test_header_cannot_impersonate_in_token_mode(token_client):
    alice = login(token_client, "alice")
    cid = token_client.post("/api/campaigns/create", json=BRIEF, headers=alice).json()["data"]["campaign"]["id"]
    bob = login(token_client, "bob")
    # Bob claims to be alice through the dev header: ignored, ownership comes from the token
    spoof = {**bob, "X-User-Id": "alice"}
    assert token_client.get(f"/api/campaigns/{cid}", headers=spoof).status_code == 404
    assert token_client.post(f"/api/campaigns/{cid}/approve", json={"approve_all": True}, headers=spoof).status_code == 404
    pid = token_client.get(f"/api/campaigns/{cid}", headers=alice).json()["data"]["posts"][0]["id"]
    assert token_client.post("/api/social/publish", json={"post_id": pid}, headers=spoof).status_code == 404
    assert token_client.get(f"/api/campaigns/{cid}", headers=alice).status_code == 200


def test_bad_and_expired_tokens(token_client):
    assert token_client.get("/api/campaigns/", headers={"Authorization": "Bearer abc.def"}).status_code == 401
    forged = issue_token("alice", "another-secret-of-sufficient-length-123", 3600)
    assert token_client.get("/api/campaigns/", headers={"Authorization": f"Bearer {forged}"}).status_code == 401
    expired = issue_token("alice", SECRET, -10)
    with pytest.raises(AppError):
        verify_token(expired, SECRET)


def test_wrong_password_and_rate_limit(token_client):
    token_client.post("/api/auth/register", json={"username": "carol", "password": "password123"})
    for _ in range(5):
        assert token_client.post("/api/auth/login", json={"username": "carol", "password": "wrongpass1"}).status_code == 401
    assert token_client.post("/api/auth/login", json={"username": "carol", "password": "password123"}).status_code == 429


def test_duplicate_username(token_client):
    assert token_client.post("/api/auth/register", json={"username": "dave", "password": "password123"}).status_code == 201
    assert token_client.post("/api/auth/register", json={"username": "dave", "password": "password123"}).status_code == 409


def test_unsafe_production_config_is_refused(settings, monkeypatch):
    from app.core.config import get_settings
    from app.main import validate_security_settings
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("AUTH_MODE", "dev")
    get_settings.cache_clear()
    with pytest.raises(RuntimeError, match="AUTH_MODE=token"):
        validate_security_settings(get_settings())
    monkeypatch.setenv("AUTH_MODE", "token")
    monkeypatch.setenv("AUTH_SECRET_KEY", "short")
    get_settings.cache_clear()
    with pytest.raises(RuntimeError, match="AUTH_SECRET_KEY"):
        validate_security_settings(get_settings())
