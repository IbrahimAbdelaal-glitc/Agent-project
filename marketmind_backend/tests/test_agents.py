import pytest

from app.agents.campaign_execution import CampaignExecutionAgent
from app.agents.decision_optimization import DecisionOptimizationAgent
from app.agents.strategy_content import StrategyContentAgent, StrategyValidationError
from app.db.repository import MarketMindRepository
from app.legacy import campaign_analytics as team_kpi
from app.schemas.enums import ExecutionMode, Platform
from app.schemas.models import CampaignBrief
from app.services.llm import LLMError, LLMResult, MockLLM
from app.services.social.adapters import AdapterResult


# ---------------- Agent 1 ----------------

@pytest.mark.parametrize("platform", ["Facebook", "Instagram", "TikTok"])
@pytest.mark.parametrize("goal", ["Sales", "Brand Awareness", "Engagement"])
def test_strategy_for_every_supported_combination(settings, brief, platform, goal):
    brief.update(platform=platform, goal=goal)
    out = StrategyContentAgent(MockLLM(), settings).run(CampaignBrief(**brief))
    s = out["strategy"]
    assert s["platform"] == platform and s["kpi_targets"] and s["content_calendar"]
    assert len(out["posts"]) == len(s["content_calendar"]) == 4
    assert len({p["caption"] for p in out["posts"]}) == len(out["posts"])  # distinct posts
    assert all(p["generated_by"] == "template" for p in out["posts"])


# X and LinkedIn were removed from scope on 2026-12-15 and must be rejected explicitly.
# (TikTok was added to scope later the same day; it is covered by the supported-platform test.)
@pytest.mark.parametrize("platform", ["LinkedIn", "X"])
def test_unsupported_platform_is_explicit(settings, brief, platform):
    brief["platform"] = platform
    with pytest.raises(StrategyValidationError, match="not supported"):
        StrategyContentAgent(MockLLM(), settings).run(CampaignBrief(**brief))


def test_team_strategy_values_are_reused(settings, brief):
    s = StrategyContentAgent(MockLLM(), settings).build_strategy(CampaignBrief(**brief))
    assert s.target_audience == "Potential buyers"           # team rule for 'sales'
    assert s.budget_allocation == {"Content Creation": 360.0, "Paid Advertising": 600.0,
                                   "Testing and Optimization": 240.0}


class FakeLLM:
    name = "fake"

    def __init__(self, fail=False):
        self.fail, self.prompts = fail, []

    def generate(self, prompt, *, max_tokens=300, temperature=0.7):
        self.prompts.append(prompt)
        if self.fail:
            raise LLMError("provider down")
        return LLMResult(text=f"LLM caption #{len(self.prompts)}", provider="fake", model="m")


def test_llm_path_uses_notebook_prompt(settings, brief):
    llm = FakeLLM()
    out = StrategyContentAgent(llm, settings).run(CampaignBrief(**brief))
    assert out["posts"][0]["generated_by"] == "llm:fake/m"
    assert "Do not invent customer reviews" in llm.prompts[0]


def test_llm_failure_falls_back_to_templates(settings, brief):
    out = StrategyContentAgent(FakeLLM(fail=True), settings).run(CampaignBrief(**brief))
    assert all(p["generated_by"] == "template" for p in out["posts"])


# ---------------- Agent 2 ----------------

def _approved_post(repo, platform="Facebook", text="Hello world"):
    cid = repo.create_campaign("u", {"name": "C", "platform": platform})
    pid = repo.add_generated_post(cid, {"platform": platform, "caption": text, "hashtags": ["#t"]})
    return cid, pid


class FakeLiveAdapter:
    name, simulated = "fake_live", False

    def __init__(self, ok=True):
        self.ok, self.calls = ok, 0

    def publish(self, platform, text):
        self.calls += 1
        return AdapterResult(ok=self.ok, simulated=False, platform_post_id="fb_123" if self.ok else None,
                             error=None if self.ok else "HTTP 400")


def test_unapproved_post_is_never_executed(settings, tmp_path):
    repo = MarketMindRepository(str(tmp_path / "e.db"))
    _, pid = _approved_post(repo)
    agent = CampaignExecutionAgent(repo, settings)
    assert agent.publish(pid).outcome == "refused"
    assert agent.schedule([pid])[0]["scheduled"] is False
    assert repo.publish_attempts(pid) == []


def test_simulation_is_labelled_and_not_repeated(settings, tmp_path):
    repo = MarketMindRepository(str(tmp_path / "e.db"))
    _, pid = _approved_post(repo)
    repo.review_post(pid, "approve")
    agent = CampaignExecutionAgent(repo, settings)
    r1 = agent.publish(pid)
    assert r1.outcome == "simulated" and r1.post_status.value == "Simulated"
    assert repo.get_post_ext(pid)["status"] != "Published"
    assert agent.publish(pid).outcome == "already_done"
    assert len(repo.publish_attempts(pid)) == 1


