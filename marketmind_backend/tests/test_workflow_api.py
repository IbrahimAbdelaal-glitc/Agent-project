"""Orchestrator + API + end-to-end tests (fake sentiment, mock LLM, simulation mode)."""

import sqlite3

import pytest

from .conftest import BRIEF, FakeSentiment


def create(client, brief=None, user="default"):
    r = client.post("/api/campaigns/create", json=brief or BRIEF, headers={"X-User-Id": user})
    assert r.status_code == 201, r.json()
    return r.json()["data"]


def test_envelope_and_health(client):
    body = client.get("/api/health").json()
    assert body["success"] is True and body["error"] is None and body["data"]["simulation_mode"] is True


def test_workflow_stops_at_approval_checkpoint(client):
    d = create(client)
    assert d["campaign"]["workflow_status"] == "awaiting_approval"
    assert d["workflow"]["waiting_for"]["type"] == "approval_required"
    assert d["workflow"]["next"] == ["human_review"]
    assert [h["step"] for h in d["workflow"]["history"]] == ["validate", "strategy_content", "persist_drafts"]
    assert all(p["status"] == "Pending Approval" for p in d["posts"])
    assert d["strategy"]["target_audience"] == "Potential buyers"


def test_reject_all_ends_workflow_without_execution(client):
    d = create(client)
    cid = d["campaign"]["id"]
    r = client.post(f"/api/campaigns/{cid}/approve", json={"reject_all": True})
    data = r.json()["data"]
    assert data["campaign"]["workflow_status"] == "rejected"
    assert all(p["status"] == "Rejected" for p in data["posts"])
    assert client.post(f"/api/campaigns/{cid}/analyze").status_code == 409


def test_regenerate_after_rejection(client):
    cid = create(client)["campaign"]["id"]
    client.post(f"/api/campaigns/{cid}/approve", json={"reject_all": True})
    data = client.post(f"/api/campaigns/{cid}/regenerate").json()["data"]
    assert data["campaign"]["workflow_status"] == "awaiting_approval"
    assert len(client.get("/api/campaigns/%d/workflow" % cid).json()["data"]["runs"]) == 2


def test_cannot_approve_twice_or_analyze_early(client):
    cid = create(client)["campaign"]["id"]
    assert client.post(f"/api/campaigns/{cid}/analyze").status_code == 409  # nothing executed yet
    assert client.post(f"/api/campaigns/{cid}/approve", json={"approve_all": True}).status_code == 200
    r = client.post(f"/api/campaigns/{cid}/approve", json={"approve_all": True})
    assert r.status_code == 409 and r.json()["success"] is False


def test_unsupported_platform_returns_clear_error(client):
    r = client.post("/api/campaigns/create", json={**BRIEF, "platform": "LinkedIn"})
    msg = r.json()["error"]["message"].lower()
    assert r.status_code == 422 and "linkedin" in msg and "supported: facebook, instagram and tiktok" in msg


def test_validation_errors_are_structured(client):
    r = client.post("/api/campaigns/create", json={**BRIEF, "budget": -5})
    body = r.json()
    assert r.status_code == 422 and body["error"]["code"] == "validation_error" and "budget" in body["error"]["message"]


def test_user_isolation(client):
    cid = create(client, user="alice")["campaign"]["id"]
    assert client.get(f"/api/campaigns/{cid}", headers={"X-User-Id": "bob"}).status_code == 404
    assert client.get("/api/campaigns/", headers={"X-User-Id": "bob"}).json()["data"] == []
    assert client.get("/api/campaigns/", headers={"X-User-Id": "bad user!"}).status_code == 400


def test_edit_resets_approval(client):
    d = create(client)
    pid = d["posts"][0]["id"]
    r = client.patch(f"/api/posts/{pid}", json={"caption": "New caption"})
    assert r.json()["data"]["caption"] == "New caption" and r.json()["data"]["status"] == "Pending Approval"


def test_metrics_rules_follow_publishing_state(client):
    d = create(client)
    cid, pid = d["campaign"]["id"], d["posts"][0]["id"]
    m = {"post_id": pid, "likes": 1, "comments": 1, "shares": 1, "reach": 10, "impressions": 10, "clicks": 1, "conversions": 0}
    r = client.post(f"/api/campaigns/{cid}/metrics", json={"data_source": "simulated", "metrics": [m]})
    assert r.status_code == 422  # not approved yet
    client.post(f"/api/campaigns/{cid}/approve", json={"approve_all": True, "publish_mode": "publish_now"})
    r = client.post(f"/api/campaigns/{cid}/metrics", json={"data_source": "real", "metrics": [m]})
    assert r.status_code == 422 and "not published live" in r.json()["error"]["message"]
    bad = {**m, "clicks": 50}
    assert client.post(f"/api/campaigns/{cid}/metrics", json={"data_source": "simulated", "metrics": [bad]}).status_code == 422


