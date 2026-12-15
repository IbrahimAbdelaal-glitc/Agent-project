"""Single source of truth for statuses, platforms and their mappings.

Mismatches resolved here:
  * Campaign status: Flutter uses Draft/Active/Paused/Completed, the database
    CHECK allows Planning/Active/Completed. Draft <-> Planning; Paused is stored
    as status 'Active' + is_paused = 1 (additive column). Nothing is discarded.
  * Post status: the database CHECK allows Draft/Scheduled/Published/Failed.
    Approval lives in the additive posts.approval_status column. The API
    exposes one combined PostStatus (see combine_post_status).
  * Platforms: MarketMind supports Facebook, Instagram and TikTok (TikTok added 2026-12-15, photo posts).
    X and LinkedIn stay in the enum so old rows still display, but they are
    rejected with an explicit message (PLATFORM_CAPABILITIES). The team's legacy
    database/strategy modules still accept "X" internally; the API never sends it.
"""

from __future__ import annotations

from enum import Enum
from typing import Optional


class Platform(str, Enum):
    FACEBOOK = "Facebook"
    INSTAGRAM = "Instagram"
    X = "X"
    TIKTOK = "TikTok"
    LINKEDIN = "LinkedIn"


class CampaignGoal(str, Enum):
    SALES = "Sales"
    BRAND_AWARENESS = "Brand Awareness"
    ENGAGEMENT = "Engagement"


class CampaignStatus(str, Enum):
    DRAFT = "Draft"
    ACTIVE = "Active"
    PAUSED = "Paused"
    COMPLETED = "Completed"


class PostStatus(str, Enum):
    DRAFT = "Draft"
    PENDING_APPROVAL = "Pending Approval"
    APPROVED = "Approved"
    REJECTED = "Rejected"
    SCHEDULED = "Scheduled"
    SIMULATED = "Simulated"  # simulated publish; never shown as Published
    PUBLISHED = "Published"  # only after a real platform confirmed it
    FAILED = "Failed"


class ApprovalStatus(str, Enum):
    PENDING = "Pending Approval"
    APPROVED = "Approved"
    REJECTED = "Rejected"


class ExecutionMode(str, Enum):
    SIMULATION = "simulation"
    LIVE = "live"


class DataSource(str, Enum):
    REAL = "real"            # pulled from a platform API
    MANUAL = "manual"        # typed or imported by the user from platform reports
    SIMULATED = "simulated"  # generated for demos; never presented as real


class WorkflowStatus(str, Enum):
    CREATED = "created"
    GENERATING = "generating"
    AWAITING_APPROVAL = "awaiting_approval"
    EXECUTING = "executing"
    AWAITING_DATA = "awaiting_data"
    ANALYZING = "analyzing"
    COMPLETED = "completed"
    REJECTED = "rejected"
    FAILED = "failed"


# ---- campaign status mapping ----

_DB_FROM_API = {
    CampaignStatus.DRAFT: ("Planning", 0),
    CampaignStatus.ACTIVE: ("Active", 0),
    CampaignStatus.PAUSED: ("Active", 1),
    CampaignStatus.COMPLETED: ("Completed", 0),
}


def campaign_status_to_db(status: CampaignStatus) -> tuple[str, int]:
    return _DB_FROM_API[status]


def campaign_status_from_db(db_status: str, is_paused: Optional[int]) -> CampaignStatus:
    if db_status == "Completed":
        return CampaignStatus.COMPLETED
    if db_status == "Active":
        return CampaignStatus.PAUSED if is_paused else CampaignStatus.ACTIVE
    return CampaignStatus.DRAFT  # 'Planning'


# ---- post status mapping ----

def combine_post_status(db_status: str, approval_status: Optional[str],
                        simulated_at: Optional[str]) -> PostStatus:
    if db_status == "Published":
        return PostStatus.PUBLISHED
    if db_status == "Failed":
        return PostStatus.FAILED
    if simulated_at:
        return PostStatus.SIMULATED
    if db_status == "Scheduled":
        return PostStatus.SCHEDULED
    # db_status == 'Draft'
    if approval_status == ApprovalStatus.APPROVED.value:
        return PostStatus.APPROVED
    if approval_status == ApprovalStatus.REJECTED.value:
        return PostStatus.REJECTED
    if approval_status == ApprovalStatus.PENDING.value:
        return PostStatus.PENDING_APPROVAL
    return PostStatus.DRAFT  # legacy row without approval tracking


# ---- platform capabilities ----

PLATFORM_CAPABILITIES: dict[Platform, dict] = {
    Platform.FACEBOOK: {
        "strategy": True, "content": True, "simulation": True, "live_publishing": True,
        "notes": "Live publishing to a Facebook Page you manage, after connecting it (Meta Graph API).",
    },
    Platform.INSTAGRAM: {
        "strategy": True, "content": True, "simulation": True, "live_publishing": True,
        "notes": "Live publishing to an Instagram Business/Creator account linked to your Page. Each post needs a "
                 "public JPEG image URL.",
    },
    Platform.X: {
        "strategy": False, "content": False, "simulation": False, "live_publishing": False,
        "notes": "X was removed from MarketMind's scope (2026-12-15). Supported: Facebook, Instagram and TikTok.",
    },
    Platform.TIKTOK: {
        "strategy": True, "content": True, "simulation": True, "live_publishing": True,
        "notes": "Live photo posts to a connected TikTok account (Content Posting API). Each post needs a JPG/WEBP "
                 "photo from your verified URL prefix. Until TikTok audits the app, posts are private.",
    },
    Platform.LINKEDIN: {
        "strategy": False, "content": False, "simulation": False, "live_publishing": False,
        "notes": "LinkedIn was removed from MarketMind's scope (2026-12-15). Supported: Facebook, Instagram and TikTok.",
    },
}


def platform_supported(platform: Platform) -> bool:
    return PLATFORM_CAPABILITIES[platform]["strategy"]
