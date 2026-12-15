"""REST endpoints. Every response uses {"success", "data", "error"}."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query

from app.api.deps import get_owner, get_service, ok
from app.orchestrator.service import MarketMindService
from fastapi.responses import HTMLResponse

from app.schemas.models import (
    SelectPageRequest, VerifyLiveRequest,
    ApprovalRequest, CampaignBrief, CampaignUpdate, CommentsImportRequest, ContentGenerateRequest,
    MetricsImportRequest, PostEdit, PublishRequest, RecommendationUpdate, ScheduleRequest, SentimentRequest,
)
import threading
import time

from pydantic import BaseModel, Field

from app.core.errors import AppError
from app.core.security import USERNAME_RE, hash_password, issue_token, verify_password
from app.services.sentiment.service import SentimentUnavailableError

Svc = Depends(get_service)
Owner = Depends(get_owner)

system = APIRouter(prefix="/api", tags=["system"])
campaigns = APIRouter(prefix="/api/campaigns", tags=["campaigns"])
posts = APIRouter(prefix="/api/posts", tags=["posts"])
social = APIRouter(prefix="/api/social", tags=["execution"])
content = APIRouter(prefix="/api/content", tags=["content"])
analytics = APIRouter(prefix="/api/analytics", tags=["analytics"])
recs = APIRouter(prefix="/api/recommendations", tags=["recommendations"])
sentiment = APIRouter(prefix="/api/sentiment", tags=["sentiment"])
auth = APIRouter(prefix="/api/auth", tags=["auth"])
connections = APIRouter(prefix="/api/connections", tags=["platform connections"])


# ---------------- auth ----------------

class Credentials(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=8, max_length=128)


_failed: dict[str, list[float]] = {}
_failed_lock = threading.Lock()
MAX_FAILED, WINDOW = 5, 15 * 60


def _check_rate(username: str) -> None:
    now = time.time()
    with _failed_lock:
        recent = [t for t in _failed.get(username, []) if now - t < WINDOW]
        _failed[username] = recent
        if len(recent) >= MAX_FAILED:
            raise AppError(429, "too_many_attempts", "Too many failed logins; try again in 15 minutes")


def _token_mode(svc: MarketMindService) -> None:
    if svc.settings.auth_mode != "token":
        raise AppError(400, "auth_disabled", "The server runs in development identity mode (AUTH_MODE=dev)")


@auth.get("/config")
def auth_config(svc: MarketMindService = Svc):
    return ok({"mode": svc.settings.auth_mode,
               "registration_open": svc.settings.auth_mode == "token" and svc.settings.auth_allow_registration,
               "note": None if svc.settings.auth_mode == "token" else
               "Development identity (X-User-Id). Not authentication; for local demos only."})


@auth.post("/register", status_code=201)
def register(c: Credentials, svc: MarketMindService = Svc):
    _token_mode(svc)
    if not svc.settings.auth_allow_registration:
        raise AppError(403, "registration_closed", "Registration is disabled on this server")
    if not USERNAME_RE.match(c.username):
        raise AppError(422, "validation_error", "Username: 3-64 letters, digits or _ . @ -")
    if not svc.repo.create_user(c.username, hash_password(c.password)):
        raise AppError(409, "conflict", "Username already taken")
    return ok({"username": c.username})


@auth.post("/login")
def login(c: Credentials, svc: MarketMindService = Svc):
    _token_mode(svc)
    _check_rate(c.username)
    user = svc.repo.get_user(c.username)
    if not user or not verify_password(c.password, user["password_hash"]):
        with _failed_lock:
            _failed.setdefault(c.username, []).append(time.time())
        raise AppError(401, "invalid_credentials", "Wrong username or password")
    token = issue_token(c.username, svc.settings.auth_secret_key, svc.settings.auth_token_ttl_seconds)
    return ok({"token": token, "username": c.username, "expires_in": svc.settings.auth_token_ttl_seconds})


@auth.get("/me")
def me(svc: MarketMindService = Svc, owner: str = Owner):
    return ok({"username": owner, "mode": svc.settings.auth_mode})


# ---------------- system ----------------

@system.get("/health")
def health(svc: MarketMindService = Svc):
    return ok({"status": "ok", "simulation_mode": svc.settings.social_simulation_mode,
               "llm_mock_mode": svc.settings.llm_mock_mode, "auth_mode": svc.settings.auth_mode,
               "sentiment_engine": getattr(svc.sentiment, "engine", None)})


@system.get("/system/status")
def system_status(svc: MarketMindService = Svc, owner: str = Owner):
    return ok(svc.system_status())


@system.get("/dashboard/summary")
def dashboard(svc: MarketMindService = Svc, owner: str = Owner):
    return ok(svc.dashboard(owner))


# ---------------- campaigns ----------------

@campaigns.post("/create", status_code=201)
def create_campaign(brief: CampaignBrief, svc: MarketMindService = Svc, owner: str = Owner):
    """Creates the campaign and runs the workflow up to the approval checkpoint."""
    return ok(svc.create_campaign(owner, brief))


@campaigns.get("/")
def list_campaigns(svc: MarketMindService = Svc, owner: str = Owner):
    return ok(svc.list_campaigns(owner))


@campaigns.get("/{campaign_id}")
def get_campaign(campaign_id: int, svc: MarketMindService = Svc, owner: str = Owner):
    return ok(svc.campaign_detail(owner, campaign_id))


@campaigns.patch("/{campaign_id}")
def update_campaign(campaign_id: int, upd: CampaignUpdate, svc: MarketMindService = Svc, owner: str = Owner):
    return ok(svc.update_campaign(owner, campaign_id, upd))


@campaigns.delete("/{campaign_id}")
def delete_campaign(campaign_id: int, svc: MarketMindService = Svc, owner: str = Owner):
    svc.delete_campaign(owner, campaign_id)
    return ok({"deleted": campaign_id})


@campaigns.get("/{campaign_id}/strategy")
def get_strategy(campaign_id: int, svc: MarketMindService = Svc, owner: str = Owner):
    return ok(svc.campaign_detail(owner, campaign_id)["strategy"])


@campaigns.get("/{campaign_id}/posts")
def campaign_posts(campaign_id: int, svc: MarketMindService = Svc, owner: str = Owner):
    return ok(svc.list_posts(owner, campaign_id=campaign_id))


@campaigns.get("/{campaign_id}/workflow")
def workflow(campaign_id: int, svc: MarketMindService = Svc, owner: str = Owner):
    return ok(svc.workflow_status(owner, campaign_id))


@campaigns.post("/{campaign_id}/approve")
def approve(campaign_id: int, req: ApprovalRequest, svc: MarketMindService = Svc, owner: str = Owner):
    """Resumes the paused workflow with the user's approve/reject decisions."""
    return ok(svc.approve(owner, campaign_id, req))


