"""Create a demo campaign through the real workflow, with SIMULATED metrics and comments.

All demo numbers are stored with data_source='simulated' and are labelled as
such in the API and the app. Usage (from marketmind_backend/):
    python scripts/seed_demo.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.orchestrator.service import MarketMindService  # noqa: E402
from app.schemas.models import (  # noqa: E402
    ApprovalRequest, CampaignBrief, CommentInput, CommentsImportRequest, MetricsImportRequest, PostMetricsInput,
)


def main() -> None:
    svc = MarketMindService()
    brief = CampaignBrief(name="Demo - Rain Jacket Launch", product_name="Rain Jacket", product_type="Clothing",
                          product_description="Lightweight waterproof jacket for daily commutes", country="Egypt",
                          platform="Instagram", goal="Sales", budget=1500, duration_days=28)
    detail = svc.create_campaign("default", brief)
    cid = detail["campaign"]["id"]
    post_ids = [p["id"] for p in detail["posts"]]
    svc.approve("default", cid, ApprovalRequest(approve_all=True, publish_mode="publish_now"))
    sample = [(180, 40, 12, 2600, 3900, 95, 6), (35, 4, 1, 2100, 3300, 22, 0), (90, 18, 6, 1800, 2700, 41, 2), (60, 9, 3, 1500, 2300, 28, 1)]
    metrics = [PostMetricsInput(post_id=pid, likes=a, comments=b, shares=c, reach=d, impressions=e, clicks=f, conversions=g)
               for pid, (a, b, c, d, e, f, g) in zip(post_ids, sample)]
    svc.import_metrics("default", cid, MetricsImportRequest(data_source="simulated", metrics=metrics))
    comments = ["Love the color, looks great!", "Delivery was slow and the packaging was bad",
                "Is it available in size XL?", "Amazing quality for the price", "The zipper broke after a week, awful",
                "Perfect for rainy days, highly recommend", "Terrible customer service", "Do you ship to Alexandria?"]
    svc.import_comments("default", cid, CommentsImportRequest(
        data_source="simulated", comments=[CommentInput(text=t, post_id=post_ids[0]) for t in comments]))
    out = svc.analyze("default", cid)
    print(f"Demo campaign {cid}: workflow={out['workflow_status']}, "
          f"{len(out['recommendations'])} recommendations (based on SIMULATED data).")
    svc.close()


if __name__ == "__main__":
    main()
