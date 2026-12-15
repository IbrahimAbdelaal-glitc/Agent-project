# MarketMind AI: backend test report

**Date:** 2026-12-15, updated 2026-12-16.

## Results

| Run | Environment | Command | Result |
|---|---|---|---|
| 1 | Claude container, Linux, Python 3.13.18, torch 2.15, transformers 5.27; no model files | `python3 -m pytest -q -p no:cacheprovider` | **138 passed, 17 skipped** (15 need the XLM-R checkpoint, 2 need GloVe) |
| 2 | **User's Windows 11 PC**, Python 3.13.7, project `.venv`; real `.env` present | same, via `.venv\Scripts\python` | **16 failed, 122 passed, 17 skipped**: see "Defect found" below. Log: `reports/pytest_windows_20261215_run1_env_leak.txt` |
| 4 | Claude container after the TikTok integration | `python3 -m pytest -q` | **157 passed, 17 skipped** (+16 TikTok tests, +1 encryption-key test) |
| 5 | **User's Windows 11 PC** after the TikTok integration, without `SENTIMENT_V2_MODEL_DIR` set | `.venv\Scripts\python -m pytest -q` | **157 passed, 17 skipped** in 67 s. Log: `reports/pytest_windows_tiktok_20261216.txt`. The 15 real-model tests run only when that variable is set, as in run 3 |
| 6 | **User's Windows 11 PC** after the TikTok integration, **with** `SENTIMENT_V2_MODEL_DIR` (real XLM-R) | `.venv\Scripts\python -m pytest -q` | **172 passed, 2 skipped** in 119 s (the 2 skips need GloVe). Log: `reports/pytest_windows_tiktok_20261216.txt` (replaces run 5's file) |
| 3 | **User's Windows 11 PC** after the fix, with `SENTIMENT_V2_MODEL_DIR` = the real checkpoint | `$env:SENTIMENT_V2_MODEL_DIR=…; .venv\Scripts\python -m pytest -q -p no:cacheprovider` | **153 passed, 2 skipped** in 90 s (the 2 skips need GloVe vectors, the old baseline). Log: `reports/pytest_windows_20261215.txt` |

### Defect found and fixed (test isolation)
- **Problem:** the test settings read the developer's real `marketmind_backend/.env` (`AUTH_MODE=token`, `META_LOGIN_CONFIG_ID`, `SOCIAL_SIMULATION_MODE=false`). Dev-mode tests then got HTTP 401, and the `scope` test saw a config_id.
- **Reproduced in the container:** a real-style `.env` gave the same 16 failures.
- **Fix:** `tests/conftest.py` ignores the project `.env`. Other `.env` files still load, so the parser test still runs.
- **Verified:** 138 passed with and without a `.env` [container], and 153 passed on the PC.
- **No test was removed or weakened for this fix.**

## Coverage by area

| Area | Tests |
|---|---|
| Unit: agents, KPI formulas, rules | `test_agents.py` |
| Integration: workflow, API, restart, retries | `test_workflow_api.py` |
| Database: migrations v1–v3, trigger, isolation, unique publish | `test_database.py` + team legacy tests |
| Auth: token, expiry, rate limit, production guard | `test_auth.py` |
| User isolation | `test_user_isolation`, `test_owner_isolation` |
| OAuth CSRF (single-use state), token encryption, no secrets in responses | `test_platform_integration.py` |
| Platform API failures: expired, revoked, rate limit, unknown outcome, Meta errors | `test_platform_integration.py` (mocked HTTP) |
| Duplicate publishing | `test_live_requires_confirmation_and_publishes_once`, `test_unknown_outcome_*` |
| LLM failures and time budget | `test_performance_safety.py` |
| Scheduling | `test_duplicate_scheduling_is_idempotent` |
| Restart and recovery | `test_workflow_survives_restart` |
| Sentiment (real model on the PC) | `test_sentiment_integration.py`, `test_sentiment_v2.py`, `test_e2e_real_model.py` |

## Not covered by automated tests

- **Real Meta calls:** the automated tests mock HTTP. The real calls were done by hand in Scenario B (see the E2E report).
- **CSRF for cookies:** not applicable. The API uses bearer tokens, not cookies.
- **API-wide rate limiting:** only login is rate-limited.


### Test premises changed by the TikTok scope decision (2026-12-16)
These tests were updated, with the same or stronger assertions:
- `test_unsupported_platform_is_explicit` now uses LinkedIn/X.
- The legacy DB rejection test now uses "LinkedIn".
- The capability test now asserts that TikTok is supported and LinkedIn is not.
- The migrations list is now `[1, 2, 3, 4]`.
- The connection list is now `facebook, instagram, tiktok`.
- The unsupported-platform API test now also checks the exact supported list.

No test was removed.


## Final audit runs (2026-12-16, 01:31–01:35 Cairo) [PC]
Environment: Python 3.13.7, torch 2.15.0+cpu, transformers 5.26.0, `SENTIMENT_V2_MODEL_DIR` = the real checkpoint.

| Run | Result | Log |
|---|---|---|
| 7: before the security fix | **172 passed, 2 skipped** (110 s). Skips: `test_sentiment.py:51` and `:70`, "model weights / GloVe not prepared" (old baseline) | `pytest_windows_final_20261216.txt` |
| 8: after the security fix (+ `tests/test_log_secrets.py`) | **173 passed, 2 skipped** (103 s) | `pytest_windows_final2_20261216.txt` |
| Container after the fix | 158 passed, 17 skipped (no model files) | — |

The new test fails without the fix (checked in the container) and passes with it.
