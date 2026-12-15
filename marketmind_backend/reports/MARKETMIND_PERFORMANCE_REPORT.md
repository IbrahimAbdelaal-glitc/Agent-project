# MarketMind AI: performance report

**Date:** 2026-12-15. These are measured values only; nothing is projected.

| Label | Machine |
|---|---|
| [PC] | Windows 11 (10.0.26300), Intel64 Family 6 Model 186, Python 3.13.7, CPU only |
| [C] | Claude's Linux container |

## Sentiment model (XLM-R): `scripts/bench_sentiment.py` [PC]

Evidence: `reports/sentiment_bench_20261215.json`.

| Measure | Value |
|---|---|
| Model load (checksums verified) | **8.1 s** (8.3 s in the first run; 9.7 s on 2026-12-04) |
| First call including load | 9.0 s |
| Warm latency, single comment (n = 32) | median **20.6 ms**, p95 26.3 ms, max 27.6 ms |
| Warm batch of 32 comments | 256 ms (≈ 8 ms per comment) |
| Process memory | 200 MB before load → **1,763 MB** after load → 1,784 MB after inference |
| Reuse | One model instance per backend process (singleton + preload at startup) |

## API and workflow timings

| Step | Value | Source |
|---|---|---|
| Create campaign (Agent 1, templates) | 65 ms | [C] Scenario A |
| Approve + simulate (Agent 2) | 71 ms | [C] |
| Analyze (Agents 3 + 4, fake sentiment) | 27 ms | [C] |
| LangGraph stages | 1–46 ms each | [C] workflow history |
| Analysis with the real model, warm | 0.18 s | [C] 2026-12-04 measurement |
| **Real Facebook publish** (POST /feed + read permalink) | **3 s** | [PC] publish_attempts #1 |
| **Real Instagram publish** (container → status polling → media_publish → permalink) | **16 s** | [PC] publish_attempts #3 |
| **Real TikTok photo publish** (creator_info → content/init → status polling until PUBLISH_COMPLETE; Sandbox, private post) | **7 s** (both posts) | [PC] publish_attempts #6, #7 (2026-12-16) |
| TikTok refusal (account not private) | 2 s | [PC] publish_attempts #4, #5 |
| Full test suite with the real model | 90 s | [PC] |

## Reliability settings (verified in code and tests)

- **Timeouts:** platform HTTP 20 s (`SOCIAL_HTTP_TIMEOUT_SECONDS`); LLM 60 s per call plus a 90 s campaign budget and a circuit breaker; Instagram container wait at most 90 s.
- **Retries:**
  - Reads: at most 2 retries on network or 5xx errors.
  - Publishing: retried only on connect errors.
  - Workflow: LangGraph RetryPolicy, 3 attempts, transient errors only.
- **Pagination:** comments are paged up to 500 per post; `/me/accounts` up to 10 pages.
- **Rate limits:** handles 429 and Meta codes 4, 17, 32, 368, 613, 80001, 80002 and 80004.

## Not measured

- Backend cold start without the model.
- Flutter screen load times: they appeared instant in the session but were not timed.
- Behaviour under load / concurrency (single-user demo).

## Bottlenecks

None was confirmed in this phase, so no optimisation was made:
- The 8 s model load happens once at startup.
- Instagram's 16 s is mostly Meta's container processing.


**TikTok timing:**
- TikTok publishes photos asynchronously. MarketMind polls every 5 s, for at most 90 s (`TIKTOK_PUBLISH_WAIT_SECONDS`), and the app waits up to 3 minutes for a live publish.
- Rate limits handled: TikTok `rate_limit_exceeded` (HTTP 429), e.g. 6 init requests per minute per token.
- **TikTok runs in Sandbox mode, and all TikTok posts are Private (SELF_ONLY).**