def test_simulation_validates_platform_limits(settings, tmp_path):
    repo = MarketMindRepository(str(tmp_path / "e.db"))
    # (was X with its 280 limit; X removed from scope 2026-12-15 -> Instagram's 2,200 limit)
    _, pid = _approved_post(repo, platform="Instagram", text="x" * 2300)
    repo.review_post(pid, "approve")
    res = CampaignExecutionAgent(repo, settings).publish(pid)
    assert res.outcome == "failed" and "2200" in res.message


def test_live_is_refused_in_simulation_mode(settings, tmp_path):
    repo = MarketMindRepository(str(tmp_path / "e.db"))
    _, pid = _approved_post(repo)
    repo.review_post(pid, "approve")
    adapter = FakeLiveAdapter()
    agent = CampaignExecutionAgent(repo, settings, live_adapter_factory=lambda p, s: adapter)
    assert agent.publish(pid, ExecutionMode.LIVE, confirm_live=True).outcome == "refused"
    assert adapter.calls == 0


def test_live_requires_confirmation_and_publishes_once(settings, tmp_path, monkeypatch):
    monkeypatch.setenv("SOCIAL_SIMULATION_MODE", "false")
    monkeypatch.setenv("AUTH_MODE", "token")
    monkeypatch.setenv("AUTH_SECRET_KEY", "x" * 40)
    from app.core.config import get_settings
    get_settings.cache_clear()
    live_settings = get_settings()
    repo = MarketMindRepository(str(tmp_path / "e.db"))
    _, pid = _approved_post(repo)
    repo.review_post(pid, "approve")
    adapter = FakeLiveAdapter()
    agent = CampaignExecutionAgent(repo, live_settings, live_adapter_factory=lambda p, s: adapter)
    assert agent.publish(pid, ExecutionMode.LIVE, confirm_live=False).outcome == "refused"
    res = agent.publish(pid, ExecutionMode.LIVE, confirm_live=True)
    assert res.outcome == "published" and res.platform_post_id == "fb_123"
    assert agent.publish(pid, ExecutionMode.LIVE, confirm_live=True).outcome == "already_done"
    assert adapter.calls == 1


def test_live_failure_marks_failed_and_records_error(settings, tmp_path, monkeypatch):
    monkeypatch.setenv("SOCIAL_SIMULATION_MODE", "false")
    monkeypatch.setenv("AUTH_MODE", "token")
    monkeypatch.setenv("AUTH_SECRET_KEY", "x" * 40)
    from app.core.config import get_settings
    get_settings.cache_clear()
    repo = MarketMindRepository(str(tmp_path / "e.db"))
    _, pid = _approved_post(repo)
    repo.review_post(pid, "approve")
    agent = CampaignExecutionAgent(repo, get_settings(), live_adapter_factory=lambda p, s: FakeLiveAdapter(ok=False))
    res = agent.publish(pid, ExecutionMode.LIVE, confirm_live=True)
    assert res.outcome == "failed" and res.post_status.value == "Failed"
    assert repo.publish_attempts(pid)[0]["error"] == "HTTP 400"


def test_live_not_implemented_platform_is_refused(settings, tmp_path, monkeypatch):
    monkeypatch.setenv("SOCIAL_SIMULATION_MODE", "false")
    monkeypatch.setenv("AUTH_MODE", "token")
    monkeypatch.setenv("AUTH_SECRET_KEY", "x" * 40)
    from app.core.config import get_settings
    get_settings.cache_clear()
    repo = MarketMindRepository(str(tmp_path / "e.db"))
    # 2026-12-15: Instagram live publishing is now implemented, but only through a connected account.
    # Without a connection it must still be refused, explicitly, and nothing may be sent.
    _, pid = _approved_post(repo, platform="Instagram")
    repo.review_post(pid, "approve")
    res = CampaignExecutionAgent(repo, get_settings()).publish(pid, ExecutionMode.LIVE, confirm_live=True)
    assert res.outcome == "refused" and "not connected" in res.message
    assert repo.publish_attempts(pid) == []


# ---------------- KPI definitions (team module) ----------------

def test_engagement_rate_and_ctr_are_separate():
    k = team_kpi.calculate_kpis({"post_id": 1, "likes": 100, "comments": 20, "shares": 30, "reach": 1000,
                                 "impressions": 1500, "clicks": 50, "conversions": 10})
    assert k["engagement_rate"] == 15.0   # (100+20+30)/1000
    assert k["ctr"] == 3.33               # 50/1500
    assert k["conversion_rate"] == 20.0


# ---------------- Agent 4 ----------------

