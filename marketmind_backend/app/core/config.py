"""Environment-based configuration. Every secret comes from the environment
(or a local .env file that is never committed)."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]


def _load_dotenv(path: Path) -> None:
    """Minimal .env loader (KEY=VALUE lines); real environment variables win."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if value[:1] in {'"', "'"} and value.count(value[0]) >= 2:
            value = value[1:value.index(value[0], 1)]          # quoted: keep everything inside the quotes
        else:
            value = re.split(r"\s+#", value, maxsplit=1)[0].strip()  # unquoted: drop an inline "  # comment"
        os.environ.setdefault(key.strip(), value)


def _bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _path(name: str, default: str) -> str:
    value = os.getenv(name) or default
    p = Path(value)
    return str(p if p.is_absolute() else BACKEND_ROOT / p)


# Facebook Page publishing + reading, and Instagram (via the same Facebook Login). Names come from the
# Pages API "Posts" / "Comments" docs and the Instagram "Content Publishing" doc (checked 2026-12-15).
# Verify them against your app's use-case screen; override with META_OAUTH_SCOPES if Meta renamed any.
DEFAULT_META_SCOPES = ",".join([
    "pages_show_list", "pages_read_engagement", "pages_manage_posts", "pages_read_user_content",
    "pages_manage_engagement", "read_insights", "business_management",
    "instagram_basic", "instagram_content_publish", "instagram_manage_comments", "instagram_manage_insights",
])
DEFAULT_TIKTOK_SCOPES = "user.info.basic,video.publish,video.list"


