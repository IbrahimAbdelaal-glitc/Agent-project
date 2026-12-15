"""Application service used by the API: owns the repository, agents and workflow."""

from __future__ import annotations

import logging
import sqlite3
from pathlib import Path
from typing import Any, Optional

from langgraph.checkpoint.sqlite import SqliteSaver

from app.agents.analytics_audience import AnalyticsAudienceAgent
from app.agents.campaign_execution import CampaignExecutionAgent
from app.agents.decision_optimization import DecisionOptimizationAgent
from app.agents.strategy_content import StrategyContentAgent, StrategyValidationError
from app.core.config import Settings, get_settings
from app.core.errors import AppError, conflict, not_found, unprocessable
from app.db.database_manager import DatabaseError
from app.db.repository import MarketMindRepository
from app.legacy import campaign_analytics as team_kpi
from app.schemas.enums import (
    PLATFORM_CAPABILITIES, CampaignStatus, ExecutionMode, PostStatus, WorkflowStatus,
    campaign_status_from_db, campaign_status_to_db, combine_post_status, platform_supported,
)
from app.schemas.models import (
    ApprovalRequest, CampaignBrief, CampaignOut, CampaignUpdate, CommentsImportRequest, ContentGenerateRequest,
    MetricsImportRequest, PostEdit, PostOut, PublishRequest, RecommendationUpdate, ScheduleRequest,
)
from app.schemas.provenance import execution_provenance, from_data_label, from_generated_by
from app.services.llm import get_llm, llm_status
from app.services.social.connections import PLATFORM_KEY, ConnectionError_, ConnectionService
from app.services.social.providers.base import ProviderError
from app.services.sentiment.service import SentimentService, get_sentiment_service

from .graph import CampaignWorkflow, WorkflowError, run_decision

log = logging.getLogger(__name__)