def _perf(label="real", n=4, er=2.0, ctr=0.5, conv=1.0):
    per_post = [{"post_id": i, "engagement_rate": er + i, "conversion_rate": conv * i, "ctr": ctr,
                 "content_type": f"T{i % 2}", "cta": "Shop now", "posted_hour_utc": 12 + 7 * (i % 2),
                 "recorded_at": "2026-12-10 10:00:00"} for i in range(1, n + 1)]
    return {"status": "available", "data_label": label,
            "kpis": {"total_posts": n, "total_clicks": 100, "campaign_engagement_rate": er, "campaign_ctr": ctr,
                     "campaign_conversion_rate": conv, "average_frequency": 1.2},
            "kpi_comparison": [{"metric": "engagement_rate", "actual": er, "target": 5.0, "met": er >= 5},
                               {"metric": "ctr", "actual": ctr, "target": 1.0, "met": ctr >= 1}],
            "per_post": per_post, "best_post": per_post[-1], "worst_post": per_post[0],
            "by_content_type": [{"group": "T1", "posts": 2, "avg_engagement_rate": 4.0},
                                {"group": "T0", "posts": 2, "avg_engagement_rate": 2.0}],
            "by_hour": [{"group": 12, "posts": 2, "avg_engagement_rate": 4.0},
                        {"group": 19, "posts": 2, "avg_engagement_rate": 2.0}]}


def test_no_data_gives_only_data_collection_advice():
    out = DecisionOptimizationAgent().run({"goal": "Sales"}, {"performance": {"status": "unavailable"},
                                                              "audience": {"status": "no_comments"}})
    assert [r["rule_id"] for r in out["recommendations"]] == ["R0_NO_DATA"]


def test_recommendations_cite_evidence_and_estimate():
    out = DecisionOptimizationAgent().run({"goal": "Sales"}, {"performance": _perf(), "audience": {"status": "no_comments"}})
    rules = {r["rule_id"] for r in out["recommendations"]}
    assert {"R1_ENGAGEMENT_GAP", "R1_CTR_GAP", "R3_SCHEDULE"} <= rules
    for r in out["recommendations"]:
        assert r["evidence"] and r["reasoning"] and r["expected_impact"].startswith("Estimate")
        assert r["priority"] in ("high", "medium", "low") and r["confidence"] in ("high", "medium", "low")


def test_simulated_data_forces_low_confidence():
    out = DecisionOptimizationAgent().run({"goal": "Sales"}, {"performance": _perf(label="simulated"),
                                                              "audience": {"status": "no_comments"}})
    assert all(r["confidence"] == "low" for r in out["recommendations"] if r["category"] != "audience")


def test_no_sentiment_recommendation_without_valid_sentiment():
    aud = {"status": "available", "valid_for_decisions": False, "validity_reason": "too few",
           "sentiment": {"percentages": {"negative": 90, "positive": 10}, "analyzed": 2}, "questions": []}
    out = DecisionOptimizationAgent().run({"goal": "Sales"}, {"performance": {"status": "unavailable"}, "audience": aud})
    assert not any(r["rule_id"].startswith("R4") for r in out["recommendations"])
    assert any("Sentiment rules skipped" in s for s in out["skipped_rules"])


def test_negative_sentiment_rule_when_valid():
    aud = {"status": "available", "valid_for_decisions": True, "data_label": "real", "model_accuracy": 0.8,
           "sentiment": {"percentages": {"negative": 60, "positive": 40}, "analyzed": 20},
           "complaint_terms": [{"term": "delivery", "comments": 5}], "questions": []}
    out = DecisionOptimizationAgent().run({"goal": "Sales"}, {"performance": {"status": "unavailable"}, "audience": aud})
    rec = next(r for r in out["recommendations"] if r["rule_id"] == "R4_NEGATIVE_SENTIMENT")
    assert rec["priority"] == "high" and "delivery" in rec["action"]


def test_impact_is_not_claimed_before_new_data():
    accepted = [{"id": 1, "action": "x", "target_metric": "ctr", "baseline": {"ctr": 0.5},
                 "decided_at": "2026-12-11T09:00:00Z"}]
    perf = _perf(ctr=0.9)
    tracking = DecisionOptimizationAgent.evaluate_decisions(accepted, perf)  # data recorded 12-10, before decision
    assert tracking[0]["status"] == "not_yet_measurable"
    for p in perf["per_post"]:
        p["recorded_at"] = "2026-12-12 10:00:00"
    tracking = DecisionOptimizationAgent.evaluate_decisions(accepted, perf)
    assert tracking[0]["status"] == "measured" and tracking[0]["change"] == 0.4


def test_live_refused_with_development_identity(settings, tmp_path, monkeypatch):
    monkeypatch.setenv("SOCIAL_SIMULATION_MODE", "false")
    monkeypatch.setenv("AUTH_MODE", "dev")
    from app.core.config import get_settings
    get_settings.cache_clear()
    repo = MarketMindRepository(str(tmp_path / "e.db"))
    _, pid = _approved_post(repo)
    repo.review_post(pid, "approve")
    adapter = FakeLiveAdapter()
    res = CampaignExecutionAgent(repo, get_settings(), live_adapter_factory=lambda p, s: adapter).publish(
        pid, ExecutionMode.LIVE, confirm_live=True)
    assert res.outcome == "refused" and "AUTH_MODE=token" in res.message and adapter.calls == 0
