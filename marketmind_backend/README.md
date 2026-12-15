# MarketMind AI: Backend (FastAPI + LangGraph)

AI marketing campaign management: **1 LangGraph orchestrator + 4 functional agents + shared SQLite
database/memory**, connected to the existing AURENZA Flutter app (`../AURENZA`).

```
Flutter (7 existing screens) ──HTTP/JSON──► FastAPI (app/api)
                                              │
                               MarketMindService (app/orchestrator/service.py)
                                              │
                 LangGraph CampaignWorkflow (app/orchestrator/graph.py), checkpointed in SQLite
   validate → Agent 1 strategy_content → persist_drafts → ⏸ human_review (interrupt)
            → Agent 2 execute → ⏸ await_data (interrupt) → Agent 3 analytics → Agent 4 decision → finalize
                                              │
                 MarketMindRepository = team DatabaseManager + additive migrations (app/db)
```

## 1. Agents and where the team's work lives

| Component | File | Reused team code |
|---|---|---|
| Orchestrator | `app/orchestrator/graph.py` | – |
| Agent 1 Strategy & Content | `app/agents/strategy_content.py`, `app/services/content_generation.py` | `app/legacy/marketing_strategy_agent.py` (unchanged); notebook prompt + templates |
| Agent 2 Campaign Execution | `app/agents/campaign_execution.py`, `app/services/social/adapters.py` | team DB guards (`mark_post_published`) |
| Agent 3 Analytics & Audience | `app/agents/analytics_audience.py`, `app/services/sentiment/` | `app/legacy/campaign_analytics.py` (exported verbatim from the KPI notebook); sentiment notebook pipeline |
| Agent 4 Decision & Optimization | `app/agents/decision_optimization.py` | – |
| Database & memory | `app/db/repository.py` | `app/db/database_manager.py` (unchanged; its 30 tests still pass) |

**Workflow safety:** the graph really pauses at `human_review` (LangGraph `interrupt()`). The state is
checkpointed in `data/workflow_checkpoints.db`, so a backend restart does not lose a pending approval.
Transient errors (`sqlite3.OperationalError`, timeouts) are retried up to 3 times; other errors end the run
as `failed` with the message stored in `workflow_runs` and `system_logs`.

## 2. Data contracts (mismatches resolved)

| Topic | Decision |
|---|---|
| Campaign status | API: Draft / Active / Paused / Completed. DB keeps its CHECK (Planning/Active/Completed): Draft↔Planning, Paused = Active + `is_paused=1`. |
| Post status | API: Draft, Pending Approval, Approved, Rejected, Scheduled, **Simulated**, Published, Failed. Approval is stored in the new `posts.approval_status`; *Published* only after a real platform confirmed the post. |
| Platforms | Facebook, Instagram and TikTok (updated 2026-12-16). Facebook and Instagram: live publishing on the Live Meta app, real comments and metrics. TikTok: Sandbox app, private photo posts only, no comments/metrics for private posts. X and LinkedIn: removed from scope, rejected with an explicit 422 message. `GET /api/system/status` lists capabilities. |
| IDs | Integers everywhere (DB keys); Flutter models use `int`. |
| KPIs | Engagement rate = (likes + comments + shares) / reach × 100. CTR = clicks / impressions × 100. Conversion = conversions / clicks × 100. The team DB's `calculate_engagement_rate()` actually computes CTR: new rows store true engagement in `engagement_rate` and CTR in `ctr`; legacy rows are ignored for engagement. |
| Data honesty | Every metric/comment has `data_source` = real / manual / simulated. When real or manual data exists, simulated rows are left out of the KPIs. Responses carry a `data_label`. |

## 3. Database migration (additive only)

