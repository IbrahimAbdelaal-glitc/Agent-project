"""Responsiveness safeguards: bounded LLM time per campaign, stage timing, request timing, model-load state."""

from __future__ import annotations

import time

import pytest

from app.agents.strategy_content import StrategyContentAgent
from app.services.llm import BudgetedLLM
from app.schemas.models import CampaignBrief
from app.services.llm import LLMError, LLMResult


class SlowLLM:
    """Simulates an LLM server that is down: every call waits `delay` seconds then fails."""
    name = "slow"

    def __init__(self, delay=0.3, fail=True):
        self.delay, self.fail, self.calls, self.timeout = delay, fail, 0, 60.0

    def generate(self, prompt, *, max_tokens=300, temperature=0.7, timeout=None):
        self.calls += 1
        self.timeouts_seen = getattr(self, "timeouts_seen", []) + [timeout]
        time.sleep(min(self.delay, self.timeout, timeout or self.timeout))
        if self.fail:
            raise LLMError("connection refused")
        return LLMResult(text=f"caption {self.calls}", provider="slow", model="m")


def test_unreachable_llm_is_tried_once_per_campaign_not_once_per_post(settings, brief):
    llm = SlowLLM(delay=0.3)
    t0 = time.perf_counter()
    out = StrategyContentAgent(llm, settings).run(CampaignBrief(**brief))
    elapsed = time.perf_counter() - t0
    assert llm.calls == 1                                   # circuit breaker: no 8 x timeout
    assert len(out["posts"]) >= 4 and all(p["generated_by"] == "template" for p in out["posts"])
    assert elapsed < 2


def test_llm_time_budget_caps_campaign_generation(settings, brief):
    import dataclasses
    settings = dataclasses.replace(settings, llm_campaign_budget_seconds=1.5)
    llm = SlowLLM(delay=0.6, fail=False)                    # slow but working LLM
    t0 = time.perf_counter()
    out = StrategyContentAgent(llm, settings).run(CampaignBrief(**brief))
    elapsed = time.perf_counter() - t0
    assert elapsed < 3.5                                    # budget + one in-flight call, not 8 x 0.6 s + more
    sources = [p["generated_by"] for p in out["posts"]]
    assert sources[0].startswith("llm:") and sources[-1] == "template"   # honest per-post labels


def test_budget_wrapper_passes_remaining_time_per_call_without_mutating_provider():
    llm = SlowLLM(delay=0, fail=False)
    BudgetedLLM(llm, 30).generate("x")
    assert llm.timeout == 60.0 and 0 < llm.timeouts_seen[0] <= 30


def test_workflow_history_records_stage_durations(service, brief):
    from app.schemas.models import CampaignBrief as CB
    res = service.create_campaign("u1", CB(**brief))
    hist = service.workflow_status("u1", res["campaign"]["id"])["workflow"]["history"]
    stages = {h["step"]: h for h in hist}
    assert {"validate", "strategy_content", "persist_drafts"} <= set(stages)
    assert all(isinstance(h.get("ms"), int) and h["ms"] >= 0 for h in hist)


def test_api_reports_response_time_header(client):
    r = client.get("/api/health")
    assert r.status_code == 200 and int(r.headers["X-Response-Time-ms"]) >= 0


def test_sentiment_status_reports_load_state(settings, tmp_path, monkeypatch):
    from tests.test_sentiment_v2 import build_tiny_checkpoint
    from app.core.config import get_settings
    from app.services.sentiment.transformer_service import TransformerSentimentService
    d = build_tiny_checkpoint(tmp_path / "v2")
    monkeypatch.setenv("SENTIMENT_V2_MODEL_DIR", str(d)); get_settings.cache_clear()
    svc = TransformerSentimentService(get_settings())
    assert svc.status()["state"] == "not_loaded"
    svc.predict(["good"])
    st = svc.status()
    assert st["state"] == "loaded" and st["load_seconds"] is not None and st["load_seconds"] >= 0
    import dataclasses
    missing = TransformerSentimentService(dataclasses.replace(get_settings(),
                                                              sentiment_v2_model_dir=str(tmp_path / "none")))
    with pytest.raises(Exception):
        missing.predict(["good"])
    assert missing.status()["state"] == "failed"
