"""Agent 3: Analytics & Audience Intelligence.

Performance: the team's campaign_analytics module (validate_posts,
calculate_kpis, analyze_campaign, generate_insights) is called unchanged.
  Engagement rate = (likes + comments + shares) / reach x 100
  CTR             = clicks / impressions x 100
  Conversion rate = conversions / clicks x 100
  Frequency       = impressions / reach

Audience: the team's sentiment model through SentimentService.

Data honesty:
  * Every number carries its data source (real / manual / simulated).
  * When real or manual data exists, simulated rows are left out of the
    headline KPIs and only counted.
  * Legacy analytics rows (from before the migration) hold CTR in their
    engagement_rate column and are ignored for engagement.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Optional

from app.core.config import Settings, get_settings
from app.db.repository import MarketMindRepository
from app.legacy import campaign_analytics as team_kpi
import json

from app.schemas.provenance import Provenance, from_data_label, from_data_source
from app.services.sentiment.keywords import keywords
from app.services.sentiment.service import SentimentUnavailableError

log = logging.getLogger(__name__)

FORMULAS = {
    "engagement_rate": "(likes + comments + shares) / reach x 100",
    "ctr": "clicks / impressions x 100",
    "conversion_rate": "conversions / clicks x 100",
    "frequency": "impressions / reach",
}
METRIC_KEYS = ("likes", "comments", "shares", "reach", "impressions", "clicks", "conversions")
# Inputs each KPI needs. If a platform does not provide an input, the KPI is UNAVAILABLE (never 0).
KPI_INPUTS = {
    "engagement_rate": {"likes", "comments", "shares", "reach"},
    "ctr": {"clicks", "impressions"},
    "conversion_rate": {"conversions", "clicks"},
    "frequency": {"impressions", "reach"},
}
TOTAL_INPUT = {"total_reach": "reach", "total_clicks": "clicks", "total_conversions": "conversions"}


def _unavailable(row: dict) -> set[str]:
    raw = row.get("unavailable_json")
    if not raw:
        return set()
    try:
        return set(json.loads(raw))
    except (TypeError, ValueError):
        return set()


def _hour(ts: Optional[str]) -> Optional[int]:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace(" ", "T").replace("Z", "")).hour
    except ValueError:
        return None


class AnalyticsAudienceAgent:
    name = "analytics_audience"

    def __init__(self, repo: MarketMindRepository, sentiment: Any,
                 settings: Optional[Settings] = None) -> None:
        self.repo = repo
        self.sentiment = sentiment
        self.settings = settings or get_settings()

    # ---------------- performance ----------------

    def performance(self, campaign_id: int, strategy: Optional[dict[str, Any]]) -> dict[str, Any]:
        rows = [r for r in self.repo.metric_rows(campaign_id) if r.get("data_source")]
        legacy_rows = sum(1 for r in self.repo.metric_rows(campaign_id) if not r.get("data_source"))
        if not rows:
            return {"status": "unavailable", "reason": "No performance data has been recorded for this campaign.",
                    "provenance": [Provenance.UNAVAILABLE.value],
                    "legacy_rows_ignored": legacy_rows, "formulas": FORMULAS}

        history: dict[int, list[dict]] = defaultdict(list)
        for r in rows:
            history[r["post_id"]].append(r)
        latest = {pid: snaps[-1] for pid, snaps in history.items()}

        sources = defaultdict(int)
        for r in latest.values():
            sources[r["data_source"]] += 1
        non_sim = {pid: r for pid, r in latest.items() if r["data_source"] != "simulated"}
        used = non_sim or latest
        if non_sim:
            label = "real" if all(r["data_source"] == "real" for r in non_sim.values()) else (
                "manual" if all(r["data_source"] == "manual" for r in non_sim.values()) else "real+manual")
        else:
            label = "simulated"

        team_posts = [{"post_id": pid, **{k: int(r[k] or 0) for k in METRIC_KEYS}} for pid, r in used.items()]
        report = team_kpi.analyze_campaign(team_posts)
        insights = team_kpi.generate_insights(report)

        # Platform APIs do not provide every metric (e.g. conversions never; reach only for some posts).
        # The team formulas would turn a missing input into 0%; those KPIs are reported as UNAVAILABLE instead.
        missing_by_post = {pid: _unavailable(r) for pid, r in used.items()}
        missing_any: set[str] = set().union(*missing_by_post.values()) if missing_by_post else set()
        kpi_unavailable = {k for k, needs in KPI_INPUTS.items() if needs & missing_any}
        # A rate whose denominator is 0 (e.g. reach 0 because only the owner saw the post) is undefined, not 0%.
        denominators = {"engagement_rate": "reach", "frequency": "reach", "ctr": "impressions",
                        "conversion_rate": "clicks"}
        totals = {m: sum(int(r[m] or 0) for r in used.values()) for m in ("reach", "impressions", "clicks")}
        zero_denominator = {k for k, d in denominators.items() if d not in missing_any and totals[d] == 0}
        kpi_unavailable |= zero_denominator
        if kpi_unavailable:
            report["campaign_engagement_rate"] = None if "engagement_rate" in kpi_unavailable else report["campaign_engagement_rate"]
            report["campaign_ctr"] = None if "ctr" in kpi_unavailable else report["campaign_ctr"]
            report["campaign_conversion_rate"] = None if "conversion_rate" in kpi_unavailable else report["campaign_conversion_rate"]
            report["average_frequency"] = None if "frequency" in kpi_unavailable else report["average_frequency"]
            if "engagement_rate" in kpi_unavailable:
                report["performance_status"] = None
            if "conversion_rate" in kpi_unavailable:      # the team ranks best/worst by conversion rate
                report["best_post"] = report["worst_post"] = None
            for total, metric in TOTAL_INPUT.items():
                if metric in missing_any:
                    report[total] = None
            if {"likes", "comments", "shares"} & missing_any:
                report["total_engagement"] = None
            for res in report["post_results"]:
                miss = missing_by_post.get(res["post_id"], set())
                row = used[res["post_id"]]
                for k, needs in KPI_INPUTS.items():
                    if needs & miss or (k in denominators and int(row[denominators[k]] or 0) == 0
                                        and denominators[k] not in miss):
                        res[k] = None
            insights = []
            if kpi_unavailable - zero_denominator:
                insights.append(f"Not computed: {', '.join(sorted(kpi_unavailable - zero_denominator))} — the "
                                f"platform does not provide {', '.join(sorted(missing_any))}.")
            if zero_denominator:
                insights.append(f"Not computed: {', '.join(sorted(zero_denominator))} — the denominator is 0 "
                                f"({', '.join(sorted({denominators[k] for k in zero_denominator}))} = 0), so the "
                                "rate is undefined rather than 0%.")

        per_post = []
        for res in report["post_results"]:
            r = used[res["post_id"]]
            miss = missing_by_post.get(res["post_id"], set())
            per_post.append({**res, "platform": r["platform"], "content_type": r.get("content_type"),
                             "cta": r.get("cta"), "data_source": r["data_source"],
                             "provenance": from_data_source(r["data_source"]).value,
                             "unavailable_metrics": sorted(miss),
                             **{k: (None if k in miss else int(r[k] or 0)) for k in METRIC_KEYS},
                             "posted_hour_utc": _hour(r.get("post_scheduled_at") or r.get("post_published_at")),
                             "recorded_at": r.get("recorded_at")})

        actual = {"engagement_rate": report["campaign_engagement_rate"], "ctr": report["campaign_ctr"],
                  "conversion_rate": report["campaign_conversion_rate"]}
        comparison = []
        for t in (strategy or {}).get("kpi_targets", []):
            value = actual.get(t["metric"])
            if value is None:
                continue
            comparison.append({"metric": t["metric"], "actual": value, "target": t["target"],
                               "gap": round(value - t["target"], 2), "met": value >= t["target"],
                               "target_basis": t.get("basis")})

        def group_avg(key_fn) -> list[dict[str, Any]]:
            groups: dict[Any, list[float]] = defaultdict(list)
            for p in per_post:
                k = key_fn(p)
                if k is not None and p["engagement_rate"] is not None:
                    groups[k].append(p["engagement_rate"])
            return [{"group": k, "posts": len(v), "avg_engagement_rate": round(sum(v) / len(v), 2)}
                    for k, v in sorted(groups.items(), key=lambda kv: -sum(kv[1]) / len(kv[1]))]

        trends = []
        for pid in used:
            snaps = [s for s in history[pid] if s["data_source"] == used[pid]["data_source"]]
            if len(snaps) >= 2 and not missing_by_post.get(pid):
                first = team_kpi.calculate_kpis({"post_id": pid, **{k: int(snaps[0][k] or 0) for k in METRIC_KEYS}})
                last = team_kpi.calculate_kpis({"post_id": pid, **{k: int(snaps[-1][k] or 0) for k in METRIC_KEYS}})
                trends.append({"post_id": pid, "snapshots": len(snaps),
                               "engagement_rate_change": round(last["engagement_rate"] - first["engagement_rate"], 2),
                               "ctr_change": round(last["ctr"] - first["ctr"], 2)})

        return {
            "status": "available",
            "data_label": label,
            "provenance": from_data_label(label),
            "unavailable_metrics": sorted(missing_any),
            "unavailable_kpis": sorted(kpi_unavailable),
            "zero_denominator_kpis": sorted(zero_denominator),
            "data_sources": dict(sources),
            "simulated_posts_excluded": (len(latest) - len(non_sim)) if non_sim else 0,
            "legacy_rows_ignored": legacy_rows,
            "kpis": {k: report[k] for k in ("total_posts", "total_engagement", "total_reach", "total_clicks",
                                             "total_conversions", "campaign_engagement_rate", "campaign_ctr",
                                             "campaign_conversion_rate", "average_frequency", "performance_status")},
            "total_impressions": (None if "impressions" in missing_any
                                  else sum(p["impressions"] or 0 for p in per_post)),
            "best_post": report["best_post"],
            "worst_post": report["worst_post"],
            "per_post": per_post,
            "kpi_comparison": comparison,
            "by_content_type": group_avg(lambda p: p.get("content_type")),
            "by_hour": group_avg(lambda p: p.get("posted_hour_utc")),
            "trends": trends,
            "insights": insights,
            "formulas": FORMULAS,
        }

    # ---------------- audience ----------------

    def audience(self, campaign_id: int) -> dict[str, Any]:
        comments = self.repo.comments_for_campaign(campaign_id)
        if not comments:
            return {"status": "no_comments", "reason": "No audience comments have been recorded.",
                    "valid_for_decisions": False, "limitations": self.sentiment.limitations(self.sentiment.evaluation_report())}
        non_sim = [c for c in comments if c["data_source"] != "simulated"]
        used = non_sim or comments
        label = "simulated" if not non_sim else ("real" if all(c["data_source"] == "real" for c in non_sim) else "real+manual")

        try:
            analysis = self.sentiment.analyze([c["text"] for c in used])
        except SentimentUnavailableError as exc:
            return {"status": "model_unavailable", "reason": str(exc), "valid_for_decisions": False,
                    "comments_recorded": len(comments), "data_label": label,
                    "limitations": self.sentiment.limitations(self.sentiment.evaluation_report())}

        preds = analysis["predictions"]
        self.repo.save_comment_sentiment([
            (c["id"], "uncertain" if p.get("uncertain") else p["label"], p["confidence"]) for c, p in zip(used, preds)])

        texts_by_label: dict[str, list[str]] = defaultdict(list)
        per_post: dict[Any, dict[str, int]] = defaultdict(
            lambda: {"positive": 0, "neutral": 0, "negative": 0, "uncertain": 0, "unsupported": 0})
        for c, p in zip(used, preds):
            bucket = "uncertain" if p.get("uncertain") else p["label"]
            texts_by_label[bucket].append(c["text"])
            per_post[c["post_id"] or "campaign"][bucket] += 1

        questions = [c["text"] for c in used if "?" in c["text"] or "؟" in c["text"]][:10]
        n = analysis["analyzed"]
        supported = n + analysis.get("uncertain", 0)
        uncertain_share = (analysis.get("uncertain", 0) / supported) if supported else 1.0
        if n < self.settings.sentiment_min_comments:
            validity_reason = (f"Only {n} confident predictions; at least "
                               f"{self.settings.sentiment_min_comments} are needed.")
        elif uncertain_share >= 0.5:
            validity_reason = f"{uncertain_share:.0%} of predictions are uncertain; not reliable enough for decisions."
        else:
            validity_reason = None
        report = self.sentiment.evaluation_report()
        test_overall = (report or {}).get("test_overall_3class") or (report or {}).get("test_metrics") or {}
        sources = defaultdict(int)
        for c in used:
            sources[c["data_source"]] += 1
        return {
            "status": "available",
            "data_label": label,
            "result_origin": "model-generated",
            "provenance": Provenance.REAL_LOCAL_MODEL.value,
            "comment_provenance": from_data_label(label),
            "topics_provenance": Provenance.RULE_BASED.value,
            "engine": analysis.get("engine", getattr(self.sentiment, "engine", "unknown")),
            "comment_sources": dict(sources),
            "comments_recorded": len(comments),
            "simulated_comments_excluded": (len(comments) - len(non_sim)) if non_sim else 0,
            "sentiment": {k: analysis.get(k) for k in (
                "total", "analyzed", "uncertain", "unsupported", "distribution", "percentages", "neutral_supported",
                "average_confidence", "low_confidence_count", "language_distribution", "summary")},
            "valid_for_decisions": validity_reason is None,
            "validity_reason": validity_reason,
            "recurring_topics": keywords([c["text"] for c in used]),
            "complaint_terms": keywords(texts_by_label.get("negative", []), top_n=6),
            "praise_terms": keywords(texts_by_label.get("positive", []), top_n=6),
            "questions": questions,
            "per_post": [{"post_id": k, **v} for k, v in per_post.items()],
            "sample_predictions": [{"text": p["text"][:200], "label": p["label"], "language": p.get("language"),
                                    "confidence": p["confidence"], "probabilities": p.get("probabilities"),
                                    "uncertain": p.get("uncertain", False)} for p in preds[:20]],
            "model_macro_f1": test_overall.get("macro_f1"),
            "model_accuracy": test_overall.get("accuracy"),
            "limitations": self.sentiment.limitations(report),
        }

    def run(self, campaign_id: int, strategy: Optional[dict[str, Any]]) -> dict[str, Any]:
        posts = self.repo.posts_for_campaign(campaign_id)
        return {
            "campaign_id": campaign_id,
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "posts_published": sum(1 for p in posts if p["status"] == "Published"),
            "posts_simulated": sum(1 for p in posts if p.get("simulated_at")),
            "performance": self.performance(campaign_id, strategy),
            "audience": self.audience(campaign_id),
        }
