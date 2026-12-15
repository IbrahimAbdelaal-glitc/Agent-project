"""End-to-end campaign workflow through the HTTP API with the REAL XLM-R sentiment model,
token authentication and simulation mode (nothing is published externally).

Skipped when the trained checkpoint is not installed (set SENTIMENT_V2_MODEL_DIR)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

pytest.importorskip("transformers")

from .conftest import BRIEF  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
REAL_V2 = Path(os.getenv("SENTIMENT_V2_MODEL_DIR") or ROOT / "models" / "sentiment_v2")
pytestmark = pytest.mark.skipif(not (REAL_V2 / "model.safetensors").exists(),
                                reason="real XLM-R checkpoint not installed")

COMMENTS = [  # realistic mixed Arabic/English audience comments
    "The jacket quality is excellent, totally worth it!",
    "Love it! Fast shipping and it works perfectly.",
    "Terrible delivery, very slow and bad service",
    "The zipper broke after two days, very disappointed.",
    "المنتج ممتاز والخدمة كانت رائعة.",
    "التوصيل اتأخر جدًا وخدمة العملاء سيئة.",
    "للأسف المنتج وصل تالفاً ولم يتم الرد على شكواي حتى الآن",
    "ممكن أعرف تفاصيل أكتر عن المنتج؟",
    "Is there a blue one?",
    "😀😀😀",
]


@pytest.fixture()
def api(settings, monkeypatch):
    from fastapi.testclient import TestClient
    from app.core.config import get_settings
    from app.main import create_app
    from app.services.sentiment import service as svc_mod
    monkeypatch.setenv("SENTIMENT_ENGINE", "transformer_v2")
    monkeypatch.setenv("SENTIMENT_V2_MODEL_DIR", str(REAL_V2))
    monkeypatch.setenv("AUTH_MODE", "token")
    monkeypatch.setenv("AUTH_SECRET_KEY", "e2e-test-secret-key-0123456789-abcdefghijklmnop")
    get_settings.cache_clear(); svc_mod.reset_sentiment_service()
    with TestClient(create_app()) as c:
        yield c
    svc_mod.reset_sentiment_service(); get_settings.cache_clear()


def test_full_workflow_with_real_sentiment_model(api):
    # auth: token mode refuses anonymous / X-User-Id access
    assert api.get("/api/campaigns/").status_code == 401
    assert api.get("/api/campaigns/", headers={"X-User-Id": "mallory"}).status_code == 401
    assert api.post("/api/auth/register", json={"username": "ibrahim", "password": "a-strong-pass-123"}).status_code == 201
    tok = api.post("/api/auth/login", json={"username": "ibrahim", "password": "a-strong-pass-123"}).json()["data"]["token"]
    H = {"Authorization": f"Bearer {tok}"}

    health = api.get("/api/health").json()["data"]
    assert health["simulation_mode"] is True and health["sentiment_engine"] == "transformer_v2"
    st = api.get("/api/sentiment/status", headers=H).json()["data"]
    assert st["engine"] == "transformer_v2" and st["neutral_supported"] is True

    # strategy + content agent -> approval checkpoint
    d = api.post("/api/campaigns/create", json=BRIEF, headers=H).json()["data"]
    cid, pids = d["campaign"]["id"], [p["id"] for p in d["posts"]]
    assert d["campaign"]["workflow_status"] == "awaiting_approval"
    assert api.post("/api/social/publish", json={"post_id": pids[0]}, headers=H).json()["data"]["outcome"] == "refused"

    # approval -> campaign execution agent (simulated publishing only)
    out = api.post(f"/api/campaigns/{cid}/approve", json={"approve_all": True, "publish_mode": "publish_now"},
                   headers=H).json()["data"]
    assert {p["status"] for p in out["posts"]} == {"Simulated"}
    assert out["campaign"]["workflow_status"] == "awaiting_data"
    # live publishing is refused while SOCIAL_SIMULATION_MODE=true, even with confirm_live
    live = api.post("/api/social/publish", json={"post_id": pids[0], "confirm_live": True}, headers=H).json()["data"]
    assert live["outcome"] in {"already_done", "refused"}

    # data in: simulated metrics + simulated comments (Arabic/English)
    m = [{"post_id": pids[0], "likes": 90, "comments": 10, "shares": 6, "reach": 1800, "impressions": 2600, "clicks": 40, "conversions": 2}]
    assert api.post(f"/api/campaigns/{cid}/metrics", json={"data_source": "simulated", "metrics": m}, headers=H).status_code == 201
    assert api.post(f"/api/campaigns/{cid}/comments", headers=H, json={
        "data_source": "simulated", "comments": [{"text": t, "post_id": pids[0]} for t in COMMENTS]}).status_code == 201

    # analytics & audience agent (real model) -> decision & optimization agent
    res = api.post(f"/api/campaigns/{cid}/analyze", headers=H).json()["data"]
    assert res["workflow_status"] == "completed"
    aud = res["analytics"]["audience"]
    assert aud["status"] == "available" and aud["engine"] == "transformer_v2"
    s = aud["sentiment"]
    assert s["total"] == len(COMMENTS) and s["unsupported"] == 1                 # emoji-only comment
    assert s["analyzed"] + s["uncertain"] + s["unsupported"] == s["total"]
    assert sum(s["distribution"].values()) == s["analyzed"]                      # uncertain never counted
    assert set(s["language_distribution"]) == {"en", "ar", "unsupported"}
    assert s["distribution"]["negative"] >= 3 and s["distribution"]["positive"] >= 2
    assert aud["model_macro_f1"] is not None and aud["data_label"] == "simulated"
    for p in aud["sample_predictions"]:
        assert p["label"] in {"negative", "neutral", "positive", "unsupported"}
        if p["uncertain"]:
            assert p["confidence"] < 0.5

    # recommendations are grounded in the data and labelled low-confidence for simulated data
    recs = res["recommendations"]
    assert recs and all("rule_id" in r and "evidence" in r for r in recs)
    assert all(r["confidence"] == "low" for r in recs if not r["rule_id"].startswith("R7"))
    assert any(r["rule_id"] == "R7_QUESTIONS" for r in recs)                     # two questions present

    # audience endpoint + dashboard reflect the same analysis
    a2 = api.get(f"/api/analytics/{cid}/audience", headers=H).json()["data"]
    assert a2["sentiment"]["total"] == len(COMMENTS)
    dash = api.get("/api/dashboard/summary", headers=H).json()["data"]
    assert dash["campaigns_total"] == 1

    dump = os.getenv("E2E_DUMP")          # optional: save real responses for the Flutter contract check
    if dump:
        import json
        resp = {"health": health, "sentiment_status": st, "create": d, "approve": out, "analyze": res,
                "audience": a2, "dashboard": dash,
                "analytics": api.get(f"/api/analytics/{cid}", headers=H).json()["data"],
                "recommendations": api.get(f"/api/campaigns/{cid}/recommendations", headers=H).json()["data"],
                "campaigns": api.get("/api/campaigns/", headers=H).json()["data"],
                "posts": api.get("/api/posts/", headers=H).json()["data"],
                "system_status": api.get("/api/system/status", headers=H).json()["data"],
                "auth_config": api.get("/api/auth/config").json()["data"],
                "me": api.get("/api/auth/me", headers=H).json()["data"],
                "workflow": api.get(f"/api/campaigns/{cid}/workflow", headers=H).json()["data"]}
        Path(dump).write_text(json.dumps(resp, ensure_ascii=False, indent=1, default=str), encoding="utf-8")

    # isolation: another user cannot see this campaign
    api.post("/api/auth/register", json={"username": "other", "password": "another-pass-456"})
    t2 = api.post("/api/auth/login", json={"username": "other", "password": "another-pass-456"}).json()["data"]["token"]
    assert api.get(f"/api/campaigns/{cid}", headers={"Authorization": f"Bearer {t2}"}).status_code == 404
