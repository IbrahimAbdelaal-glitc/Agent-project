"""Main Orchestrator: a LangGraph StateGraph that coordinates the four agents.

    START -> validate -> strategy_content -> persist_drafts -> human_review (interrupt)
          -> [approved?] -> execute -> await_data (interrupt) -> analytics -> decision -> finalize -> END
                    \\-> no approved posts -> END (rejected)
    Any node error -> END (failed). Transient errors are retried (RetryPolicy).

State is checkpointed in SQLite, so the workflow survives a backend restart
while it waits for approval or performance data. The approval step is a real
LangGraph interrupt(): the graph stops and continues only when the user
resumes it with their decisions.
"""

from __future__ import annotations

import logging
import sqlite3
from datetime import datetime, timezone
from typing import Any, Literal, Optional

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.errors import GraphInterrupt
from langgraph.types import Command, RetryPolicy, interrupt
from pydantic import ValidationError

from app.agents.analytics_audience import AnalyticsAudienceAgent
from app.agents.campaign_execution import CampaignExecutionAgent
from app.agents.decision_optimization import DecisionOptimizationAgent
from app.agents.strategy_content import StrategyContentAgent, StrategyValidationError
from app.db.repository import MarketMindRepository
from app.schemas.enums import WorkflowStatus
from app.schemas.models import ApprovalRequest, CampaignBrief, GeneratedPost, MarketingStrategy
from app.schemas.state import CampaignState

log = logging.getLogger(__name__)

TRANSIENT = RetryPolicy(max_attempts=3, initial_interval=0.2, retry_on=(sqlite3.OperationalError, TimeoutError, ConnectionError))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _timed(name: str, fn):
    """Logs each workflow stage with its duration and records it in the step history."""
    import functools
    import time as _time

    @functools.wraps(fn)
    def wrapper(state, config):
        t0 = _time.perf_counter()
        try:
            return_value = fn(state, config)
        except GraphInterrupt:
            log.info("stage=%s campaign=%s paused: waiting for user input", name, state.get("campaign_id"))
            raise
        except Exception:
            log.warning("stage=%s campaign=%s FAILED after %.0f ms", name, state.get("campaign_id"),
                        (_time.perf_counter() - t0) * 1000)
            raise
        ms = round((_time.perf_counter() - t0) * 1000)
        log.info("stage=%s campaign=%s %d ms", name, state.get("campaign_id"), ms)
        if isinstance(return_value, dict):
            for entry in return_value.get("history", []) or []:
                if isinstance(entry, dict):
                    entry.setdefault("ms", ms)
        return return_value
    return wrapper


def _step(step: str, status: str, detail: str) -> dict[str, Any]:
    return {"history": [{"step": step, "status": status, "detail": detail, "at": _now()}]}


class WorkflowError(RuntimeError):
    pass