`MarketMindRepository` applies versioned migrations recorded in `schema_migrations`. Migration 1 only runs
`ALTER TABLE … ADD COLUMN`, `CREATE TABLE IF NOT EXISTS` and `CREATE INDEX/TRIGGER IF NOT EXISTS`.
No table is dropped or rebuilt, and no existing row is rewritten (tested on the team's seeded demo DB).

* New columns: campaign brief/owner/workflow fields, post approval/caption/simulation fields, analytics
  likes/comments/shares/reach/conversions/ctr/data_source.
* New tables: `strategies`, `comments`, `recommendations`, `publish_attempts`, `workflow_runs`.
* Safety: trigger `trg_posts_require_approval` blocks moving a workflow post to Scheduled/Published unless it
  is Approved (legacy rows untouched); a partial UNIQUE index allows only one in-flight/successful publish
  attempt per post and mode.

## 4. Sentiment analysis

### 4.1 Production model: XLM-RoBERTa base, Arabic + English, 3 classes (`SENTIMENT_ENGINE=transformer_v2`)

| | |
|---|---|
| Model | `FacebookAI/xlm-roberta-base` (MIT) at a pinned revision, fine-tuned for negative / neutral / positive |
| Training data | 24,000 balanced rows (ar/en × 3 classes) from the cleaned **train** split of clapAI/MultiLingualSentiment (customer-facing domains), SemEval-2017 Task 4 and HARD (binary, capped) |
| Checkpoint | run `sentiment_v2_xlmr_20261203`: 13 files, 556 MB fp16 safetensors, SHA-256 in `FILES_SHA256.json` |
| Held-out test (151,019 rows) | **3-class macro-F1 0.6735** (Arabic 0.6776, English 0.6709); HARD binary macro-F1 0.9374 |
| Status | **Research prototype**: evaluated on held-out data only, not validated for production decisions |

* **Full evaluation:** `reports/sentiment_v2_xlmr_evaluation.md`. It covers per-class P/R/F1, confusion matrices, dataset and domain results, calibration, the comparison with the old baseline and the limitations.
* **Data report:** `reports/sentiment_v2_data_report.md`.
* **Main weaknesses:**
  * Neutral is the weakest class: test F1 0.56, and English neutral precision is 0.46.
  * Sarcasm and dialect slang are often misread.
  * Only the first 128 tokens of a comment are read.
* **Service** (`app/services/sentiment/transformer_service.py`):
  * Loads once (thread-safe).
  * **Verifies the SHA-256 checksums before loading** (`SENTIMENT_V2_VERIFY_CHECKSUMS=true`).
  * Uses the training `clean_text` and the same 128-token limit.
  * Applies the calibrated temperature (1.2055).
  * Predictions below the confidence threshold (0.5) are returned as **`uncertain`** and are **not counted** in the distribution.
  * Empty input, invalid input and other scripts are returned as `unsupported`.
  * Error messages never contain filesystem paths.
* **Agent 3** marks sentiment `valid_for_decisions` only with at least `SENTIMENT_MIN_COMMENTS` confident predictions and fewer than 50% uncertain. Agent 4 makes no sentiment-based recommendation otherwise.

### 4.2 Install the model

The checkpoint is **not** stored in this repository (556 MB). Copies:

* PC (outside OneDrive): `%USERPROFILE%\Downloads\marketmind_data\models\sentiment_v2_xlmr_20261203`
* Google Drive: `MyDrive/MarketMind/sentiment_v2_xlmr_20261203`

To install it elsewhere:
1. Copy the folder.
2. Point `SENTIMENT_V2_MODEL_DIR` at it, in `.env` or the environment. `run_backend.bat` does this automatically for the PC location above.
3. Check it: `GET /api/sentiment/status` should show `engine: transformer_v2`, `loaded: true` and `checksums_verified: true`.
4. Run the real-model tests: `set SENTIMENT_V2_MODEL_DIR=...` then `python -m pytest -q`. With the model present, nothing is skipped.

If the folder is missing, the service falls back to the GloVe baseline and reports why in `/api/sentiment/status` (`fallback_reason`). If a file fails its checksum, the model is **not** loaded, and sentiment is reported as unavailable instead of producing wrong labels.

### 4.3 Rollback to the team's original model

Set `SENTIMENT_ENGINE=glove_baseline` and restart. The old files are untouched: `models/sentiment/sentiment_nn.pt`, `sentiment_nn_original.pt` and `metrics*.json`. The GloVe vectors are needed once: `python scripts\prepare_glove.py`. The baseline is binary, English only and trained on IMDB movie reviews. On the same test rows it scores 3-class macro-F1 0.35 on English MLS and returns `unsupported` for most Arabic text.

### 4.4 Retraining

`ml/sentiment/` contains everything needed to retrain:
* `data_prep.py`, `train.py`, `candidates.py`, `compare_baseline.py`.
* `colab_train_sentiment_v2.ipynb`: self-contained, with pinned downloads, SHA checks and a data-fingerprint check.

The previous runs are documented in `CONTINUATION_STATE.md`.

### 4.5 History: the team's original GloVe model (baseline)

**Files inspected:** `nlp_project.ipynb` (implementation) and `IMDB_Dataset.csv` (dataset).

* **Model:** not pretrained or rule-based. It averages GloVe-100 word vectors (`glove-wiki-gigaword-100`),
  then applies a small PyTorch MLP (100→64→ReLU→1→Sigmoid). Preprocessing: lowercase, strip HTML, keep letters
  only, remove NLTK English stop words. Binary output: positive / negative. **No neutral class.**
* **Dataset:** CSV, 50,000 rows, columns `review`, `sentiment`; 25,000 positive and 25,000 negative; English
  only; no missing values; 418 duplicate reviews (no conflicting labels); 58% contain HTML `<br />`. Movie
  reviews, not marketing comments.
* **Relationship confirmed:** the notebook downloads this exact Kaggle dataset
  (`lakshmi25npathi/imdb-dataset-of-50k-movie-reviews`) and uses it for training (80%) and testing (20%,
  `random_state=42`).
* **Not operational as delivered:** the notebook trained in memory and **never saved the model**, so no weights
  existed. `scripts/train_sentiment.py` re-runs the same pipeline (the original dataset file is only read).
* The older `MarketMind_Sentiment_Deliverables.zip` (Arabic+English, 3 classes, 79.8%) has outputs only and
  **was not produced by this notebook**. It is not used.

**Evaluation (held-out 20% test split, 10,000 reviews; nothing was selected using it):**

| Profile | What it is | Test accuracy | Macro-F1 | Excl. 140 cross-split duplicates |
|---|---|---|---|---|
| `original` | exact notebook schedule (10 full-batch epochs), seeded | 65.8% | 0.658 | 65.9% |
| `extended` (**deployed**) | same model, features, data and split; mini-batch 256 + early stopping on 10% of *train* | **80.6%** | 0.806 | 80.6% |

The notebook reported 67.96% (no seed, so not reproducible exactly). In the original schedule the loss only
falls from 0.705 to 0.689, so the model is barely past chance level, and on marketing comments every
prediction scored about 0.51. That is why the extended profile is deployed. Both weight files ship:
`models/sentiment/sentiment_nn.pt` (extended) and `sentiment_nn_original.pt` (switch with
`SENTIMENT_MODEL_PATH`). Full metrics, including confusion matrices: `models/sentiment/metrics*.json`.

**Service** (`app/services/sentiment/service.py`): loads once (thread-safe); uses the notebook's exact
`clean_text` (tested against a verbatim copy); returns label, probability, confidence and a low-confidence flag;
non-English or empty texts are returned as `unsupported` instead of being scored from a zero vector; returns
the distribution and a summary. Agent 3 marks sentiment `valid_for_decisions` only with at least
`SENTIMENT_MIN_COMMENTS` analyzable comments and fewer than 50% low-confidence predictions. Agent 4 makes no
sentiment-based recommendation otherwise.

## 5. Setup and run (Windows, from `marketmind_backend\`)

```powershell
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements.txt
copy .env.example .env                      # optional: defaults are safe (simulation, mock LLM)
run_backend.bat                             # http://127.0.0.1:8000 ; "run_backend.bat lan" for phones on Wi-Fi
```

* `run_backend.bat` does three things:
  * activates `.venv`;
  * sets `SENTIMENT_V2_MODEL_DIR` to the installed checkpoint, if `.env` or the environment doesn't already set it;
  * preloads the model and starts uvicorn.
* The equivalent manual command: `uvicorn app.main:app --host 127.0.0.1 --port 8000`.
* API docs: http://127.0.0.1:8000/docs (use `127.0.0.1`: on Windows `localhost` tries IPv6 first, which adds about 2 s per connection)
* Optional demo data, labelled *simulated*: `python scripts\seed_demo.py`
* With `lan`, the server listens on `0.0.0.0`, so a phone on the same Wi-Fi can reach it. Allow port 8000 in Windows Firewall, and use token auth (`AUTH_MODE=token`) outside your own machine.

### What "loading" means in the workflow

* **Creating a campaign** runs Agent 1 and stops at **Waiting for approval**. This pause is by design: nothing runs until you approve the drafts in **AI Content**. It is not a hang.
* **First analysis after start:** this one may wait for the sentiment model to finish loading, about 5 s in our measurements; slower disks or CPUs take longer. The console prints `Sentiment v2 loaded: … in N s`. Later analyses take well under a second.
* **With a real LLM configured:** campaign creation is bounded by `LLM_CAMPAIGN_BUDGET_SECONDS`. After the first LLM failure, the remaining posts use templates, labelled `generated_by=template`.
* **Console log:** every request prints its duration (`POST /api/campaigns/1/analyze -> 200 in 178 ms`), and every workflow stage prints a line (`stage=analytics campaign=1 160 ms`). Responses carry an `X-Response-Time-ms` header.

## 6. Environment variables

All of them are listed in `.env.example`. Inline `# comments` are supported. The main ones:

* `AUTH_MODE`:
  * `dev`: the `X-User-Id` header identifies the user. This is **not authentication** and is refused when `APP_ENV=production`.
  * `token`: scrypt password hashes plus signed tokens. Needs `AUTH_SECRET_KEY` with at least 32 random characters.
* `LLM_MOCK_MODE`: default `true` (deterministic templates, no paid calls).
* `LLM_PROVIDER`: `openai_compatible` or `transformers_local`.
* `LLM_TIMEOUT_SECONDS` (per call; connect timeout 10 s) and `LLM_CAMPAIGN_BUDGET_SECONDS` (total per campaign, default 90).
* `SOCIAL_SIMULATION_MODE`: default `true`. Live publishing also needs `AUTH_MODE=token`, a connected account (Settings → Platform connections) and `confirm_live=true`.
* `SENTIMENT_ENGINE`: `transformer_v2` (default) or `glove_baseline` (rollback). Any other value stops startup.
* `SENTIMENT_V2_MODEL_DIR`, `SENTIMENT_V2_VERIFY_CHECKSUMS`, `SENTIMENT_PRELOAD`, `SENTIMENT_MIN_COMMENTS`.

Secrets live only in `.env` (git-ignored) or the environment, never in the code or in Flutter.

## 7. API

Every response has the shape `{"success", "data", "error": {"code", "message", "details"}}`.

How users are identified depends on `AUTH_MODE`:
* `token`: `POST /api/auth/register` and `/login` return a bearer token. Send it as `Authorization: Bearer <token>`. Logins are rate-limited.
* `dev`: the `X-User-Id` header isolates data per user, for local development only.

| Method | Path | Purpose |
|---|---|---|
| GET/POST | `/api/auth/config`, `/register`, `/login`, `/me` | authentication (token mode) |
| GET | `/api/health`, `/api/system/status` | health; LLM / social / sentiment / platform status |
| GET | `/api/dashboard/summary` | dashboard figures (with data labels) |
| POST | `/api/campaigns/create` | create a campaign and run the workflow up to the approval checkpoint |
| GET/PATCH/DELETE | `/api/campaigns/{id}` | details (strategy, posts, workflow) / status / delete |
| GET | `/api/campaigns/`, `/api/campaigns/{id}/strategy`, `/posts`, `/workflow` | lists, history |
| POST | `/api/campaigns/{id}/approve` | resume the workflow with approve/reject decisions (`publish_mode`: schedule or publish_now) |
| POST | `/api/campaigns/{id}/regenerate` | new content run (before execution only) |
| PATCH | `/api/posts/{id}` | edit caption (sends the post back to review) |
| GET | `/api/posts/` | posts (`?status=`, `?campaign_id=`) |
| POST | `/api/posts/schedule` | schedule approved posts |
| POST | `/api/social/publish` | simulate (default) or live publish (`mode=live` + `confirm_live=true`) |
| POST | `/api/social/dispatch-due` | simulate due scheduled posts |
| POST | `/api/content/generate` | standalone content (content studio) |
| POST | `/api/campaigns/{id}/metrics`, `/comments` | import performance data / comments with `data_source` |
| POST | `/api/campaigns/{id}/analyze` | run Agents 3 and 4 (resumes the workflow) |
| GET | `/api/analytics/{id}`, `/api/analytics/{id}/audience` | analytics report |
| GET | `/api/campaigns/{id}/recommendations` | recommendations + decision tracking |
| PATCH | `/api/recommendations/{id}` | accept (stores a KPI baseline) / dismiss |
| GET/POST | `/api/sentiment/status`, `/api/sentiment/analyze` | model info / ad-hoc analysis |

## 8. Tests

```powershell
python -m pytest -q                                      # 116 passed, 15 skipped without the XLM-R checkpoint
set SENTIMENT_V2_MODEL_DIR=%USERPROFILE%\Downloads\marketmind_data\models\sentiment_v2_xlmr_20261203
python -m pytest -q                                      # 131 passed with the real model (nothing skipped)
```

Last measured run: 2026-12-04, Linux, Python 3.13, torch 2.15 and transformers 5.25. The suite covers:
* The team's 30 database tests (unchanged), plus migrations, the approval trigger and per-user isolation.
* Agent 1 for every platform and goal; Agent 2's approval gate, idempotent simulation and live-publishing refusals.
* The KPI formulas.
* Agent 4's evidence, confidence and sentiment gates.
* Workflow interrupt, reject, regenerate, retry and restart-resume.
* Authentication: registration, login, rate limiting, token mode and dev-mode refusal in production.
* Sentiment:
  * engine selection and fallback, label order, temperature, uncertain and unsupported results;
  * checksum verification, no paths in errors and `.env` parsing;
  * the training pipeline;
  * candidate-model licensing.
* With the real model:
  * Arabic and English positive, negative and neutral examples, empty and very long inputs, low confidence;
  * **a full end-to-end campaign through the HTTP API** (`tests/test_e2e_real_model.py`): token auth, Agents 1–4, simulated execution, the real sentiment model, recommendations and the dashboard.

Tests use a temporary database, mock LLM and simulation mode. They never call paid APIs or social platforms.

## 9. Known limitations / future work

* **Live publishing** exists only for Facebook Pages and has **not been tested against the real Graph API**, because no credentials were available. Instagram and X are simulation only; TikTok and LinkedIn are unsupported.
* **Performance data** is imported (manual or simulated). Pulling it automatically from platform insights APIs is future work.
* **Sentiment v2 is a research prototype.** Test macro-F1 is 0.67, and neutral is weak. Sarcasm, dialect slang and very long comments are limitations. See `reports/sentiment_v2_xlmr_evaluation.md`.
* **The Flutter app has not been compiled in this environment**, because the Flutter SDK is not available. Its Dart files pass a syntax check, and its models were checked against real API responses (`test/api_models_test.dart`). Run `flutter pub get`, `flutter analyze` and `flutter test` locally.
* **KPI targets are default benchmarks**, labelled as such: engagement 5% (from the team's notebook threshold), CTR 1% and conversion 2% (generic).