@campaigns.post("/{campaign_id}/regenerate")
def regenerate(campaign_id: int, svc: MarketMindService = Svc, owner: str = Owner):
    return ok(svc.regenerate(owner, campaign_id))


@campaigns.post("/{campaign_id}/metrics", status_code=201)
def import_metrics(campaign_id: int, req: MetricsImportRequest, svc: MarketMindService = Svc, owner: str = Owner):
    return ok(svc.import_metrics(owner, campaign_id, req))


@campaigns.post("/{campaign_id}/comments", status_code=201)
def import_comments(campaign_id: int, req: CommentsImportRequest, svc: MarketMindService = Svc, owner: str = Owner):
    return ok(svc.import_comments(owner, campaign_id, req))


@campaigns.post("/{campaign_id}/analyze")
def analyze(campaign_id: int, svc: MarketMindService = Svc, owner: str = Owner):
    """Runs Agent 3 + Agent 4 (resumes the workflow if it is waiting for data)."""
    return ok(svc.analyze(owner, campaign_id))


@campaigns.get("/{campaign_id}/recommendations")
def get_recommendations(campaign_id: int, include_history: bool = False,
                        svc: MarketMindService = Svc, owner: str = Owner):
    return ok(svc.recommendations(owner, campaign_id, include_history))


# ---------------- posts / execution ----------------

@posts.get("/")
def list_posts(status: Optional[str] = Query(default=None), campaign_id: Optional[int] = None,
               svc: MarketMindService = Svc, owner: str = Owner):
    return ok(svc.list_posts(owner, status, campaign_id))


@posts.patch("/{post_id}")
def edit_post(post_id: int, edit: PostEdit, svc: MarketMindService = Svc, owner: str = Owner):
    return ok(svc.edit_post(owner, post_id, edit))


@posts.get("/{post_id}/attempts")
def attempts(post_id: int, svc: MarketMindService = Svc, owner: str = Owner):
    return ok(svc.publish_attempts(owner, post_id))


@posts.post("/schedule")
def schedule(req: ScheduleRequest, svc: MarketMindService = Svc, owner: str = Owner):
    return ok(svc.schedule(owner, req))


@social.post("/publish")
def publish(req: PublishRequest, svc: MarketMindService = Svc, owner: str = Owner):
    """Simulation by default. Live needs SOCIAL_SIMULATION_MODE=false + credentials + confirm_live=true."""
    return ok(svc.publish(owner, req))