def test_full_campaign_lifecycle(client):
    # 1-4. create -> strategy -> content -> drafts saved
    d = create(client)
    cid = d["campaign"]["id"]
    pids = [p["id"] for p in d["posts"]]
    assert len(pids) == 4 and d["strategy"]["kpi_targets"]

    # unapproved content cannot be published
    assert client.post("/api/social/publish", json={"post_id": pids[0]}).json()["data"]["outcome"] == "refused"

    # 5. review: approve 3, reject 1, simulate immediately
    decisions = [{"post_id": p, "decision": "approve"} for p in pids[:3]] + [{"post_id": pids[3], "decision": "reject"}]
    data = client.post(f"/api/campaigns/{cid}/approve", json={"decisions": decisions, "publish_mode": "publish_now"}).json()["data"]
    statuses = {p["id"]: p["status"] for p in data["posts"]}
    assert [statuses[p] for p in pids] == ["Simulated", "Simulated", "Simulated", "Rejected"]
    assert data["campaign"]["status"] == "Active" and data["campaign"]["workflow_status"] == "awaiting_data"

    # 6. no duplicate execution
    again = client.post("/api/social/publish", json={"post_id": pids[0]}).json()["data"]
    assert again["outcome"] == "already_done"

    # 7. analytics not available before data
    assert client.get(f"/api/analytics/{cid}").json()["data"]["performance"]["status"] == "unavailable"

    metrics = [{"post_id": pids[0], "likes": 120, "comments": 30, "shares": 10, "reach": 2000, "impressions": 3000, "clicks": 60, "conversions": 3},
               {"post_id": pids[1], "likes": 20, "comments": 2, "shares": 1, "reach": 1500, "impressions": 2500, "clicks": 10, "conversions": 0},
               {"post_id": pids[2], "likes": 60, "comments": 10, "shares": 5, "reach": 1200, "impressions": 1800, "clicks": 30, "conversions": 1}]
    assert client.post(f"/api/campaigns/{cid}/metrics", json={"data_source": "simulated", "metrics": metrics}).status_code == 201
    comments = ["Great jacket!", "Terrible delivery", "bad stitching", "awful zipper", "Is there a blue one?", "بكام؟"]
    client.post(f"/api/campaigns/{cid}/comments",
                json={"data_source": "simulated", "comments": [{"text": t, "post_id": pids[0]} for t in comments]})

    # 8-9. analytics + sentiment + recommendations (resumes the workflow)
    out = client.post(f"/api/campaigns/{cid}/analyze").json()["data"]
    assert out["workflow_status"] == "completed"
    perf = out["analytics"]["performance"]
    assert perf["data_label"] == "simulated"
    assert perf["kpis"]["campaign_engagement_rate"] == round(258 / 4700 * 100, 2)
    assert perf["kpis"]["campaign_ctr"] == round(100 / 7300 * 100, 2)
    aud = out["analytics"]["audience"]
    assert aud["sentiment"]["unsupported"] == 0 and aud["valid_for_decisions"] is True
    assert aud["sentiment"]["distribution"] == {"negative": 3, "neutral": 2, "positive": 1}
    assert aud["sentiment"]["language_distribution"] == {"en": 5, "ar": 1}
    assert aud["result_origin"] == "model-generated" and aud["comment_sources"] == {"simulated": 6}
    rules = [r["rule_id"] for r in out["recommendations"]]
    assert "R4_NEGATIVE_SENTIMENT" in rules and "R7_QUESTIONS" in rules
    assert all(r["confidence"] == "low" for r in out["recommendations"] if r["rule_id"] != "R7_QUESTIONS")

    # decision tracking
    rec_id = out["recommendations"][0]["id"]
    acc = client.patch(f"/api/recommendations/{rec_id}", json={"status": "accepted"}).json()["data"]
    assert acc["status"] == "accepted" and acc["baseline"]["data_label"] == "simulated"
    tracking = client.get(f"/api/campaigns/{cid}/recommendations").json()["data"]["decision_tracking"]
    assert tracking[0]["status"] == "not_yet_measurable"

    # re-analysis after completion keeps accepted decisions, supersedes old proposals
    client.post(f"/api/campaigns/{cid}/analyze")
    recs = client.get(f"/api/campaigns/{cid}/recommendations").json()["data"]["recommendations"]
    assert any(r["id"] == rec_id and r["status"] == "accepted" for r in recs)

    # 10. dashboard reflects it, labelled
    dash = client.get("/api/dashboard/summary").json()["data"]
    assert dash["performance"]["data_labels"] == ["simulated"] and dash["campaigns_total"] == 1