class MarketMindService:
    def __init__(self, settings: Optional[Settings] = None, sentiment: Optional[SentimentService] = None,
                 execution_agent: Optional[CampaignExecutionAgent] = None) -> None:
        self.settings = settings or get_settings()
        Path(self.settings.database_path).parent.mkdir(parents=True, exist_ok=True)
        Path(self.settings.checkpoint_db_path).parent.mkdir(parents=True, exist_ok=True)
        self.repo = MarketMindRepository(self.settings.database_path)
        self.sentiment = sentiment or get_sentiment_service()
        self.connections = ConnectionService(self.repo, self.settings)
        llm = get_llm(self.settings)
        self.strategy_agent = StrategyContentAgent(llm, self.settings)
        self.execution_agent = execution_agent or CampaignExecutionAgent(self.repo, self.settings,
                                                                         connections=self.connections)
        self.analytics_agent = AnalyticsAudienceAgent(self.repo, self.sentiment, self.settings)
        self.decision_agent = DecisionOptimizationAgent(llm if not self.settings.llm_mock_mode else None)
        self._ckpt_conn = sqlite3.connect(self.settings.checkpoint_db_path, check_same_thread=False)
        self.workflow = CampaignWorkflow(self.repo, SqliteSaver(self._ckpt_conn), self.strategy_agent,
                                         self.execution_agent, self.analytics_agent, self.decision_agent)

    def close(self) -> None:
        self._ckpt_conn.close()

    # ---------------- mapping ----------------

    def _post_out(self, p: dict[str, Any]) -> dict[str, Any]:
        status = combine_post_status(p["status"], p.get("approval_status"), p.get("simulated_at"))
        return PostOut(
            id=p["id"], campaign_id=p["campaign_id"], platform=p["platform"], content=p["content"],
            caption=p.get("caption") or p["content"], hashtags=p.get("hashtags") or [], cta=p.get("cta"),
            content_type=p.get("content_type"), content_topic=p.get("content_topic"),
            variations=p.get("variations") or [], generated_by=p.get("generated_by"), status=status,
            approval_status=p.get("approval_status"), review_note=p.get("review_note"),
            suggested_publish_time=p.get("suggested_publish_time"), scheduled_at=p.get("scheduled_at"),
            published_at=(p.get("published_at") or None) if p["status"] == "Published" else None,
            simulated_at=p.get("simulated_at"), execution_mode=p.get("execution_mode"),
            platform_post_id=p.get("platform_post_id"), permalink=p.get("permalink"), media_url=p.get("media_url"),
            live_outcome_unknown=bool(p.get("live_outcome_unknown_at")),
            content_provenance=from_generated_by(p.get("generated_by")).value,
            execution_provenance=execution_provenance(p["status"], p.get("simulated_at"), p.get("execution_mode")).value,
        ).model_dump(mode="json")

    @staticmethod
    def _counts(rows: list[Any]) -> dict[str, int]:
        counts: dict[str, int] = {}
        for r in rows:
            s = combine_post_status(r["status"], r["approval_status"], r["simulated_at"]).value
            counts[s] = counts.get(s, 0) + 1
        return counts

    def _campaign_out(self, c: dict[str, Any], post_rows: Optional[list] = None) -> dict[str, Any]:
        brief = c.get("brief") or {}
        rows = post_rows if post_rows is not None else self.repo.posts_for_campaign(c["id"])
        return CampaignOut(
            id=c["id"], name=c["name"], product_name=c.get("product_name"),
            product_description=c.get("product_description"), target_audience=c.get("target_audience"),
            goal=c.get("goal"), objective=c.get("objective"), platform=c.get("platform"), budget=c.get("budget"),
            duration_days=c.get("duration_days") or brief.get("duration_days"), country=c.get("country"),
            status=campaign_status_from_db(c["status"], c.get("is_paused")),
            workflow_status=c.get("workflow_status"), created_at=c.get("created_at"),
            updated_at=c.get("updated_at"), post_counts=self._counts(rows),
        ).model_dump(mode="json")

    def _campaign(self, owner: str, cid: int) -> dict[str, Any]:
        c = self.repo.get_campaign_for(owner, cid)
        if not c:
            raise not_found(f"Campaign {cid}")
        return c

    def _thread(self, c: dict[str, Any]) -> str:
        if not c.get("workflow_thread_id"):
            raise conflict("This campaign has no workflow run.")
        return c["workflow_thread_id"]

    def _workflow_view(self, c: dict[str, Any]) -> Optional[dict[str, Any]]:
        if not c.get("workflow_thread_id"):
            return None
        snap = self.workflow.snapshot(c["workflow_thread_id"])
        return {"thread_id": snap["thread_id"], "status": c.get("workflow_status"), "next": snap["next"],
                "waiting_for": snap["waiting_for"], "history": snap["history"], "errors": snap["errors"]}

    # ---------------- campaigns ----------------

    def create_campaign(self, owner: str, brief: CampaignBrief) -> dict[str, Any]:
        if not platform_supported(brief.platform):
            raise unprocessable(PLATFORM_CAPABILITIES[brief.platform]["notes"], {"platform": brief.platform.value})
        brief_json = brief.model_dump(mode="json")
        cid = self.repo.create_campaign(owner, brief_json)
        try:
            self.workflow.start(cid, owner, brief_json)
        except WorkflowError as exc:
            raise AppError(500, "workflow_failed", f"Campaign {cid} was saved but the workflow failed: {exc}",
                           {"campaign_id": cid}) from exc
        detail = self.campaign_detail(owner, cid)
        if detail["campaign"]["workflow_status"] == WorkflowStatus.FAILED.value:
            errors = (detail.get("workflow") or {}).get("errors") or []
            raise unprocessable(errors[-1]["message"] if errors else "Workflow failed", {"campaign_id": cid})
        return detail

    def list_campaigns(self, owner: str) -> list[dict[str, Any]]:
        return [self._campaign_out(c, c.pop("_post_rows")) for c in self.repo.list_campaigns_for(owner)]

    def campaign_detail(self, owner: str, cid: int) -> dict[str, Any]:
        c = self._campaign(owner, cid)
        posts = self.repo.posts_for_campaign(cid)
        return {"campaign": self._campaign_out(c, posts), "strategy": self.repo.latest_strategy(cid),
                "posts": [self._post_out(p) for p in posts], "workflow": self._workflow_view(c),
                "brief": c.get("brief")}

    def update_campaign(self, owner: str, cid: int, upd: CampaignUpdate) -> dict[str, Any]:
        c = self._campaign(owner, cid)
        db_status = is_paused = None
        if upd.status is not None:
            current = campaign_status_from_db(c["status"], c.get("is_paused"))
            if upd.status == CampaignStatus.PAUSED and current != CampaignStatus.ACTIVE:
                raise conflict("Only an Active campaign can be paused.")
            if current == CampaignStatus.COMPLETED and upd.status != CampaignStatus.COMPLETED:
                raise conflict("A completed campaign cannot be reopened.")
            db_status, is_paused = campaign_status_to_db(upd.status)
        self.repo.update_campaign_fields(cid, name=upd.name, db_status=db_status, is_paused=is_paused, budget=upd.budget)
        return self._campaign_out(self._campaign(owner, cid))

    def delete_campaign(self, owner: str, cid: int) -> None:
        self._campaign(owner, cid)
        self.repo.delete_campaign(cid)

    def workflow_status(self, owner: str, cid: int) -> dict[str, Any]:
        c = self._campaign(owner, cid)
        return {"campaign_id": cid, "workflow": self._workflow_view(c), "runs": self.repo.workflow_runs(cid)}

    # ---------------- approval ----------------

    def approve(self, owner: str, cid: int, req: ApprovalRequest) -> dict[str, Any]:
        c = self._campaign(owner, cid)
        thread = self._thread(c)
        waiting = self.workflow.snapshot(thread)["waiting_for"]
        if not waiting or waiting.get("type") != "approval_required":
            raise conflict(f"The campaign is not waiting for approval (workflow status: {c.get('workflow_status')}).")
        try:
            self.workflow.resume(cid, thread, req.model_dump(mode="json"))
        except WorkflowError as exc:
            raise AppError(500, "workflow_failed", str(exc)) from exc
        return self.campaign_detail(owner, cid)

    def regenerate(self, owner: str, cid: int) -> dict[str, Any]:
        c = self._campaign(owner, cid)
        allowed = {WorkflowStatus.REJECTED.value, WorkflowStatus.FAILED.value, WorkflowStatus.AWAITING_APPROVAL.value}
        if c.get("workflow_status") not in allowed:
            raise conflict("Content can be regenerated only before execution (awaiting approval, rejected or failed).")
        for p in self.repo.posts_for_campaign(cid):
            if p.get("approval_status") == "Pending Approval":
                self.repo.review_post(p["id"], "reject", "Superseded by regenerated content")
        try:
            self.workflow.start(cid, owner, c["brief"])
        except WorkflowError as exc:
            raise AppError(500, "workflow_failed", str(exc)) from exc
        return self.campaign_detail(owner, cid)

    # ---------------- posts ----------------

    def list_posts(self, owner: str, status: Optional[str] = None, campaign_id: Optional[int] = None) -> list[dict[str, Any]]:
        if campaign_id is not None:
            self._campaign(owner, campaign_id)
            rows = self.repo.posts_for_campaign(campaign_id)
        else:
            rows = self.repo.posts_for_owner(owner)
        posts = [self._post_out(p) for p in rows]
        if status:
            try:
                PostStatus(status)
            except ValueError as exc:
                raise unprocessable(f"Unknown post status '{status}'") from exc
            posts = [p for p in posts if p["status"] == status]
        return posts

    def edit_post(self, owner: str, pid: int, edit: PostEdit) -> dict[str, Any]:
        if not self.repo.get_post_for(owner, pid):
            raise not_found(f"Post {pid}")
        if edit.media_url:
            url = edit.media_url.strip()
            if not url.lower().startswith("https://"):
                raise unprocessable("The image URL must be a public https:// address (Instagram and TikTok fetch it).")
        try:
            if edit.caption is not None or edit.hashtags is not None or edit.cta is not None:
                self.repo.edit_post(pid, edit.caption, edit.hashtags, edit.cta)
            if edit.media_url is not None:
                self.repo.set_post_media_url(pid, edit.media_url.strip() or None)
        except DatabaseError as exc:
            raise conflict(str(exc)) from exc
        return self._post_out(self.repo.get_post_ext(pid))

    def schedule(self, owner: str, req: ScheduleRequest) -> list[dict[str, Any]]:
        for pid in req.post_ids:
            if not self.repo.get_post_for(owner, pid):
                raise not_found(f"Post {pid}")
        return self.execution_agent.schedule(req.post_ids, req.scheduled_at)

    def publish(self, owner: str, req: PublishRequest) -> dict[str, Any]:
        if not self.repo.get_post_for(owner, req.post_id):
            raise not_found(f"Post {req.post_id}")
        return self.execution_agent.publish(req.post_id, req.mode, req.confirm_live).model_dump(mode="json")

    def dispatch_due(self, owner: str) -> list[dict[str, Any]]:
        mine = {p["id"] for p in self.repo.posts_for_owner(owner)}
        due = [p["id"] for p in self.repo.due_approved_posts() if p["id"] in mine]
        return [self.execution_agent.publish(pid, ExecutionMode.SIMULATION).model_dump(mode="json") for pid in due]

    def publish_attempts(self, owner: str, pid: int) -> list[dict[str, Any]]:
        if not self.repo.get_post_for(owner, pid):
            raise not_found(f"Post {pid}")
        return self.repo.publish_attempts(pid)

    # ---------------- content studio ----------------

    def generate_content(self, req: ContentGenerateRequest) -> dict[str, Any]:
        try:
            return self.strategy_agent.generate_standalone(
                product_name=req.product_name, product_description=req.product_description, platform=req.platform,
                goal=req.goal.value, content_type=req.content_type, target_audience=req.target_audience,
                country=req.country, tone=req.tone, language=req.language, variations=req.variations)
        except StrategyValidationError as exc:
            raise unprocessable(str(exc)) from exc

    # ---------------- analytics inputs ----------------

    def import_metrics(self, owner: str, cid: int, req: MetricsImportRequest) -> dict[str, Any]:
        self._campaign(owner, cid)
        ids = []
        for m in req.metrics:
            post = self.repo.get_post_ext(m.post_id)
            if not post or post["campaign_id"] != cid:
                raise unprocessable(f"Post {m.post_id} does not belong to campaign {cid}")
            if req.data_source.value == "real" and post["status"] != "Published":
                raise unprocessable(f"Post {m.post_id} was not published live; 'real' metrics are impossible for it.")
            if req.data_source.value == "real":
                raise unprocessable("'real' metrics are recorded only by Sync from a connected platform API. "
                                    "Numbers you copy from platform reports are 'manual' (USER_PROVIDED).")
            if req.data_source.value == "simulated" and post["status"] == "Published":
                raise unprocessable(f"Post {m.post_id} is live; record real or manual metrics instead of simulated ones.")
            if post.get("approval_status") not in (None, "Approved"):
                raise unprocessable(f"Post {m.post_id} is not approved, so it cannot have performance data.")
            data = m.model_dump()
            kpi = team_kpi.calculate_kpis({"post_id": m.post_id, **{k: data[k] for k in (
                "likes", "comments", "shares", "reach", "impressions", "clicks", "conversions")}})
            ids.append(self.repo.add_post_metrics(m.post_id, data, req.data_source.value,
                                                  kpi["engagement_rate"], kpi["ctr"]))
        return {"recorded": len(ids), "analytics_ids": ids, "data_source": req.data_source.value}

    def import_comments(self, owner: str, cid: int, req: CommentsImportRequest) -> dict[str, Any]:
        self._campaign(owner, cid)
        if req.data_source.value == "real":
            raise unprocessable("'real' comments are recorded only by Sync from a connected platform API. "
                                "Comments you paste are 'manual' (USER_PROVIDED).")
        try:
            ids = self.repo.add_comments(cid, [c.model_dump() for c in req.comments], req.data_source.value)
        except DatabaseError as exc:
            raise unprocessable(str(exc)) from exc
        return {"recorded": len(ids), "comment_ids": ids, "data_source": req.data_source.value}

    # ---------------- analysis ----------------

    def analyze(self, owner: str, cid: int) -> dict[str, Any]:
        c = self._campaign(owner, cid)
        thread = self._thread(c)
        waiting = self.workflow.snapshot(thread)["waiting_for"]
        if waiting and waiting.get("type") == "awaiting_performance_data":
            try:
                snap = self.workflow.resume(cid, thread, {"action": "analyze"})
            except WorkflowError as exc:
                raise AppError(500, "workflow_failed", str(exc)) from exc
            values = snap["values"]
            return {"analytics": values.get("analytics"), "recommendations": self.repo.recommendations_for(cid),
                    "workflow_status": values.get("workflow_status")}
        if c.get("workflow_status") == WorkflowStatus.COMPLETED.value:
            strategy = self.repo.latest_strategy(cid)
            report = self.analytics_agent.run(cid, strategy)
            run_decision(self.repo, self.decision_agent, cid, strategy, report)
            return {"analytics": report, "recommendations": self.repo.recommendations_for(cid),
                    "workflow_status": c["workflow_status"]}
        raise conflict("Analysis needs approved and executed posts first "
                       f"(workflow status: {c.get('workflow_status')}).")

    def analytics(self, owner: str, cid: int) -> dict[str, Any]:
        self._campaign(owner, cid)
        return self.analytics_agent.run(cid, self.repo.latest_strategy(cid))

    def recommendations(self, owner: str, cid: int, include_history: bool = False) -> dict[str, Any]:
        self._campaign(owner, cid)
        recs = self.repo.recommendations_for(cid, include_history)
        accepted = [r for r in recs if r["status"] == "accepted"]
        perf = self.analytics_agent.performance(cid, self.repo.latest_strategy(cid))
        return {"recommendations": recs,
                "decision_tracking": DecisionOptimizationAgent.evaluate_decisions(accepted, perf)}

    def decide_recommendation(self, owner: str, rec_id: int, upd: RecommendationUpdate) -> dict[str, Any]:
        rec = self.repo.get_recommendation_for(owner, rec_id)
        if not rec:
            raise not_found(f"Recommendation {rec_id}")
        if rec["status"] == "superseded":
            raise conflict("This recommendation was replaced by a newer analysis.")
        baseline = None
        if upd.status == "accepted":
            perf = self.analytics_agent.performance(rec["campaign_id"], self.repo.latest_strategy(rec["campaign_id"]))
            if perf.get("status") == "available":
                k = perf["kpis"]
                baseline = {"engagement_rate": k["campaign_engagement_rate"], "ctr": k["campaign_ctr"],
                            "conversion_rate": k["campaign_conversion_rate"], "data_label": perf["data_label"]}
        self.repo.decide_recommendation(rec_id, upd.status, upd.note, baseline)
        return self.repo.get_recommendation_for(owner, rec_id)

    # ---------------- platform connections ----------------

    def _conn_call(self, fn, *a):
        try:
            return fn(*a)
        except ConnectionError_ as exc:
            raise AppError(exc.status, exc.code, str(exc)) from exc

    def connections_status(self, owner: str) -> dict[str, Any]:
        return {"platforms": self.connections.status(owner),
                "simulation_mode": self.settings.social_simulation_mode,
                "live_publishing_requires": ["SOCIAL_SIMULATION_MODE=false", "AUTH_MODE=token",
                                             "a connected account", "your explicit confirmation per post"]}

    def connection_start(self, owner: str, provider: str) -> dict[str, Any]:
        return self._conn_call(self.connections.start, owner, provider)

    def connection_select_page(self, owner: str, page_id: str) -> dict[str, Any]:
        return {"platforms": self._conn_call(self.connections.select_facebook_page, owner, page_id)}

    def connection_validate(self, owner: str, platform: str) -> dict[str, Any]:
        if platform not in ("facebook", "instagram", "tiktok"):
            raise not_found(f"Platform {platform}")
        return self.connections.validate(owner, platform)

    def connection_disconnect(self, owner: str, platform: str) -> dict[str, Any]:
        removed = self._conn_call(self.connections.disconnect, owner, platform)
        return {"platform": platform, "removed": removed,
                "note": "Local tokens deleted. To revoke the app's access completely, also remove MarketMind in the "
                        "platform's own settings (apps and websites)."}

    # Candidate Page-post metric names to try (Meta renamed several in 2025; the probe reports what works today).
    FB_METRIC_CANDIDATES = ["post_impressions", "post_impressions_unique", "post_impressions_organic_unique",
                            "post_media_view", "post_total_media_view_unique", "post_clicks", "post_clicks_by_type",
                            "post_reactions_by_type_total", "post_engaged_users", "post_video_views"]

    IG_METRIC_CANDIDATES = ["reach", "views", "impressions", "likes", "comments", "shares", "saved",
                            "total_interactions", "profile_visits", "follows"]

    def probe_facebook_metrics(self, owner: str, pid: int, candidates: Optional[list[str]] = None) -> dict[str, Any]:
        return self.probe_metrics(owner, "facebook", pid, candidates)

    def probe_metrics(self, owner: str, platform: str, pid: int, candidates: Optional[list[str]] = None) -> dict[str, Any]:
        display = {"facebook": "Facebook", "instagram": "Instagram"}.get(platform)
        if not display:
            raise unprocessable("Metric probing is available for facebook and instagram.")
        post = self.repo.get_post_for(owner, pid)
        if not post:
            raise not_found(f"Post {pid}")
        if post["platform"] != display or post.get("execution_mode") != "live" or not post.get("platform_post_id"):
            raise unprocessable(f"Choose a {display} post that was published live.")
        default = self.FB_METRIC_CANDIDATES if platform == "facebook" else self.IG_METRIC_CANDIDATES
        try:
            prov = self.connections.provider(owner, platform)
            results = prov.probe_metrics(post["platform_post_id"], candidates or default)
        except ProviderError as exc:
            raise AppError(502, exc.kind, str(exc)) from exc
        return {"post_id": pid, "platform_post_id": post["platform_post_id"], "graph_version":
                self.settings.facebook_graph_version, "results": results,
                "how_to_use": f"Pick working metrics and set {platform.upper()}_"
                              f"{'POST' if platform == 'facebook' else 'MEDIA'}_INSIGHT_METRICS in .env, e.g. "
                              "reach=<metric>,impressions=<metric>,clicks=<metric>"}

    def verify_live(self, owner: str, pid: int, user_confirms_not_published: bool) -> dict[str, Any]:
        if not self.repo.get_post_for(owner, pid):
            raise not_found(f"Post {pid}")
        out = self.execution_agent.verify_live(pid, user_confirms_not_published)
        out["post"] = self._post_out(self.repo.get_post_ext(pid))
        return out

    def sync_campaign(self, owner: str, cid: int) -> dict[str, Any]:
        """Fetches real post data, comments and metrics for this campaign's live posts (REAL_PLATFORM_API)."""
        self._campaign(owner, cid)
        live = self.repo.live_posts_for_campaign(cid)
        if not live:
            return {"campaign_id": cid, "posts": [], "message": "No post of this campaign was published live, so "
                    "there is nothing to fetch from a platform. Simulated posts have no real audience."}
        results = []
        for p in live:
            key = PLATFORM_KEY.get(p["platform"])
            item: dict[str, Any] = {"post_id": p["id"], "platform": p["platform"],
                                    "platform_post_id": p["platform_post_id"], "provenance": "REAL_PLATFORM_API"}
            try:
                prov = self.connections.provider(owner, key)
            except ProviderError as exc:
                item["error"] = exc.as_dict()
                results.append(item)
                continue
            for step in ("post", "comments", "metrics"):
                try:
                    if step == "post":
                        info = prov.get_post(p["platform_post_id"])
                        self.repo.set_post_permalink(p["id"], info.get("permalink"))
                        item["permalink"] = info.get("permalink")
                    elif step == "comments":
                        comments = prov.get_comments(p["platform_post_id"])
                        item["comments_fetched"] = len(comments)
                        item["comments_new"] = self.repo.add_platform_comments(cid, p["id"], comments)
                    else:
                        m = prov.get_insights(p["platform_post_id"])
                        if m.values:          # nothing measured (e.g. private TikTok post): store no snapshot
                            self.repo.add_platform_metrics(p["id"], m.values, m.unavailable, m.raw)
                        elif m.raw.get("reason"):
                            item["metrics_note"] = m.raw["reason"]
                        item["metrics"] = m.values
                        item["unavailable_metrics"] = m.unavailable
                except ProviderError as exc:
                    item.setdefault("unavailable", {})[step] = exc.as_dict()
                    if exc.kind in ("auth_expired", "permission_denied"):
                        self.repo.update_connection_status(owner, key, "expired" if exc.kind == "auth_expired"
                                                           else "revoked", str(exc))
            results.append(item)
        self.repo.log_agent_step(cid, "Platform_Sync", {"live_posts": len(live)},
                                 {"results": [{k: v for k, v in r.items() if k != "metrics"} for r in results]},
                                 "Fetched real post data, comments and metrics from connected platform APIs.")
        from datetime import datetime, timezone
        return {"campaign_id": cid, "posts": results,
                "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}

    # ---------------- dashboard / system ----------------

    def dashboard(self, owner: str) -> dict[str, Any]:
        campaigns = self.list_campaigns(owner)
        posts = self.list_posts(owner)
        status_counts: dict[str, int] = {}
        for p in posts:
            status_counts[p["status"]] = status_counts.get(p["status"], 0) + 1
        # A3: totals are never summed across different data sources. One group per source; the headline
        # shows the most trustworthy group available (real > real+manual > manual > simulated).
        groups: dict[str, dict[str, Any]] = {}
        for c in campaigns:
            perf = self.analytics_agent.performance(c["id"], None)
            if perf.get("status") == "available":
                g = groups.setdefault(perf["data_label"], {"reach": 0, "engagement": 0, "clicks": 0, "impressions": 0,
                                                           "conversions": 0, "campaigns": 0, "unavailable": set()})
                k = perf["kpis"]
                g["campaigns"] += 1
                g["reach"] += k["total_reach"] or 0
                g["engagement"] += k["total_engagement"] or 0
                g["clicks"] += k["total_clicks"] or 0
                g["conversions"] += k["total_conversions"] or 0
                g["impressions"] += perf["total_impressions"] or 0
                g["unavailable"].update(perf.get("unavailable_metrics", []))
        order = ["real", "real+manual", "manual", "simulated"]
        headline = next((lbl for lbl in order if lbl in groups), None)
        by_source = {}
        for lbl, g in groups.items():
            un = g.pop("unavailable")
            g["engagement_rate"] = (round(g["engagement"] / g["reach"] * 100, 2)
                                    if g["reach"] and "reach" not in un else None)
            g["ctr"] = (round(g["clicks"] / g["impressions"] * 100, 2)
                        if g["impressions"] and not {"clicks", "impressions"} & un else None)
            g["unavailable_metrics"] = sorted(un)
            g["provenance"] = from_data_label(lbl)
            by_source[lbl] = g
        head_un = set(by_source[headline]["unavailable_metrics"]) if headline else set()
        totals = {k: (None if k in head_un or (k == "engagement" and {"likes", "comments", "shares"} & head_un)
                      else (by_source[headline][k] if headline else 0))
                  for k in ("reach", "engagement", "clicks", "impressions", "conversions")}
        labels = {headline} if headline else set()
        er = by_source[headline]["engagement_rate"] if headline else None
        ctr = by_source[headline]["ctr"] if headline else None
        return {
            "campaigns_total": len(campaigns),
            "campaigns_by_status": {s.value: sum(1 for c in campaigns if c["status"] == s.value) for s in CampaignStatus},
            "posts_by_status": status_counts,
            "pending_approval": status_counts.get(PostStatus.PENDING_APPROVAL.value, 0),
            "performance": {**totals, "engagement_rate": er, "ctr": ctr,
                            "data_labels": sorted(labels) or ["unavailable"],
                            "provenance": from_data_label(headline),
                            "other_sources_not_included": sorted(set(by_source) - labels)},
            "performance_by_source": by_source,
            "recent_campaigns": campaigns[:5],
            "upcoming_posts": [p for p in posts if p["status"] == PostStatus.SCHEDULED.value][:5],
            "execution_mode": "simulation" if self.settings.social_simulation_mode else "live-enabled",
        }

    def system_status(self) -> dict[str, Any]:
        return {"database": {"path": Path(self.settings.database_path).name,
                             "migrations": self.repo.applied_migrations()},
                "llm": llm_status(self.settings),
                "social": {"simulation_mode": self.settings.social_simulation_mode,
                           "facebook_configured": bool(self.settings.facebook_page_id and self.settings.facebook_page_access_token)},
                "sentiment": self.sentiment.status(),
                "platforms": {p.value: caps for p, caps in PLATFORM_CAPABILITIES.items()}}