@social.post("/dispatch-due")
def dispatch_due(svc: MarketMindService = Svc, owner: str = Owner):
    """Simulates every approved post whose scheduled time has passed."""
    return ok(svc.dispatch_due(owner))


# ---------------- content studio ----------------

@content.post("/generate")
def generate(req: ContentGenerateRequest, svc: MarketMindService = Svc, owner: str = Owner):
    return ok(svc.generate_content(req))


# ---------------- analytics ----------------

@analytics.get("/{campaign_id}")
def get_analytics(campaign_id: int, svc: MarketMindService = Svc, owner: str = Owner):
    return ok(svc.analytics(owner, campaign_id))


@analytics.get("/{campaign_id}/audience")
def get_audience(campaign_id: int, svc: MarketMindService = Svc, owner: str = Owner):
    return ok(svc.analytics(owner, campaign_id)["audience"])


@recs.patch("/{rec_id}")
def decide(rec_id: int, upd: RecommendationUpdate, svc: MarketMindService = Svc, owner: str = Owner):
    return ok(svc.decide_recommendation(owner, rec_id, upd))


# ---------------- sentiment ----------------

@sentiment.get("/status")
def sentiment_status(svc: MarketMindService = Svc, owner: str = Owner):
    return ok(svc.sentiment.status())


@sentiment.post("/analyze")
def sentiment_analyze(req: SentimentRequest, svc: MarketMindService = Svc, owner: str = Owner):
    try:
        return ok(svc.sentiment.analyze(req.texts))
    except SentimentUnavailableError as exc:
        raise AppError(503, "sentiment_unavailable", str(exc)) from exc


# ---------------- platform connections (real accounts, OAuth) ----------------

@connections.get("/")
def connections_status(svc: MarketMindService = Svc, owner: str = Owner):
    """Connection status per platform. Never contains tokens or secrets."""
    return ok(svc.connections_status(owner))


@connections.post("/{provider}/start")
def connection_start(provider: str, svc: MarketMindService = Svc, owner: str = Owner):
    """provider: meta (Facebook + Instagram) or tiktok. Returns the URL to open in a browser."""
    return ok(svc.connection_start(owner, provider))


@connections.get("/{provider}/callback", response_class=HTMLResponse, include_in_schema=False)
def connection_callback(provider: str, state: Optional[str] = None, code: Optional[str] = None,
                        error: Optional[str] = None, error_description: Optional[str] = None,
                        svc: MarketMindService = Svc):
    """OAuth redirect target (opened by the user's browser). Authenticated by the single-use 'state'."""
    from app.services.social.connections import callback_page
    if provider not in ("meta", "tiktok"):
        return HTMLResponse(callback_page({"ok": False, "title": "Unknown provider", "message": provider}), 404)
    result = svc.connections.callback(provider, state, code, error, error_description)
    return HTMLResponse(callback_page(result), 200 if result["ok"] else 400)


@connections.post("/facebook/select-page")
def connection_select_page(req: SelectPageRequest, svc: MarketMindService = Svc, owner: str = Owner):
    return ok(svc.connection_select_page(owner, req.page_id))


@connections.post("/{platform}/validate")
def connection_validate(platform: str, svc: MarketMindService = Svc, owner: str = Owner):
    """Calls the platform with the stored token (identity check)."""
    return ok(svc.connection_validate(owner, platform))


@connections.delete("/{platform}")
def connection_disconnect(platform: str, svc: MarketMindService = Svc, owner: str = Owner):
    return ok(svc.connection_disconnect(owner, platform))


@campaigns.post("/{campaign_id}/sync")
def sync_campaign(campaign_id: int, svc: MarketMindService = Svc, owner: str = Owner):
    """Fetches real comments and metrics for this campaign's live posts from the connected platforms."""
    return ok(svc.sync_campaign(owner, campaign_id))


@connections.post("/{platform}/probe-metrics/{post_id}")
def probe_metrics(platform: str, post_id: int, svc: MarketMindService = Svc, owner: str = Owner):
    """Setup helper: tries candidate insight metric names on a live Facebook/Instagram post (read-only)."""
    return ok(svc.probe_metrics(owner, platform, post_id))


@posts.post("/{post_id}/verify-live")
def verify_live(post_id: int, req: VerifyLiveRequest, svc: MarketMindService = Svc, owner: str = Owner):
    """Resolves an unknown live-publishing outcome before any retry."""
    return ok(svc.verify_live(owner, post_id, req.user_confirms_not_published))


ROUTERS = [auth, system, campaigns, posts, social, content, analytics, recs, sentiment, connections]