def test_sentiment_unavailable_is_handled(settings):
    from fastapi.testclient import TestClient
    from app.main import create_app
    from app.orchestrator.service import MarketMindService
    svc = MarketMindService(settings, sentiment=FakeSentiment(available=False))
    with TestClient(create_app(svc)) as c:
        d = create(c)
        cid = d["campaign"]["id"]
        c.post(f"/api/campaigns/{cid}/approve", json={"approve_all": True, "publish_mode": "publish_now"})
        c.post(f"/api/campaigns/{cid}/comments", json={"data_source": "manual", "comments": [{"text": "bad"}] * 5})
        out = c.post(f"/api/campaigns/{cid}/analyze").json()["data"]
        assert out["analytics"]["audience"]["status"] == "model_unavailable"
        assert not any(r["rule_id"].startswith("R4") for r in out["recommendations"])
    svc.close()


def test_transient_error_is_retried(service, brief, monkeypatch):
    calls = {"n": 0}
    original = service.repo.save_strategy

    def flaky(cid, strategy):
        calls["n"] += 1
        if calls["n"] == 1:
            raise sqlite3.OperationalError("database is locked")
        return original(cid, strategy)

    monkeypatch.setattr(service.repo, "save_strategy", flaky)
    from app.schemas.models import CampaignBrief
    d = service.create_campaign("default", CampaignBrief(**brief))
    assert calls["n"] == 2 and d["campaign"]["workflow_status"] == "awaiting_approval"


def test_workflow_survives_restart(settings, brief):
    from app.orchestrator.service import MarketMindService
    from app.schemas.models import ApprovalRequest, CampaignBrief
    s1 = MarketMindService(settings, sentiment=FakeSentiment())
    cid = s1.create_campaign("default", CampaignBrief(**brief))["campaign"]["id"]
    s1.close()
    s2 = MarketMindService(settings, sentiment=FakeSentiment())  # new process, same checkpoint DB
    out = s2.approve("default", cid, ApprovalRequest(approve_all=True))
    assert out["campaign"]["workflow_status"] == "awaiting_data"
    s2.close()


def test_platform_capabilities_exposed(client):
    caps = client.get("/api/system/status").json()["data"]["platforms"]
    assert caps["LinkedIn"]["strategy"] is False and caps["Facebook"]["live_publishing"] is True
    assert caps["TikTok"]["strategy"] is True and caps["TikTok"]["live_publishing"] is True


def test_uncertain_sentiment_blocks_sentiment_recommendations(settings):
    from fastapi.testclient import TestClient
    from app.main import create_app
    from app.orchestrator.service import MarketMindService
    svc = MarketMindService(settings, sentiment=FakeSentiment(confident=False))
    with TestClient(create_app(svc)) as c:
        cid = create(c)["campaign"]["id"]
        c.post(f"/api/campaigns/{cid}/approve", json={"approve_all": True, "publish_mode": "publish_now"})
        c.post(f"/api/campaigns/{cid}/comments", json={"data_source": "manual",
                                                      "comments": [{"text": "bad service"}] * 6})
        out = c.post(f"/api/campaigns/{cid}/analyze").json()["data"]
        aud = out["analytics"]["audience"]
        assert aud["sentiment"]["uncertain"] == 6 and aud["valid_for_decisions"] is False
        assert not any(r["rule_id"].startswith(("R4", "R8")) for r in out["recommendations"])
    svc.close()


def test_duplicate_scheduling_is_idempotent(client):
    d = create(client)
    cid, pid = d["campaign"]["id"], d["posts"][0]["id"]
    client.post(f"/api/campaigns/{cid}/approve", json={"approve_all": True})
    first = client.post("/api/posts/schedule", json={"post_ids": [pid]}).json()["data"][0]
    second = client.post("/api/posts/schedule", json={"post_ids": [pid]}).json()["data"][0]
    assert first["scheduled"] and second["scheduled"] and first["scheduled_at"] == second["scheduled_at"]
    client.post("/api/social/publish", json={"post_id": pid})
    third = client.post("/api/posts/schedule", json={"post_ids": [pid]}).json()["data"][0]
    assert third["scheduled"] is False  # already simulated: cannot be re-scheduled
    attempts = client.get(f"/api/posts/{pid}/attempts").json()["data"]
    assert len(attempts) == 1