@dataclass(frozen=True)
class Settings:
    app_env: str
    database_path: str
    checkpoint_db_path: str
    cors_origins: list[str]
    log_level: str

    # LLM
    llm_mock_mode: bool
    llm_provider: str
    llm_base_url: str
    llm_api_key: str
    llm_model: str
    llm_timeout_seconds: float
    llm_campaign_budget_seconds: float

    # Social execution
    social_simulation_mode: bool
    facebook_page_id: str
    facebook_page_access_token: str
    facebook_graph_version: str
    scheduler_enabled: bool
    scheduler_interval_seconds: int

    # Sentiment
    sentiment_model_path: str
    sentiment_metrics_path: str
    sentiment_dataset_path: str
    glove_kv_path: str
    glove_gensim_name: str
    sentiment_allow_download: bool
    sentiment_preload: bool
    sentiment_min_comments: int
    sentiment_engine: str
    auth_mode: str
    auth_secret_key: str
    auth_token_ttl_seconds: int
    auth_allow_registration: bool
    sentiment_v2_model_dir: str
    sentiment_v2_verify_checksums: bool

    max_posts_per_campaign: int = 12
    # --- Real platform integrations (OAuth). Secrets come only from the environment / .env.
    public_base_url: str = "http://localhost:8000"
    token_encryption_key: str = ""
    meta_app_id: str = ""
    meta_app_secret: str = ""
    meta_oauth_scopes: str = ""
    meta_login_config_id: str = ""
    facebook_post_insight_metrics: str = ""
    instagram_media_insight_metrics: str = ""
    social_http_timeout_seconds: float = 20.0
    # TikTok (Login Kit for Desktop + Content Posting API photo posts + Display API).
    tiktok_client_key: str = ""
    tiktok_client_secret: str = ""
    tiktok_scopes: str = ""
    tiktok_media_url_prefix: str = ""       # verified URL prefix in the TikTok portal, e.g. https://you.github.io/marketmind/media/
    tiktok_privacy_level: str = "SELF_ONLY"  # unaudited apps can only post privately
    tiktok_publish_wait_seconds: int = 90
    extra: dict = field(default_factory=dict)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    _load_dotenv(BACKEND_ROOT / ".env")
    origins = os.getenv("CORS_ORIGINS", "*")
    return Settings(
        app_env=os.getenv("APP_ENV", "development"),
        database_path=_path("DATABASE_PATH", "data/marketmind.db"),
        checkpoint_db_path=_path("CHECKPOINT_DB_PATH", "data/workflow_checkpoints.db"),
        cors_origins=[o.strip() for o in origins.split(",") if o.strip()],
        log_level=os.getenv("LOG_LEVEL", "INFO"),
        llm_mock_mode=_bool("LLM_MOCK_MODE", True),
        llm_provider=os.getenv("LLM_PROVIDER", "openai_compatible"),
        llm_base_url=os.getenv("LLM_BASE_URL", ""),
        llm_api_key=os.getenv("LLM_API_KEY", ""),
        llm_model=os.getenv("LLM_MODEL", ""),
        llm_timeout_seconds=float(os.getenv("LLM_TIMEOUT_SECONDS", "60")),
        llm_campaign_budget_seconds=float(os.getenv("LLM_CAMPAIGN_BUDGET_SECONDS", "90")),
        social_simulation_mode=_bool("SOCIAL_SIMULATION_MODE", True),
        facebook_page_id=os.getenv("FACEBOOK_PAGE_ID", ""),
        facebook_page_access_token=os.getenv("FACEBOOK_PAGE_ACCESS_TOKEN", ""),
        facebook_graph_version=os.getenv("FACEBOOK_GRAPH_VERSION", "v26.0"),
        scheduler_enabled=_bool("SCHEDULER_ENABLED", False),
        scheduler_interval_seconds=int(os.getenv("SCHEDULER_INTERVAL_SECONDS", "60")),
        sentiment_model_path=_path("SENTIMENT_MODEL_PATH", "models/sentiment/sentiment_nn.pt"),
        sentiment_metrics_path=_path("SENTIMENT_METRICS_PATH", "models/sentiment/metrics.json"),
        sentiment_dataset_path=_path("SENTIMENT_DATASET_PATH", "data/IMDB_Dataset.csv"),
        glove_kv_path=_path("GLOVE_KV_PATH", "models/glove-wiki-gigaword-100.kv"),
        glove_gensim_name=os.getenv("GLOVE_GENSIM_NAME", "glove-wiki-gigaword-100"),
        sentiment_allow_download=_bool("SENTIMENT_ALLOW_DOWNLOAD", False),
        sentiment_preload=_bool("SENTIMENT_PRELOAD", False),
        sentiment_min_comments=int(os.getenv("SENTIMENT_MIN_COMMENTS", "5")),
        sentiment_engine=os.getenv("SENTIMENT_ENGINE", "transformer_v2"),
        auth_mode=os.getenv("AUTH_MODE", "dev"),
        auth_secret_key=os.getenv("AUTH_SECRET_KEY", ""),
        auth_token_ttl_seconds=int(os.getenv("AUTH_TOKEN_TTL_SECONDS", str(12 * 3600))),
        auth_allow_registration=_bool("AUTH_ALLOW_REGISTRATION", True),
        sentiment_v2_model_dir=_path("SENTIMENT_V2_MODEL_DIR", "models/sentiment_v2"),
        sentiment_v2_verify_checksums=_bool("SENTIMENT_V2_VERIFY_CHECKSUMS", True),
        max_posts_per_campaign=int(os.getenv("MAX_POSTS_PER_CAMPAIGN", "12")),
        public_base_url=(os.getenv("PUBLIC_BASE_URL") or "http://localhost:8000").rstrip("/"),
        token_encryption_key=os.getenv("TOKEN_ENCRYPTION_KEY", ""),
        meta_app_id=os.getenv("META_APP_ID", ""),
        meta_app_secret=os.getenv("META_APP_SECRET", ""),
        meta_oauth_scopes=os.getenv("META_OAUTH_SCOPES", DEFAULT_META_SCOPES),
        meta_login_config_id=os.getenv("META_LOGIN_CONFIG_ID", ""),
        facebook_post_insight_metrics=os.getenv("FACEBOOK_POST_INSIGHT_METRICS", ""),
        instagram_media_insight_metrics=os.getenv("INSTAGRAM_MEDIA_INSIGHT_METRICS", ""),
        social_http_timeout_seconds=float(os.getenv("SOCIAL_HTTP_TIMEOUT_SECONDS", "20")),
        tiktok_client_key=os.getenv("TIKTOK_CLIENT_KEY", ""),
        tiktok_client_secret=os.getenv("TIKTOK_CLIENT_SECRET", ""),
        tiktok_scopes=os.getenv("TIKTOK_SCOPES", DEFAULT_TIKTOK_SCOPES),
        tiktok_media_url_prefix=os.getenv("TIKTOK_MEDIA_URL_PREFIX", ""),
        tiktok_privacy_level=(os.getenv("TIKTOK_PRIVACY_LEVEL") or "SELF_ONLY").upper(),
        tiktok_publish_wait_seconds=int(os.getenv("TIKTOK_PUBLISH_WAIT_SECONDS", "90")),
    )
