"""Security audit 2026-12-16: secrets must not reach the console through HTTP client request logs."""

from __future__ import annotations

import logging

import httpx


def test_http_client_request_urls_are_not_logged(settings, caplog):
    from app.main import create_app
    from app.orchestrator.service import MarketMindService
    from tests.conftest import FakeSentiment

    svc = MarketMindService(settings, sentiment=FakeSentiment())
    try:
        logging.getLogger("httpx").setLevel(logging.NOTSET)   # start from the library default
        create_app(svc)                                       # configures logging like the real server
        caplog.set_level(logging.INFO)                    # root at INFO, as with LOG_LEVEL=INFO
        client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={})))
        client.get("https://graph.facebook.com/v26.0/debug_token",
                   params={"input_token": "EAA-USER-TOKEN-xyz", "access_token": "123|APP-SECRET-abc"})
        logged = " ".join(r.getMessage() for r in caplog.records)
        assert "APP-SECRET-abc" not in logged and "EAA-USER-TOKEN-xyz" not in logged
        assert logging.getLogger("httpx").getEffectiveLevel() >= logging.WARNING
    finally:
        svc.close()
