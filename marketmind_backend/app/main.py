"""MarketMind AI FastAPI application.

Run (from marketmind_backend/):
    uvicorn app.main:app --host 0.0.0.0 --port 8000
Docs: http://localhost:8000/docs
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.routes.endpoints import ROUTERS
from app.core.config import get_settings
from app.core.errors import AppError
from app.orchestrator.service import MarketMindService
from app.schemas.enums import ExecutionMode

log = logging.getLogger("marketmind")


def _error(status: int, code: str, message: str, details=None) -> JSONResponse:
    return JSONResponse(status_code=status, content={"success": False, "data": None,
                                                     "error": {"code": code, "message": message, "details": details}})


async def _scheduler_loop(service: MarketMindService, interval: int) -> None:
    """Simulates due scheduled posts. Never publishes live."""
    while True:
        await asyncio.sleep(interval)
        try:
            results = await asyncio.to_thread(service.execution_agent.dispatch_due, ExecutionMode.SIMULATION)
            if results:
                log.info("Scheduler simulated %d due posts", len(results))
        except Exception:
            log.exception("Scheduler iteration failed")


def validate_security_settings(settings) -> None:
    """Fail fast on unsafe combinations instead of running insecurely."""
    if settings.auth_mode not in ("dev", "token"):
        raise RuntimeError("AUTH_MODE must be 'dev' or 'token'")
    if settings.app_env == "production" and settings.auth_mode != "token":
        raise RuntimeError("APP_ENV=production requires AUTH_MODE=token (X-User-Id is not authentication)")
    if settings.auth_mode == "token" and len(settings.auth_secret_key) < 32:
        raise RuntimeError("AUTH_MODE=token requires AUTH_SECRET_KEY with at least 32 characters")
    if settings.app_env == "production" and settings.cors_origins == ["*"]:
        raise RuntimeError("Set CORS_ORIGINS to your app's origin(s) in production")


class TimingMiddleware:
    """Pure ASGI middleware: logs each request with its duration after the response has been
    sent (a line therefore means the client really received it) and adds X-Response-Time-ms."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        t0 = time.perf_counter()
        status: dict = {"code": None}

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
                elapsed = f"{(time.perf_counter() - t0) * 1000:.0f}".encode()
                message = {**message, "headers": [*message.get("headers", []), (b"x-response-time-ms", elapsed)]}
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            ms = (time.perf_counter() - t0) * 1000
            log.log(logging.WARNING if ms > 5000 else logging.INFO, "%s %s -> %s in %.0f ms",
                    scope.get("method"), scope.get("path"), status["code"] or "no response sent", ms)


def quiet_http_client_logs() -> None:
    """httpx logs every request URL at INFO. Meta Graph calls carry the access token (and, for debug_token,
    app-id|app-secret) in the query string, so INFO logging would print secrets to the console.
    Only warnings and errors from the HTTP client are logged (security audit 2026-12-16)."""
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)


def create_app(service: MarketMindService | None = None) -> FastAPI:
    settings = service.settings if service else get_settings()
    validate_security_settings(settings)
    logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    quiet_http_client_logs()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.service = service or MarketMindService(settings)
        st = app.state.service.sentiment.status()
        log.info("MarketMind ready: auth=%s simulation=%s llm_mock=%s sentiment_engine=%s model=%s fallback=%s",
                 settings.auth_mode, settings.social_simulation_mode, settings.llm_mock_mode, st.get("engine"),
                 st.get("model_version"), getattr(app.state.service.sentiment, "fallback_reason", None))
        if settings.sentiment_preload:
            threading.Thread(target=lambda: _safe_preload(app.state.service), daemon=True).start()
        task = None
        if settings.scheduler_enabled:
            task = asyncio.create_task(_scheduler_loop(app.state.service, settings.scheduler_interval_seconds))
        yield
        if task:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        if service is None:
            app.state.service.close()

    app = FastAPI(title="MarketMind AI API", version="1.0.0", lifespan=lifespan,
                  description="4 functional agents + LangGraph orchestrator. Simulation mode is the default.")
    app.add_middleware(TimingMiddleware)

    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"],
                       allow_headers=["*"], allow_credentials=False)

    @app.exception_handler(AppError)
    async def app_error(_: Request, exc: AppError):
        return _error(exc.status_code, exc.code, exc.message, exc.details)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError):
        details = [{"field": ".".join(str(p) for p in e["loc"][1:]), "message": e["msg"]} for e in exc.errors()]
        first = details[0] if details else {"field": "", "message": "Invalid request"}
        return _error(422, "validation_error", f"{first['field']}: {first['message']}".strip(": "), details)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_: Request, exc: StarletteHTTPException):
        return _error(exc.status_code, "http_error", str(exc.detail))

    @app.exception_handler(Exception)
    async def unhandled(_: Request, exc: Exception):
        log.exception("Unhandled error")
        return _error(500, "internal_error", "Unexpected server error. See the backend log for details.")

    for router in ROUTERS:
        app.include_router(router)
    return app


def _safe_preload(service: MarketMindService) -> None:
    try:
        service.sentiment.predict(["warm up"])
    except Exception as exc:
        log.warning("Sentiment preload failed: %s", exc)


app = create_app()
