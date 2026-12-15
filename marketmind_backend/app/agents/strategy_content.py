"""Agent 1: Marketing Strategy & Content.

Strategy core: the team's marketing_strategy_agent.py (create_marketing_strategy,
validate_campaign_inputs, create_campaign_timeline), called unchanged.
Added on top: audience profile, positioning, key messages, KPI targets,
dated content calendar and platform-specific posts.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from typing import Any, Optional

from app.core.config import Settings, get_settings
from app.legacy import marketing_strategy_agent as team_strategy
from app.schemas.enums import Platform, platform_supported
from app.schemas.models import CampaignBrief, ContentCalendarItem, GeneratedPost, KpiTarget, MarketingStrategy
from app.services.content_generation import generate_caption_variations, generate_post
from app.services.llm import LLMProvider, get_llm


class StrategyValidationError(ValueError):
    pass


# Heuristic default posting hours (local evening/lunch peaks); labelled as defaults in the output.
DEFAULT_POST_HOUR = {"Instagram": 19, "Facebook": 20, "TikTok": 18}

# Default KPI targets. Engagement 5% = the team's analytics notebook threshold
# for "Average Performance" (>= 10% is "Good"). The others are generic
# starting benchmarks; users should replace them with their own.
KPI_TARGETS = {
    "sales": [("conversion_rate", 2.0, "generic benchmark"), ("ctr", 1.0, "generic benchmark"),
              ("engagement_rate", 5.0, "team analytics notebook threshold")],
    "brand awareness": [("engagement_rate", 5.0, "team analytics notebook threshold"),
                        ("ctr", 1.0, "generic benchmark")],
    "engagement": [("engagement_rate", 5.0, "team analytics notebook threshold"),
                   ("ctr", 1.0, "generic benchmark")],
}

KEY_MESSAGES = {
    "sales": ["What problem {product} solves", "Why buy now", "How to order"],
    "brand awareness": ["Who {brand} is for", "What makes {product} different", "Where to learn more"],
    "engagement": ["Ask the audience about their needs", "Invite opinions on {product}", "Reward participation"],
}


class StrategyContentAgent:
    name = "strategy_content"

    def __init__(self, llm: Optional[LLMProvider] = None, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()
        self.llm = llm or get_llm(self.settings)

    # ---------- strategy ----------

    def build_strategy(self, brief: CampaignBrief) -> MarketingStrategy:
        if not platform_supported(brief.platform):
            raise StrategyValidationError(f"{brief.platform.value} is not supported. "
                                          "Supported: Facebook, Instagram, TikTok.")
        args = (brief.product_name, brief.product_type, brief.product_description, brief.country,
                brief.platform.value.lower(), brief.goal.value.lower(), brief.budget)
        error = team_strategy.validate_campaign_inputs(*args)
        if error:
            raise StrategyValidationError(error)
        base = team_strategy.create_marketing_strategy(*args)
        if "error" in base:
            raise StrategyValidationError(base["error"])

        if brief.duration_days:
            base["campaign_duration_days"] = brief.duration_days
        timeline = team_strategy.create_campaign_timeline(base)[: self.settings.max_posts_per_campaign]

        start = brief.start_date or (datetime.now(timezone.utc) + timedelta(days=1))
        if start.tzinfo is None:
            start = start.replace(tzinfo=timezone.utc)
        hour = DEFAULT_POST_HOUR.get(brief.platform.value, 19)
        calendar = []
        for item in timeline:
            day = (start + timedelta(days=7 * (item["week"] - 1))).date()
            when = datetime.combine(day, time(hour=hour), tzinfo=timezone.utc)
            calendar.append(ContentCalendarItem(week=item["week"], content_topic=item["content_topic"],
                                                content_format=item["content_format"],
                                                suggested_publish_time=when.isoformat().replace("+00:00", "Z")))

        goal = base["goal"]
        messages = [m.format(product=brief.product_name, brand=brief.product_name) for m in KEY_MESSAGES[goal]]
        return MarketingStrategy(
            product=brief.product_name,
            platform=brief.platform.value,
            goal=brief.goal.value,
            country=brief.country,
            budget=brief.budget,
            target_audience=base["target_audience"],
            audience_profile={
                "segment": base["target_audience"],
                "country": brief.country,
                "product_type": brief.product_type,
                "platform": brief.platform.value,
                "language": brief.language,
                "basis": "Rule-based segment from the campaign goal; refine it with real audience data.",
            },
            positioning=f"{brief.product_name}: a {brief.product_type.lower()} for "
                        f"{base['target_audience'].lower()} in {brief.country}.",
            key_messages=messages,
            content_types=base["content_types"],
            platform_formats=base["platform_formats"],
            kpis=base["KPIs"],
            kpi_targets=[KpiTarget(metric=m, target=t, basis=b) for m, t, b in KPI_TARGETS[goal]],
            campaign_duration_days=base["campaign_duration_days"],
            budget_allocation=base["budget_allocation"],
            content_calendar=calendar,
        )

    # ---------- content ----------

    def generate_posts(self, brief: CampaignBrief, strategy: MarketingStrategy) -> list[GeneratedPost]:
        # One campaign = up to (variations) LLM calls per post, in sequence. A time budget and a circuit
        # breaker stop a slow or unreachable LLM from holding the request for minutes: remaining posts
        # use templates and say so in generated_by.
        from app.services.llm import BudgetedLLM
        llm = BudgetedLLM(self.llm, self.settings.llm_campaign_budget_seconds)
        product_data = {
            "product": brief.product_name,
            "description": brief.product_description,
            "country": brief.country,
            "platform": brief.platform.value,
            "marketing_goal": brief.goal.value,
            "target_audience": strategy.target_audience,
        }
        posts = []
        seen_captions: set[str] = set()
        for item in strategy.content_calendar:
            content_type = strategy.content_types[(item.week - 1) % len(strategy.content_types)]
            gen = generate_post(product_data, content_type, llm, tone=brief.tone,
                                language=brief.language, variations=brief.variations_per_post)
            # A content type repeats every few weeks; templates would repeat the same caption,
            # which the team's add_post() de-duplicates. Rotate to an unused variation instead.
            if gen["caption"] in seen_captions:
                alternatives = [v for v in generate_caption_variations(product_data) if v not in seen_captions]
                if alternatives:
                    gen["caption"] = alternatives[0]
                else:
                    gen["caption"] = f"{gen['caption']} ({item.content_topic})"
            seen_captions.add(gen["caption"])
            posts.append(GeneratedPost(
                platform=brief.platform.value, week=item.week, content_topic=item.content_topic,
                content_type=f"{content_type} ({item.content_format})", caption=gen["caption"],
                hashtags=gen["hashtags"], cta=gen["cta"], variations=gen["variations"],
                suggested_publish_time=item.suggested_publish_time, generated_by=gen["generated_by"],
            ))
        return posts

    def run(self, brief: CampaignBrief) -> dict[str, Any]:
        strategy = self.build_strategy(brief)
        posts = self.generate_posts(brief, strategy)
        return {"strategy": strategy.model_dump(), "posts": [p.model_dump() for p in posts]}

    def generate_standalone(self, *, product_name: str, product_description: str, platform: Platform,
                            goal: str, content_type: str, target_audience: str, country: str,
                            tone: str, language: str, variations: int) -> dict[str, Any]:
        """Content-studio generation (not saved, not part of a campaign)."""
        if not platform_supported(platform):
            raise StrategyValidationError(f"{platform.value} is not supported. Supported: Facebook, Instagram, TikTok.")
        product_data = {"product": product_name, "description": product_description or product_name,
                        "country": country, "platform": platform.value, "marketing_goal": goal,
                        "target_audience": target_audience}
        result = generate_post(product_data, content_type, self.llm, tone=tone, language=language,
                               variations=variations)
        result.update(platform=platform.value, content_type=content_type)
        return result

