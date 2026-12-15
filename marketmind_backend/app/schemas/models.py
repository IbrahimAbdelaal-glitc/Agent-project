"""Pydantic request/response contracts shared by the API, agents and Flutter.

IDs are integers everywhere (database primary keys). Timestamps are ISO-8601
strings in UTC. Field names are snake_case; Flutter models mirror them.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Generic, Literal, Optional, TypeVar

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .enums import (
    CampaignGoal, CampaignStatus, DataSource, ExecutionMode, Platform, PostStatus, WorkflowStatus,
)

T = TypeVar("T")


class ApiError(BaseModel):
    code: str
    message: str
    details: Any = None


class Envelope(BaseModel, Generic[T]):
    success: bool = True
    data: Optional[T] = None
    error: Optional[ApiError] = None


# ---------------- campaigns ----------------

class CampaignBrief(BaseModel):
    """Everything Agent 1 needs. Validated before the workflow starts."""
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=120)
    product_name: str = Field(min_length=1, max_length=120)
    product_type: str = Field(min_length=1, max_length=80)
    product_description: str = Field(min_length=1, max_length=2000)
    country: str = Field(min_length=1, max_length=80)
    platform: Platform
    goal: CampaignGoal
    budget: float = Field(gt=0, le=10_000_000)
    duration_days: Optional[int] = Field(default=None, ge=7, le=365)
    objective: Optional[str] = Field(default=None, max_length=500)
    tone: str = Field(default="Persuasive", max_length=40)
    language: str = Field(default="English", max_length=40)
    variations_per_post: int = Field(default=2, ge=1, le=3)
    start_date: Optional[datetime] = None


class CampaignUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    status: Optional[CampaignStatus] = None
    budget: Optional[float] = Field(default=None, gt=0)


class CampaignOut(BaseModel):
    id: int
    name: str
    product_name: Optional[str] = None
    product_description: Optional[str] = None
    target_audience: Optional[str] = None
    goal: Optional[str] = None
    objective: Optional[str] = None
    platform: Optional[str] = None
    budget: Optional[float] = None
    duration_days: Optional[int] = None
    country: Optional[str] = None
    status: CampaignStatus
    workflow_status: Optional[WorkflowStatus] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    post_counts: dict[str, int] = Field(default_factory=dict)


# ---------------- strategy (Agent 1) ----------------

class KpiTarget(BaseModel):
    metric: str
    target: float
    unit: str = "%"
    basis: str = "default benchmark (configurable), not derived from your data"


class ContentCalendarItem(BaseModel):
    week: int
    content_topic: str
    content_format: str
    suggested_publish_time: str


class MarketingStrategy(BaseModel):
    product: str
    platform: str
    goal: str
    country: str
    budget: float
    target_audience: str
    audience_profile: dict[str, Any]
    positioning: str
    key_messages: list[str]
    content_types: list[str]
    platform_formats: list[str]
    kpis: list[str]
    kpi_targets: list[KpiTarget]
    campaign_duration_days: int
    budget_allocation: dict[str, float]
    content_calendar: list[ContentCalendarItem]
    source: str = "team marketing_strategy_agent.py (rule-based) + MarketMind extensions"


# ---------------- posts / content ----------------

class GeneratedPost(BaseModel):
    platform: str
    week: int
    content_topic: str
    content_type: str
    caption: str
    hashtags: list[str]
    cta: str
    variations: list[str] = Field(default_factory=list)
    suggested_publish_time: str
    generated_by: str


class PostOut(BaseModel):
    id: int
    campaign_id: int
    platform: str
    content: str
    caption: Optional[str] = None
    hashtags: list[str] = Field(default_factory=list)
    cta: Optional[str] = None
    content_type: Optional[str] = None
    content_topic: Optional[str] = None
    variations: list[str] = Field(default_factory=list)
    generated_by: Optional[str] = None
    status: PostStatus
    approval_status: Optional[str] = None
    review_note: Optional[str] = None
    suggested_publish_time: Optional[str] = None
    scheduled_at: Optional[str] = None
    published_at: Optional[str] = None
    simulated_at: Optional[str] = None
    execution_mode: Optional[str] = None
    platform_post_id: Optional[str] = None
    permalink: Optional[str] = None
    media_url: Optional[str] = None
    live_outcome_unknown: bool = False
    content_provenance: Optional[str] = None     # REAL_LLM | REAL_LOCAL_MODEL | RULE_BASED
    execution_provenance: Optional[str] = None   # REAL_PLATFORM_API | SIMULATED | UNAVAILABLE (not executed)


class PostEdit(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    caption: Optional[str] = Field(default=None, min_length=1, max_length=5000)
    hashtags: Optional[list[str]] = None
    cta: Optional[str] = Field(default=None, max_length=300)
    # Public https JPEG URL (Instagram requires an image). Empty string removes it. Changing it resets approval.
    media_url: Optional[str] = Field(default=None, max_length=2000)


class ReviewDecision(BaseModel):
    post_id: int
    decision: Literal["approve", "reject"]
    note: Optional[str] = Field(default=None, max_length=500)


class ApprovalRequest(BaseModel):
    """Either explicit per-post decisions or approve_all/reject_all."""
    decisions: list[ReviewDecision] = Field(default_factory=list)
    approve_all: bool = False
    reject_all: bool = False
    publish_mode: Literal["schedule", "publish_now"] = "schedule"

    @model_validator(mode="after")
    def _one_kind(self) -> "ApprovalRequest":
        if self.approve_all and self.reject_all:
            raise ValueError("approve_all and reject_all cannot both be true")
        if not (self.decisions or self.approve_all or self.reject_all):
            raise ValueError("Provide decisions, approve_all or reject_all")
        return self


class ContentGenerateRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    product_name: str = Field(min_length=1, max_length=120)
    product_description: str = Field(default="", max_length=2000)
    platform: Platform
    goal: CampaignGoal = CampaignGoal.ENGAGEMENT
    content_type: str = Field(default="Product Benefits", max_length=60)
    target_audience: str = Field(default="Social media users", max_length=200)
    country: str = Field(default="", max_length=80)
    tone: str = Field(default="Friendly", max_length=40)
    language: str = Field(default="English", max_length=40)
    variations: int = Field(default=2, ge=1, le=3)


class ScheduleRequest(BaseModel):
    post_ids: list[int] = Field(min_length=1, max_length=100)
    scheduled_at: Optional[datetime] = None  # None -> each post's suggested time

    @field_validator("scheduled_at")
    @classmethod
    def _future(cls, v: Optional[datetime]) -> Optional[datetime]:
        if v is not None and v.tzinfo is None:
            raise ValueError("scheduled_at must include a timezone (e.g. 2026-12-10T18:00:00Z)")
        return v


class PublishRequest(BaseModel):
    post_id: int
    mode: ExecutionMode = ExecutionMode.SIMULATION
    confirm_live: bool = False  # explicit user confirmation for real publishing


class PublishResult(BaseModel):
    post_id: int
    platform: str
    mode: ExecutionMode
    outcome: Literal["simulated", "published", "failed", "already_done", "refused", "unknown"]
    post_status: PostStatus
    message: str
    platform_post_id: Optional[str] = None
    attempt_id: Optional[int] = None
    permalink: Optional[str] = None


# ---------------- analytics input ----------------

class PostMetricsInput(BaseModel):
    post_id: int
    likes: int = Field(ge=0)
    comments: int = Field(ge=0)
    shares: int = Field(ge=0)
    reach: int = Field(ge=0)
    impressions: int = Field(ge=0)
    clicks: int = Field(ge=0)
    conversions: int = Field(ge=0)
    recorded_at: Optional[datetime] = None

    @model_validator(mode="after")
    def _consistent(self) -> "PostMetricsInput":
        if self.clicks > self.impressions and self.impressions > 0:
            raise ValueError("clicks cannot exceed impressions")
        if self.conversions > self.clicks and self.clicks > 0:
            raise ValueError("conversions cannot exceed clicks")
        return self


class MetricsImportRequest(BaseModel):
    data_source: DataSource
    metrics: list[PostMetricsInput] = Field(min_length=1, max_length=500)


class CommentInput(BaseModel):
    text: str = Field(min_length=1, max_length=5000)
    post_id: Optional[int] = None
    author: Optional[str] = Field(default=None, max_length=120)


class CommentsImportRequest(BaseModel):
    data_source: DataSource
    comments: list[CommentInput] = Field(min_length=1, max_length=500)


class SentimentRequest(BaseModel):
    texts: list[str] = Field(min_length=1, max_length=500)


class RecommendationUpdate(BaseModel):
    status: Literal["accepted", "dismissed", "proposed"]
    note: Optional[str] = Field(default=None, max_length=500)


class VerifyLiveRequest(BaseModel):
    user_confirms_not_published: bool = False


class SelectPageRequest(BaseModel):
    page_id: str = Field(min_length=1, max_length=64)