class CampaignWorkflow:
    def __init__(self, repo: MarketMindRepository, checkpointer: BaseCheckpointSaver,
                 strategy_agent: StrategyContentAgent, execution_agent: CampaignExecutionAgent,
                 analytics_agent: AnalyticsAudienceAgent, decision_agent: DecisionOptimizationAgent) -> None:
        self.repo = repo
        self.a1, self.a2, self.a3, self.a4 = strategy_agent, execution_agent, analytics_agent, decision_agent
        self.graph = self._build().compile(checkpointer=checkpointer)

    # ------------------------------------------------------------------ nodes

    def _set(self, state: CampaignState, config: RunnableConfig, status: WorkflowStatus, step: str, error: str | None = None):
        self.repo.set_workflow_state(state["campaign_id"], status.value,
                                     thread_id=config["configurable"]["thread_id"], step=step, error=error)

    def _fail(self, state: CampaignState, config: RunnableConfig, step: str, message: str) -> dict[str, Any]:
        self._set(state, config, WorkflowStatus.FAILED, step, message)
        self.repo.log_error(f"Orchestrator.{step}", f"campaign {state['campaign_id']}: {message}")
        return {"workflow_status": WorkflowStatus.FAILED.value,
                "errors": [{"step": step, "message": message, "at": _now()}], **_step(step, "error", message)}

    def validate(self, state: CampaignState, config: RunnableConfig) -> dict[str, Any]:
        try:
            brief = CampaignBrief.model_validate(state["brief"])
        except ValidationError as exc:
            return self._fail(state, config, "validate", f"Invalid campaign brief: {exc.errors()[0]['msg']}")
        self._set(state, config, WorkflowStatus.GENERATING, "validate")
        return {"brief": brief.model_dump(mode="json"), "workflow_status": WorkflowStatus.GENERATING.value,
                **_step("validate", "ok", "Campaign brief is valid")}

    def strategy_content(self, state: CampaignState, config: RunnableConfig) -> dict[str, Any]:
        brief = CampaignBrief.model_validate(state["brief"])
        try:
            out = self.a1.run(brief)
        except StrategyValidationError as exc:
            return self._fail(state, config, "strategy_content", str(exc))
        strategy = MarketingStrategy.model_validate(out["strategy"]).model_dump(mode="json")
        posts = [GeneratedPost.model_validate(p).model_dump(mode="json") for p in out["posts"]]
        if not posts:
            return self._fail(state, config, "strategy_content", "No posts were generated (campaign shorter than one week).")
        sources = sorted({p["generated_by"] for p in posts})
        return {"strategy": strategy, "generated_posts": posts,
                **_step("strategy_content", "ok", f"Strategy + {len(posts)} posts generated ({', '.join(sources)})")}

    def persist_drafts(self, state: CampaignState, config: RunnableConfig) -> dict[str, Any]:
        cid = state["campaign_id"]
        version = self.repo.save_strategy(cid, state["strategy"])
        post_ids = [self.repo.add_generated_post(cid, p) for p in state["generated_posts"]]
        self.repo.log_agent_step(cid, "Strategy_Content",
                                 {"brief": state["brief"]},
                                 {"strategy_version": version, "post_ids": post_ids},
                                 f"Agent 1 produced strategy v{version} and {len(post_ids)} draft posts for review.")
        self._set(state, config, WorkflowStatus.AWAITING_APPROVAL, "persist_drafts")
        return {"post_ids": post_ids, "workflow_status": WorkflowStatus.AWAITING_APPROVAL.value,
                **_step("persist_drafts", "ok", f"Saved strategy v{version} and {len(post_ids)} drafts (Pending Approval)")}

    def human_review(self, state: CampaignState, config: RunnableConfig) -> dict[str, Any]:
        decision_payload = interrupt({"type": "approval_required", "campaign_id": state["campaign_id"],
                                      "post_ids": state["post_ids"],
                                      "message": "Review the generated posts and approve or reject them."})
        request = ApprovalRequest.model_validate(decision_payload)
        decisions: dict[int, tuple[str, Optional[str]]] = {}
        if request.approve_all or request.reject_all:
            d = "approve" if request.approve_all else "reject"
            decisions = {pid: (d, None) for pid in state["post_ids"]}
        for item in request.decisions:
            if item.post_id not in state["post_ids"]:
                raise WorkflowError(f"Post {item.post_id} does not belong to this workflow run")
            decisions[item.post_id] = (item.decision, item.note)
        for pid, (d, note) in decisions.items():
            self.repo.review_post(pid, d, note)
        approved, rejected = [], []
        for pid in state["post_ids"]:
            status = (self.repo.get_post_ext(pid) or {}).get("approval_status")
            (approved if status == "Approved" else rejected if status == "Rejected" else []).append(pid)
        self.repo.log_agent_step(state["campaign_id"], "Human_Review", {"decisions": len(decisions)},
                                 {"approved": approved, "rejected": rejected},
                                 "User review recorded. Only approved posts move to execution.")
        status = state.get("workflow_status")
        if not approved:
            self._set(state, config, WorkflowStatus.REJECTED, "human_review")
            status = WorkflowStatus.REJECTED.value
        return {"review": request.model_dump(mode="json"), "approved_post_ids": approved, "rejected_post_ids": rejected,
                "publish_mode": request.publish_mode, "workflow_status": status,
                **_step("human_review", "ok", f"{len(approved)} approved, {len(rejected)} rejected")}

    def execute(self, state: CampaignState, config: RunnableConfig) -> dict[str, Any]:
        self._set(state, config, WorkflowStatus.EXECUTING, "execute")
        results = self.a2.execute_approved(state["approved_post_ids"], state.get("publish_mode", "schedule"))
        self.repo.update_campaign_fields(state["campaign_id"], db_status="Active", is_paused=0)
        self.repo.log_agent_step(state["campaign_id"], "Campaign_Execution", {"post_ids": state["approved_post_ids"],
                                 "mode": state.get("publish_mode")}, {"results": results},
                                 "Agent 2 scheduled approved posts" +
                                 (" and ran them in simulation mode." if state.get("publish_mode") == "publish_now" else "."))
        self._set(state, config, WorkflowStatus.AWAITING_DATA, "execute")
        return {"execution_results": results, "workflow_status": WorkflowStatus.AWAITING_DATA.value,
                **_step("execute", "ok", f"{sum(1 for r in results if r.get('scheduled'))} posts scheduled")}

    def await_data(self, state: CampaignState, config: RunnableConfig) -> dict[str, Any]:
        interrupt({"type": "awaiting_performance_data", "campaign_id": state["campaign_id"],
                   "message": "Import metrics/comments when available, then run analysis."})
        self._set(state, config, WorkflowStatus.ANALYZING, "await_data")
        return {"workflow_status": WorkflowStatus.ANALYZING.value, **_step("await_data", "ok", "Analysis requested")}

    def analytics(self, state: CampaignState, config: RunnableConfig) -> dict[str, Any]:
        report = self.a3.run(state["campaign_id"], state.get("strategy"))
        self.repo.log_agent_step(state["campaign_id"], "Analytics_Audience", {},
                                 {"performance": report["performance"].get("status"),
                                  "audience": report["audience"].get("status")},
                                 "Agent 3 analyzed available performance data and comments.")
        return {"analytics": report, **_step("analytics", "ok",
                f"performance={report['performance'].get('status')}, audience={report['audience'].get('status')}")}

    def decision(self, state: CampaignState, config: RunnableConfig) -> dict[str, Any]:
        out = run_decision(self.repo, self.a4, state["campaign_id"], state.get("strategy"), state["analytics"])
        return {"recommendations": out["recommendations"],
                **_step("decision", "ok", f"{len(out['recommendations'])} recommendations")}

    def finalize(self, state: CampaignState, config: RunnableConfig) -> dict[str, Any]:
        self._set(state, config, WorkflowStatus.COMPLETED, "finalize")
        return {"workflow_status": WorkflowStatus.COMPLETED.value, **_step("finalize", "ok", "Workflow completed")}

    # ------------------------------------------------------------------ routing

    @staticmethod
    def _ok_or_end(next_node: str):
        def route(state: CampaignState) -> str:
            return END if state.get("workflow_status") == WorkflowStatus.FAILED.value else next_node
        return route

    @staticmethod
    def _after_review(state: CampaignState) -> Literal["execute", "__end__"]:
        return "execute" if state.get("approved_post_ids") else END

    def _build(self) -> StateGraph:
        g = StateGraph(CampaignState)
        g.add_node("validate", _timed("validate", self.validate))
        g.add_node("strategy_content", _timed("strategy_content", self.strategy_content), retry_policy=TRANSIENT)
        g.add_node("persist_drafts", _timed("persist_drafts", self.persist_drafts), retry_policy=TRANSIENT)
        g.add_node("human_review", _timed("human_review", self.human_review))
        g.add_node("execute", _timed("execute", self.execute), retry_policy=TRANSIENT)
        g.add_node("await_data", _timed("await_data", self.await_data))
        g.add_node("analytics", _timed("analytics", self.analytics), retry_policy=TRANSIENT)
        g.add_node("decision", _timed("decision", self.decision), retry_policy=TRANSIENT)
        g.add_node("finalize", _timed("finalize", self.finalize))

        g.add_edge(START, "validate")
        g.add_conditional_edges("validate", self._ok_or_end("strategy_content"), ["strategy_content", END])
        g.add_conditional_edges("strategy_content", self._ok_or_end("persist_drafts"), ["persist_drafts", END])
        g.add_edge("persist_drafts", "human_review")
        g.add_conditional_edges("human_review", self._after_review, ["execute", END])
        g.add_edge("execute", "await_data")
        g.add_edge("await_data", "analytics")
        g.add_edge("analytics", "decision")
        g.add_edge("decision", "finalize")
        g.add_edge("finalize", END)
        return g

    # ------------------------------------------------------------------ public API

    def _config(self, thread_id: str) -> dict:
        return {"configurable": {"thread_id": thread_id}}

    def _invoke(self, campaign_id: int, thread_id: str, payload: Any) -> dict[str, Any]:
        try:
            self.graph.invoke(payload, self._config(thread_id))
        except Exception as exc:  # retries exhausted or unexpected bug: record, never hide
            log.exception("Workflow error")
            self.repo.set_workflow_state(campaign_id, WorkflowStatus.FAILED.value, thread_id=thread_id,
                                         error=str(exc)[:500])
            self.repo.log_error("Orchestrator", f"campaign {campaign_id}: {exc}")
            raise WorkflowError(str(exc)) from exc
        return self.snapshot(thread_id)

    def start(self, campaign_id: int, owner_id: str, brief: dict[str, Any]) -> dict[str, Any]:
        run_no = len(self.repo.workflow_runs(campaign_id)) + 1
        thread_id = f"campaign-{campaign_id}-run-{run_no}"
        self.repo.set_workflow_state(campaign_id, WorkflowStatus.CREATED.value, thread_id=thread_id, step="start")
        initial: CampaignState = {"campaign_id": campaign_id, "owner_id": owner_id, "brief": brief,
                                  "workflow_status": WorkflowStatus.CREATED.value, "errors": [], "history": []}
        return self._invoke(campaign_id, thread_id, initial)

    def resume(self, campaign_id: int, thread_id: str, value: Any) -> dict[str, Any]:
        return self._invoke(campaign_id, thread_id, Command(resume=value))

    def snapshot(self, thread_id: str) -> dict[str, Any]:
        snap = self.graph.get_state(self._config(thread_id))
        values = dict(snap.values or {})
        waiting = None
        for task in snap.tasks or ():
            for intr in getattr(task, "interrupts", ()) or ():
                waiting = intr.value
        return {"thread_id": thread_id, "next": list(snap.next or ()), "waiting_for": waiting,
                "workflow_status": values.get("workflow_status"), "history": values.get("history", []),
                "errors": values.get("errors", []), "values": values}


def run_decision(repo: MarketMindRepository, agent: DecisionOptimizationAgent, campaign_id: int,
                 strategy: Optional[dict[str, Any]], analytics: dict[str, Any]) -> dict[str, Any]:
    """Shared by the graph node and by re-analysis after the workflow finished."""
    accepted = [r for r in repo.recommendations_for(campaign_id) if r["status"] == "accepted"]
    out = agent.run(strategy, analytics, accepted)
    repo.save_recommendations(campaign_id, out["recommendations"])
    repo.log_agent_step(campaign_id, "Decision_Optimization", {"data_label": out.get("data_label")},
                        {"recommendations": [r["rule_id"] for r in out["recommendations"]],
                         "skipped": out["skipped_rules"]},
                        "Agent 4 produced evidence-based recommendations from Agent 3's report.")
    return out
