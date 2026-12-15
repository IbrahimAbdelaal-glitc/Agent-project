"""Agent 2: Campaign Execution (scheduling + publishing).

Safety rules enforced here AND in the database:
  1. Only posts with approval_status = 'Approved' are scheduled or published
     (code check + trigger trg_posts_require_approval).
  2. Simulation is the default. Live publishing needs SOCIAL_SIMULATION_MODE=false,
     a live adapter for the platform, valid credentials and confirm_live=true.
  3. No duplicates: a partial UNIQUE index allows one in-flight/successful attempt
     per post and mode, and the team's mark_post_published() is atomic.
  4. A simulated post is never reported as Published; it gets status "Simulated".
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional

from app.core.config import Settings, get_settings
from app.db.repository import MarketMindRepository
from app.schemas.enums import PLATFORM_CAPABILITIES, ExecutionMode, Platform, combine_post_status
from app.schemas.models import PublishResult
import inspect

from app.services.social.adapters import ProviderAdapter, SimulationAdapter, SocialAdapter, live_adapter_for

log = logging.getLogger(__name__)


def _parse_iso(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


class CampaignExecutionAgent:
    name = "campaign_execution"

    def __init__(self, repo: MarketMindRepository, settings: Optional[Settings] = None,
                 live_adapter_factory: Optional[Callable[[str, Settings], SocialAdapter]] = None,
                 connections: Any = None) -> None:
        self.repo = repo
        self.settings = settings or get_settings()
        self.live_adapter_factory = live_adapter_factory
        self.connections = connections
        self.simulation = SimulationAdapter()

    def _live_adapter(self, platform: str, owner: Optional[str]) -> SocialAdapter:
        """Connected account (OAuth) first; the legacy .env Facebook token only as a fallback."""
        if self.live_adapter_factory:                      # tests / custom wiring
            return self.live_adapter_factory(platform, self.settings)
        from app.services.social.connections import PLATFORM_KEY
        key = PLATFORM_KEY.get(platform)
        if self.connections and owner and key and self.connections.has_connection(owner, key):
            from app.services.social.providers.base import ProviderError
            try:
                return ProviderAdapter(self.connections.provider(owner, key))
            except ProviderError as exc:
                raise ValueError(str(exc)) from exc
        if platform == "Facebook" and self.settings.facebook_page_id and self.settings.facebook_page_access_token:
            return live_adapter_for(platform, self.settings)
        raise ValueError(f"{platform} is not connected. Connect the account in Settings → Platform connections.")

    def _status(self, post: dict[str, Any]):
        return combine_post_status(post["status"], post.get("approval_status"), post.get("simulated_at"))

    # ---------- scheduling ----------

    def schedule(self, post_ids: list[int], when: Optional[datetime] = None) -> list[dict[str, Any]]:
        results = []
        now = datetime.now(timezone.utc)
        for pid in post_ids:
            post = self.repo.get_post_ext(pid)
            if not post:
                results.append({"post_id": pid, "scheduled": False, "message": "Post not found."})
                continue
            if post.get("approval_status") != "Approved":
                results.append({"post_id": pid, "scheduled": False,
                                "message": "Refused: the post is not approved."})
                continue
            target = when or _parse_iso(post.get("suggested_publish_time")) or now + timedelta(hours=1)
            if target < now:
                target = now + timedelta(minutes=5)
            ok = self.repo.schedule_approved_post(pid, target)
            post = self.repo.get_post_ext(pid)
            results.append({"post_id": pid, "scheduled": ok, "scheduled_at": post.get("scheduled_at"),
                            "status": self._status(post).value,
                            "message": "Scheduled (no post is published until it is executed)." if ok
                            else "Not scheduled: the post is already simulated, published or not in a schedulable state."})
        return results

    # ---------- publishing ----------

    def publish(self, post_id: int, mode: ExecutionMode = ExecutionMode.SIMULATION,
                confirm_live: bool = False) -> PublishResult:
        post = self.repo.get_post_ext(post_id)
        if not post:
            raise LookupError(f"Post {post_id} not found")
        platform = post["platform"]

        def result(outcome: str, message: str, **kw) -> PublishResult:
            fresh = self.repo.get_post_ext(post_id) or post
            return PublishResult(post_id=post_id, platform=platform, mode=mode, outcome=outcome,
                                 post_status=self._status(fresh), message=message, **kw)

        if post.get("approval_status") != "Approved":
            return result("refused", "Refused: content must be approved before it can be published or simulated.")
        if post["status"] == "Published":
            return result("already_done", "Already published; nothing was sent again.",
                          platform_post_id=post.get("platform_post_id"))
        if mode == ExecutionMode.SIMULATION and post.get("simulated_at"):
            return result("already_done", "Already simulated; nothing was repeated.")
        if mode == ExecutionMode.LIVE and post.get("live_outcome_unknown_at"):
            return result("refused", "Refused: an earlier live attempt may already have created this post "
                          "(the platform's answer was lost). Use 'Verify on platform' before trying again.")

        adapter: SocialAdapter
        if mode == ExecutionMode.LIVE:
            if self.settings.social_simulation_mode:
                return result("refused", "Refused: SOCIAL_SIMULATION_MODE is on, so live publishing is disabled.")
            if not confirm_live:
                return result("refused", "Refused: live publishing needs confirm_live=true from the user.")
            if self.settings.auth_mode != "token":
                return result("refused", "Refused: live publishing requires real authentication (AUTH_MODE=token).")
            try:
                caps = PLATFORM_CAPABILITIES[Platform(platform)]
            except ValueError:
                return result("refused", f"Refused: unknown platform {platform}.")
            if not caps["live_publishing"]:
                return result("refused", f"Refused: {caps['notes']}")
            try:
                adapter = self._live_adapter(platform, self.repo.owner_of_post(post_id))
            except ValueError as exc:
                return result("refused", f"Refused: {exc}")
            if platform == "Instagram" and not post.get("media_url"):
                return result("refused", "Refused: Instagram needs a public JPEG image URL on the post "
                              "(text-only Instagram posts are not possible).")
            if platform == "TikTok":
                if not post.get("media_url"):
                    return result("refused", "Refused: TikTok needs a JPG/WEBP photo URL from your verified site on "
                                  "the post (text-only TikTok posts are not possible).")
                from app.services.social.providers.base import ProviderError
                checker = getattr(getattr(adapter, "provider", None), "check_media_url", None)
                if checker:
                    try:
                        checker(post["media_url"])
                    except ProviderError as exc:
                        return result("refused", f"Refused: {exc}")
        else:
            adapter = self.simulation

        text = post["content"]
        attempt_id = self.repo.begin_publish_attempt(post_id, platform, mode.value,
                                                     {"characters": len(text), "adapter": adapter.name})
        if attempt_id is None:
            return result("already_done", "Another attempt for this post is in progress or already succeeded.")

        try:
            if post.get("media_url") and "media_url" in inspect.signature(adapter.publish).parameters:
                outcome = adapter.publish(platform, text, media_url=post["media_url"])
            else:
                outcome = adapter.publish(platform, text)
        except Exception as exc:  # adapter bug: record and fail closed
            log.exception("Adapter crashed")
            self.repo.finish_publish_attempt(attempt_id, False, error=str(exc))
            self.repo.mark_post_failed(post_id, str(exc))
            return result("failed", f"Execution error: {exc}", attempt_id=attempt_id)

        if not outcome.ok and getattr(outcome, "outcome_unknown", False):
            # D1 fix: the request may have created the post. Do NOT mark it Failed (that would allow a
            # second send); block live retries until the user verifies on the platform.
            self.repo.finish_publish_attempt_unknown(attempt_id, outcome.error or "outcome unknown")
            self.repo.mark_live_outcome_unknown(post_id)
            self.repo.log_error("Execution", f"Post {post_id} live outcome UNKNOWN on {platform}: {outcome.error}")
            return result("unknown", f"Outcome unknown: {outcome.error} Use 'Verify on platform' before any retry.",
                          attempt_id=attempt_id)

        if not outcome.ok:
            self.repo.finish_publish_attempt(attempt_id, False, response=outcome.response, error=outcome.error)
            self.repo.mark_post_failed(post_id, outcome.error or "unknown")
            label = "Simulation" if outcome.simulated else "Publishing"
            return result("failed", f"{label} failed: {outcome.error}", attempt_id=attempt_id)

        self.repo.finish_publish_attempt(attempt_id, True, response=outcome.response)
        if outcome.simulated:
            self.repo.mark_post_simulated(post_id)
            self.repo.log_info("Execution", f"Post {post_id} simulated on {platform} (nothing was sent)")
            return result("simulated", "Simulated only: no request was sent to the platform.", attempt_id=attempt_id)

        self.repo.mark_post_live_published(post_id, outcome.platform_post_id)
        self.repo.set_post_permalink(post_id, getattr(outcome, "permalink", None))
        self.repo.log_info("Execution", f"Post {post_id} published on {platform} id={outcome.platform_post_id}")
        return result("published", f"Published on {platform}.", platform_post_id=outcome.platform_post_id,
                      attempt_id=attempt_id, permalink=getattr(outcome, "permalink", None))

    # ---------- verifying an unknown live outcome ----------

    def verify_live(self, post_id: int, user_confirms_not_published: bool = False) -> dict[str, Any]:
        """Resolves an UNKNOWN live outcome: looks the post up on the platform (when the API allows it),
        or accepts the user's explicit confirmation that it does not exist."""
        post = self.repo.get_post_ext(post_id)
        if not post:
            raise LookupError(f"Post {post_id} not found")
        if not post.get("live_outcome_unknown_at"):
            return {"post_id": post_id, "status": "nothing_to_verify",
                    "message": "This post has no unknown live outcome."}
        platform = post["platform"]
        from app.services.social.connections import PLATFORM_KEY
        from app.services.social.providers.base import ProviderError
        found, checked = None, False
        owner = self.repo.owner_of_post(post_id)
        if self.connections and owner and self.connections.has_connection(owner, PLATFORM_KEY.get(platform, "")):
            try:
                prov = self.connections.provider(owner, PLATFORM_KEY[platform])
                since = (post["live_outcome_unknown_at"] or "").replace(" ", "T")
                since_dt = datetime.fromisoformat(since.replace("Z", "+00:00"))
                if since_dt.tzinfo is None:
                    since_dt = since_dt.replace(tzinfo=timezone.utc)
                found = prov.find_recent_post(post["content"], (since_dt - timedelta(minutes=10)).isoformat())
                checked = True
            except ProviderError as exc:
                if exc.kind != "unsupported":
                    return {"post_id": post_id, "status": "check_failed", "message": str(exc)}
        if found:
            self.repo.mark_post_live_published(post_id, found)
            self.repo.clear_live_outcome_unknown(post_id)
            self.repo.log_info("Execution", f"Post {post_id}: unknown outcome resolved, found on {platform} id={found}")
            return {"post_id": post_id, "status": "found_published", "platform_post_id": found,
                    "message": f"The post exists on {platform}; it is now recorded as Published (not sent again)."}
        if checked:
            self.repo.clear_live_outcome_unknown(post_id)
            return {"post_id": post_id, "status": "not_found",
                    "message": f"No matching post was found on {platform}. A new live attempt is allowed."}
        if user_confirms_not_published:
            self.repo.clear_live_outcome_unknown(post_id)
            self.repo.log_info("Execution", f"Post {post_id}: user confirmed it is not on {platform}")
            return {"post_id": post_id, "status": "cleared_by_user",
                    "message": "Recorded your confirmation that the post is not on the platform. A new attempt is allowed."}
        return {"post_id": post_id, "status": "manual_check_needed",
                "message": f"{platform} cannot be searched through the API with this access. Check the account "
                           "yourself, then confirm that the post is not there."}

    def dispatch_due(self, mode: ExecutionMode = ExecutionMode.SIMULATION,
                     confirm_live: bool = False) -> list[PublishResult]:
        return [self.publish(p["id"], mode, confirm_live) for p in self.repo.due_approved_posts()]

    def execute_approved(self, post_ids: list[int], publish_mode: str) -> list[dict[str, Any]]:
        """Workflow entry point after approval: schedule, or simulate immediately."""
        scheduled = self.schedule(post_ids)
        if publish_mode != "publish_now":
            return scheduled
        out = []
        for item in scheduled:
            res = self.publish(item["post_id"], ExecutionMode.SIMULATION)
            out.append({**item, "execution": res.model_dump(mode="json")})
        return out
