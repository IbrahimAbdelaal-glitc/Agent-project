"""Shared CampaignState for the LangGraph orchestrator.

Values are plain JSON-compatible dicts/lists so the SQLite checkpointer can
persist them across the approval interrupt. Each agent's output is validated
with its Pydantic model before it is written into the state.
"""

from __future__ import annotations

import operator
from typing import Annotated, Any, Optional, TypedDict


class StepRecord(TypedDict):
    step: str
    status: str          # ok | error | skipped | waiting
    detail: str
    at: str


class CampaignState(TypedDict, total=False):
    campaign_id: int
    owner_id: str
    brief: dict[str, Any]
    strategy: Optional[dict[str, Any]]
    generated_posts: list[dict[str, Any]]
    post_ids: list[int]
    review: Optional[dict[str, Any]]
    approved_post_ids: list[int]
    rejected_post_ids: list[int]
    publish_mode: str
    execution_results: list[dict[str, Any]]
    analytics: Optional[dict[str, Any]]
    recommendations: list[dict[str, Any]]
    workflow_status: str
    errors: Annotated[list[dict[str, Any]], operator.add]
    history: Annotated[list[StepRecord], operator.add]
