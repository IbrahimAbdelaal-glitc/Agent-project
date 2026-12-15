"""Agent 4: Decision & Optimization.

Deterministic, evidence-based rules over Agent 3's report:
  * every recommendation cites the metrics it rests on;
  * priority comes from the size of the gap to the KPI target;
  * confidence comes from sample size and data source (simulated -> low);
  * sentiment rules run only when Agent 3 marks sentiment valid_for_decisions;
  * impact is "Estimate" text until data recorded after the decision exists,
    and is then measured, never assumed.
The LLM, if configured, only rewrites the reasoning into plain language.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Optional

from app.services.llm import LLMError, LLMProvider

log = logging.getLogger(__name__)

PRIORITY_WEIGHT = {"high": 3, "medium": 2, "low": 1}
CONFIDENCE_WEIGHT = {"high": 1.0, "medium": 0.75, "low": 0.5}
PRIMARY_METRICS = {
    "Sales": {"conversion_rate", "ctr"},
    "Brand Awareness": {"engagement_rate", "reach"},
    "Engagement": {"engagement_rate"},
}
METRIC_LABEL = {"engagement_rate": "Engagement rate", "ctr": "Click-through rate", "conversion_rate": "Conversion rate"}


def _priority_from_gap(actual: float, target: float) -> str:
    if target <= 0:
        return "low"
    shortfall = (target - actual) / target
    if shortfall >= 0.5:
        return "high"
    if shortfall >= 0.2:
        return "medium"
    return "low"


class DecisionOptimizationAgent:
    name = "decision_optimization"

    def __init__(self, llm: Optional[LLMProvider] = None) -> None:
        self.llm = llm

    # ---------- helpers ----------

    @staticmethod
    def _confidence(perf: dict[str, Any]) -> tuple[str, list[str]]:
        n = perf["kpis"]["total_posts"]
        notes = []
        if perf["data_label"] == "simulated":
            notes.append("Based on SIMULATED data: for demonstration only, not real performance.")
            return "low", notes
        if n >= 4:
            level = "high"
        elif n >= 2:
            level = "medium"
        else:
            level = "low"
        if n < 4:
            notes.append(f"Only {n} post(s) with data; patterns may not hold.")
        return level, notes

    @staticmethod
    def _rec(rule_id: str, category: str, action: str, evidence: list[dict], reasoning: str,
             expected_impact: str, priority: str, confidence: str, limitations: list[str],
             metric: Optional[str] = None) -> dict[str, Any]:
        return {"rule_id": rule_id, "category": category, "action": action, "evidence": evidence,
                "reasoning": reasoning, "expected_impact": f"Estimate (not measured): {expected_impact}",
                "priority": priority, "confidence": confidence, "limitations": limitations,
                "target_metric": metric,
                # provenance: the recommendation itself comes from deterministic rules; its impact is an estimate
                "provenance": "RULE_BASED", "expected_impact_provenance": "ESTIMATED",
                "evidence_provenance": sorted({str(e.get("source")) for e in evidence if e.get("source")})}

    # ---------- main ----------

    def run(self, strategy: Optional[dict[str, Any]], analytics: dict[str, Any],
            accepted_history: Optional[list[dict[str, Any]]] = None) -> dict[str, Any]:
        perf = analytics.get("performance", {})
        aud = analytics.get("audience", {})
        goal = (strategy or {}).get("goal", "")
        recs: list[dict[str, Any]] = []
        skipped: list[str] = []

        if perf.get("status") != "available":
            recs.append(self._rec(
                "R0_NO_DATA", "data", "Record performance data for the published posts",
                [{"metric": "posts_with_metrics", "value": 0, "source": "database"}],
                "No likes, reach, impressions, clicks or conversions are recorded, so performance cannot be judged.",
                "Enables data-backed recommendations.", "high", "high",
                ["Simulated posts have no real audience; import real or manual metrics after publishing."]))
            skipped.append("Performance rules skipped: no performance data.")
        else:
            recs.extend(self._performance_rules(perf, goal, skipped))

        recs.extend(self._audience_rules(aud, skipped))

        primary = PRIMARY_METRICS.get(goal, set())
        for r in recs:
            relevance = 1.0 if (r.get("target_metric") in primary or r["category"] == "data") else 0.7
            r["score"] = round(PRIORITY_WEIGHT[r["priority"]] * CONFIDENCE_WEIGHT[r["confidence"]] * relevance, 3)
        recs.sort(key=lambda r: -r["score"])
        self._explain(recs)

        return {
            "recommendations": recs,
            "skipped_rules": skipped,
            "decision_tracking": self.evaluate_decisions(accepted_history or [], perf),
            "data_label": perf.get("data_label"),
        }

    def _performance_rules(self, perf: dict[str, Any], goal: str, skipped: list[str]) -> list[dict[str, Any]]:
        recs = []
        confidence, conf_notes = self._confidence(perf)
        kpis = perf["kpis"]
        src = perf["data_label"]

        by_type = perf.get("by_content_type", [])
        for comp in perf.get("kpi_comparison", []):
            if comp["met"]:
                continue
            metric, actual, target = comp["metric"], comp["actual"], comp["target"]
            evidence = [{"metric": metric, "value": actual, "target": target, "source": src,
                         "target_basis": comp.get("target_basis")}]
            priority = _priority_from_gap(actual, target)
            if metric == "engagement_rate":
                if len(by_type) >= 2 and by_type[0]["avg_engagement_rate"] > by_type[-1]["avg_engagement_rate"]:
                    best, worst = by_type[0], by_type[-1]
                    evidence += [{"metric": f"avg engagement_rate [{best['group']}]", "value": best["avg_engagement_rate"], "source": src},
                                 {"metric": f"avg engagement_rate [{worst['group']}]", "value": worst["avg_engagement_rate"], "source": src}]
                    action = f"Shift the content mix toward '{best['group']}' and rework '{worst['group']}' posts"
                    reasoning = (f"Engagement rate is {actual}% against a {target}% target. '{best['group']}' posts average "
                                 f"{best['avg_engagement_rate']}% while '{worst['group']}' posts average {worst['avg_engagement_rate']}%.")
                else:
                    action = "Rewrite captions to invite interaction (open questions, polls, tag-a-friend prompts)"
                    reasoning = (f"Engagement rate is {actual}% against a {target}% target, and there is not enough "
                                 "variety in content types to point to a better format.")
                recs.append(self._rec("R1_ENGAGEMENT_GAP", "content", action, evidence, reasoning,
                                      f"moves engagement rate toward the {target}% target", priority, confidence,
                                      conf_notes, metric))
            elif metric == "ctr":
                worst = perf.get("worst_post") or {}
                cta = next((p.get("cta") for p in perf["per_post"] if p["post_id"] == worst.get("post_id")), None)
                if cta:
                    evidence.append({"metric": f"current CTA on post {worst.get('post_id')}", "value": cta, "source": "database"})
                recs.append(self._rec("R1_CTR_GAP", "cta",
                                      "Make the call to action specific and visible early (e.g. what to click and why now)",
                                      evidence, f"Click-through rate is {actual}% against a {target}% target: people see the posts but few click.",
                                      f"raises CTR toward {target}%", priority, confidence, conf_notes, metric))
            elif metric == "conversion_rate":
                evidence.append({"metric": "total_clicks", "value": kpis["total_clicks"], "source": src})
                recs.append(self._rec("R1_CONVERSION_GAP", "funnel",
                                      "Check that the landing page matches the post's promise and shortens the path to purchase",
                                      evidence, f"Only {actual}% of clicks convert against a {target}% target; the loss happens after the click.",
                                      f"raises conversion rate toward {target}%", priority, confidence, conf_notes, metric))

        per_post = perf.get("per_post", [])
        best, worst = perf.get("best_post"), perf.get("worst_post")
        if len(per_post) >= 2 and best and worst and best["post_id"] != worst["post_id"]:
            b = next(p for p in per_post if p["post_id"] == best["post_id"])
            w = next(p for p in per_post if p["post_id"] == worst["post_id"])
            if b["engagement_rate"] >= 1.5 * max(w["engagement_rate"], 0.01) or b["conversion_rate"] >= 1.5 * max(w["conversion_rate"], 0.01):
                recs.append(self._rec(
                    "R2_BEST_VS_WORST", "content",
                    f"Revise post {w['post_id']} using the format and CTA of post {b['post_id']}",
                    [{"metric": f"post {b['post_id']} conversion_rate / engagement_rate", "value": f"{b['conversion_rate']}% / {b['engagement_rate']}%", "source": src},
                     {"metric": f"post {w['post_id']} conversion_rate / engagement_rate", "value": f"{w['conversion_rate']}% / {w['engagement_rate']}%", "source": src}],
                    "The team's analytics ranks posts by conversion rate; the gap between the best and worst post is large enough to test the best post's approach.",
                    "narrows the gap between the weakest and strongest post", "medium", confidence, conf_notes,
                    "conversion_rate"))
        else:
            skipped.append("Best-vs-worst rule skipped: fewer than 2 posts with data or no clear gap.")

        by_hour = perf.get("by_hour", [])
        if len(by_hour) >= 2 and by_hour[0]["avg_engagement_rate"] >= 1.3 * max(by_hour[-1]["avg_engagement_rate"], 0.01):
            recs.append(self._rec(
                "R3_SCHEDULE", "schedule", f"Schedule more posts around {by_hour[0]['group']:02d}:00 UTC",
                [{"metric": f"avg engagement_rate at {h['group']:02d}:00 UTC", "value": h["avg_engagement_rate"], "posts": h["posts"], "source": src} for h in by_hour],
                f"Posts at {by_hour[0]['group']:02d}:00 UTC averaged {by_hour[0]['avg_engagement_rate']}% engagement vs "
                f"{by_hour[-1]['avg_engagement_rate']}% at {by_hour[-1]['group']:02d}:00 UTC.",
                "higher average engagement per post", "medium" if confidence != "low" else "low", confidence,
                conf_notes + ["Posting time is confounded with content; test before switching all posts."], "engagement_rate"))
        else:
            skipped.append("Schedule rule skipped: posts were not spread over enough different hours to compare.")

        if (kpis.get("average_frequency") or 0) > 3:
            recs.append(self._rec(
                "R6_FREQUENCY", "audience", "Rotate creatives or widen the audience to reduce repeat exposure",
                [{"metric": "average_frequency", "value": kpis["average_frequency"], "source": src}],
                f"Each reached person saw the content {kpis['average_frequency']} times on average; above 3 risks ad fatigue.",
                "lower fatigue and cost per result", "medium", confidence, conf_notes))

        comparisons = perf.get("kpi_comparison", [])
        if comparisons and all(c["met"] for c in comparisons):
            recs.append(self._rec(
                "R5_SCALE", "budget", "Consider moving more of the paid budget to the best-performing content",
                [{"metric": c["metric"], "value": c["actual"], "target": c["target"], "source": src} for c in comparisons],
                "All KPI targets are met, so additional spend on proven content is the lowest-risk way to grow results.",
                "more results at a similar rate (diminishing returns likely)", "low", confidence,
                conf_notes + ["Targets are default benchmarks unless you changed them."]))
        return recs

    def _audience_rules(self, aud: dict[str, Any], skipped: list[str]) -> list[dict[str, Any]]:
        recs = []
        if aud.get("questions"):
            recs.append(self._rec(
                "R7_QUESTIONS", "audience", "Answer the recurring audience questions in a dedicated FAQ post or pinned reply",
                [{"metric": "question comments", "value": len(aud["questions"]), "examples": aud["questions"][:3], "source": aud.get("data_label")}],
                "Questions in comments signal missing information that blocks interest or purchase.",
                "fewer unanswered objections", "low", "medium", ["Detected by '?' in comments, not by the sentiment model."]))

        if aud.get("status") != "available" or not aud.get("valid_for_decisions"):
            reason = aud.get("validity_reason") or aud.get("reason") or "sentiment data unavailable"
            skipped.append(f"Sentiment rules skipped: {reason}")
            return recs

        s = aud["sentiment"]
        pct = s.get("percentages") or {}
        neg, pos, neu = pct.get("negative") or 0, pct.get("positive") or 0, pct.get("neutral") or 0
        conf = "low" if aud.get("data_label") == "simulated" else "medium"
        limits = ["Model-generated sentiment: a signal, not a verdict; mixed opinions get a single label."]
        if aud.get("data_label") == "simulated":
            limits.insert(0, "Based on SIMULATED comments: for demonstration only.")
        evidence = [
            {"metric": "sentiment split (pos/neu/neg)", "value": f"{pos}% / {neu}% / {neg}%", "source": aud.get("engine")},
            {"metric": "confident predictions", "value": s.get("analyzed"), "uncertain": s.get("uncertain"),
             "source": aud.get("engine")},
            {"metric": "languages", "value": s.get("language_distribution"), "source": "language detection"},
            {"metric": "model held-out macro-F1", "value": aud.get("model_macro_f1"), "source": "model metrics.json"},
            {"metric": "comment data source", "value": aud.get("comment_sources"), "source": "database"},
        ]
        fired = False
        if neg >= 35:
            terms = [t["term"] for t in aud.get("complaint_terms", [])]
            recs.append(self._rec(
                "R4_NEGATIVE_SENTIMENT", "audience",
                "Respond to recurring complaints" + (f" (frequent terms: {', '.join(terms[:5])})" if terms else ""),
                evidence + ([{"metric": "complaint terms", "value": terms[:5], "source": "negative comments"}] if terms else []),
                f"{neg}% of confident predictions are negative.",
                "less negative sentiment in later posts", "high" if neg >= 50 else "medium", conf, limits))
            fired = True
        if pos >= 60 and neg < 35:
            terms = [t["term"] for t in aud.get("praise_terms", [])]
            recs.append(self._rec(
                "R4_POSITIVE_SENTIMENT", "content",
                "Reuse the themes the audience praises in upcoming captions" + (f" ({', '.join(terms[:5])})" if terms else ""),
                evidence, f"{pos}% of confident predictions are positive.", "keeps positive momentum", "low", conf, limits))
            fired = True
        if neu >= 50:
            recs.append(self._rec(
                "R8_NEUTRAL_AUDIENCE", "content",
                "Make the value proposition and call to action clearer; most comments are neutral or informational",
                evidence, f"{neu}% of confident predictions are neutral (questions, factual remarks), so posts are "
                "not producing strong opinions.", "more opinionated engagement", "low", conf, limits))
            fired = True
        if not fired:
            skipped.append("Sentiment rules: no clear positive, negative or neutral skew.")
        return recs

    @staticmethod
    def evaluate_decisions(accepted: list[dict[str, Any]], perf: dict[str, Any]) -> list[dict[str, Any]]:
        """Measured impact only when metrics were recorded after the decision."""
        out = []
        current = {}
        latest_record = None
        if perf.get("status") == "available":
            k = perf["kpis"]
            current = {m: v for m, v in {"engagement_rate": k["campaign_engagement_rate"], "ctr": k["campaign_ctr"],
                                         "conversion_rate": k["campaign_conversion_rate"]}.items() if v is not None}
            stamps = [p.get("recorded_at") for p in perf.get("per_post", []) if p.get("recorded_at")]
            latest_record = max(stamps) if stamps else None
        for rec in accepted:
            metric = rec.get("target_metric")
            baseline = (rec.get("baseline") or {}).get(metric) if metric else None
            decided = (rec.get("decided_at") or "").replace("T", " ").replace("Z", "")
            item = {"recommendation_id": rec.get("id"), "action": rec.get("action"), "metric": metric,
                    "baseline": baseline, "decided_at": rec.get("decided_at")}
            if metric and baseline is not None and latest_record and decided and latest_record > decided and metric in current:
                item.update(status="measured", current=current[metric],
                            change=round(current[metric] - baseline, 2),
                            note="Change since the decision; other factors may also have contributed.")
            else:
                item.update(status="not_yet_measurable",
                            note="No metrics recorded after this decision yet; impact is not claimed.")
            out.append(item)
        return out

    def _explain(self, recs: list[dict[str, Any]]) -> None:
        if not self.llm:
            return
        from app.services.llm import BudgetedLLM
        budget = getattr(getattr(self, "settings", None), "llm_campaign_budget_seconds", 90)
        llm = BudgetedLLM(self.llm, min(60.0, budget))   # explanations are optional: bounded extra time
        for r in recs[:5]:
            prompt = ("Explain this marketing recommendation to a small-business owner in two sentences. "
                      "Use ONLY the facts given; do not add numbers.\n"
                      f"Action: {r['action']}\nReasoning: {r['reasoning']}\nEvidence: {r['evidence']}")
            try:
                r["explanation"] = llm.generate(prompt, max_tokens=120, temperature=0.3).text
                r["explanation_provenance"] = "REAL_LOCAL_MODEL" if getattr(self.llm, "name", "") == \
                    "transformers_local" else "REAL_LLM"
            except LLMError:
                return  # mock mode or provider down: deterministic reasoning stays
