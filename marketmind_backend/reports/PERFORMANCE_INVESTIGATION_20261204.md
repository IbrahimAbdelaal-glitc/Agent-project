# "Campaign keeps loading": investigation, fixes and verification (2026-12-04)

Measurements come from Claude's Linux container (2 CPUs) running the real `sentiment_v2_xlmr_20261203` checkpoint. Nothing here comes from the user's Windows PC, and Flutter was not built or run (no SDK).

## 1. Status

| Item | Status |
|---|---|
| Backend unit tests | Completed and verified: 122 passed, 15 skipped (skips need the real model) |
| Integration and real-model tests | Completed and verified: 137 passed with `SENTIMENT_V2_MODEL_DIR` set |
| FastAPI endpoint, auth and persistence tests | Completed and verified (TestClient plus a live uvicorn with a restart) |
| Flutter syntax and API contract | Partially completed: tree-sitter parse finds 0 errors; every JSON key the Dart models read is present in real responses |
| Flutter build and runtime | Not tested (no Flutter SDK here) |
| End-to-end from the Flutter UI | Not tested by Claude. A replay of the app's request pattern against a live server was tested |
| XLM-R in the running backend | Verified in the container. Not verified on the PC |

## 2. Cause of the long loading

- **The user's run:** the PC database shows campaign 1 was created at 10:59:42 and reached `awaiting_approval` at 10:59:43, with 4 drafts pending.
  - The backend finished in about 1 s.
  - The workflow then **waits for the user to approve the drafts in AI Content**. That is by design, but the UI did not explain it.
  - No analysis ran, so the sentiment model was not the cause.
- **Real defects found:**
  - Agent 1 made one LLM call per post, each waiting for the full timeout when the LLM was slow or unreachable.
    - Measured with a stuck LLM and a 5 s timeout: 20.2 s before, 5.1 s after the fix.
    - At the default 60 s timeout this means about 4 minutes, longer than the app's 120 s limit.
    - With the default mock or template mode this does not happen.
  - Flutter used `localhost`. On Windows this tries IPv6 `::1` first, while the server listens on IPv4 only, so each new connection was about 2 s slower.
  - The configured connect timeout was not used.
  - The campaign details sheet rebuilt its request on every rebuild.
  - The first analysis after start waited silently for the model to load.
- **Checked and ruled out:**
  - infinite retries (LangGraph RetryPolicy is limited to 3 attempts on transient errors);
  - DB locks;
  - reload loops (in-flight GET de-duplication);
  - duplicate submissions (button guards);
  - the model being reloaded per request (it loads once, under a lock).

## 3. XLM-R verification (container)

- The startup log reads: `sentiment_engine=transformer_v2 model=sentiment_v2_xlmr_20261203 fallback=None`.
- Load log: `Sentiment v2 loaded: sentiment_v2_xlmr_20261203 in 4.9 s (checksums verified: True, T=1.206, threshold=0.50)`.
- It loads once, as a background preload at startup.
- `run_backend.bat` sets `SENTIMENT_V2_MODEL_DIR` to `%USERPROFILE%\Downloads\marketmind_data\models\sentiment_v2_xlmr_20261203` unless `.env` sets it.
- Analysis on 10 Arabic and English comments:
  - engine `transformer_v2`;
  - 9 analyzed, 1 uncertain;
  - negative 4, neutral 1, positive 4;
  - 3 recommendations from Agent 4.
- `/api/sentiment/status` contains no local paths.
- GloVe is used only when `SENTIMENT_ENGINE=glove_baseline` is set, or as a labelled fallback when the checkpoint is missing.

## 4. Fixes

**Backend:**
- `BudgetedLLM`: a per-campaign LLM budget (`LLM_CAMPAIGN_BUDGET_SECONDS`, default 90) with a circuit breaker after the first failure. It passes per-call timeouts and adds a 10 s connect timeout. Agent 4 explanations are limited to 60 s.
- Request timing log and the `X-Response-Time-ms` header.
- Per-stage timing logs, and `ms` in the workflow history.
- Sentiment `state`, `load_seconds` and `model_version` in the status.

**Flutter:**
- `127.0.0.1` default and a real connect timeout.
- A stable details request.
- A "Waiting for your approval → AI Content" card and message.
- A model-loading notice and a 300 s analysis timeout.
- Model version and state in Settings.

Tests: `tests/test_performance_safety.py` (6 tests).

## 5. Measured times (container)

| Run | Startup requests | Create | Approve (Agent 2) | Analyze (Agents 3+4) | Full flow |
|---|---|---|---|---|---|
| Cold (just started) | 86 ms | 48 ms | 85 ms | 5.1 s (waited for the model) | 5.7 s |
| Warm | 41 ms | 46 ms | 93 ms | 178 ms | 0.7 s |

- Server answering 1.9 s after launch.
- Model load: 4.9 to 5.7 s (checksums plus weights).
- Batch inference: about 13 ms per comment on 2 CPUs (measured earlier).
- A Windows PC will differ: the first start after a reboot can be slower because of disk caching.

## 6. Still to do on the PC
- `flutter pub get`, `flutter analyze`, `flutter test`, then `flutter run -d windows`.
- Run `run_backend.bat` and watch the console for the `stage=` and `-> … ms` lines.
- If Settings has a saved server URL of `http://localhost:8000`, change it to `http://127.0.0.1:8000`.
