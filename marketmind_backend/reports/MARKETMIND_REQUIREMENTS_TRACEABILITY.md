# MarketMind AI: requirements traceability matrix

**Final version, 2026-12-15.** It supersedes the Milestone 1 version (that version is in `_sync/audit_20261215/backup_before_m2`).

**Scope:** Facebook Pages, Instagram Professional and TikTok (TikTok added 2026-12-16, see the addendum). **X and LinkedIn were removed by the project owner's decision**; they are not failures.

| Label | Meaning |
|---|---|
| [C] | Claude's container: 158 passed, 17 skipped after the 2026-12-16 audit fix (the skips need the model files). Earlier: 138/17 |
| [PC] | The user's Windows PC (see `MARKETMIND_BACKEND_TEST_REPORT.md` and `MARKETMIND_FLUTTER_TEST_REPORT.md`) |
| [PC-REAL] | Against the real Meta APIs (see `MARKETMIND_E2E_TEST_REPORT.md`) |

## A. Campaign lifecycle

| # | Requirement | Implementation | Evidence | Status | Missing work |
|---|---|---|---|---|---|
| 1 | Understand the business, audience, budget, platform and goal | CampaignBrief + team validation | [C] tests; [PC-REAL] campaigns 3 and 7 | IMPLEMENTED_AND_VERIFIED | Audience is rule-based (labelled) |
| 2 | Strategy | Team strategy code + positioning, KPIs, calendar | [C], [PC-REAL] | IMPLEMENTED_AND_VERIFIED | — |
| 3 | Platform content and variations | LLM or labelled templates | [PC-REAL] posts `generated_by=template` | PARTIALLY_IMPLEMENTED | **A real LLM was never configured or verified** |
| 4 | Review and approve | LangGraph interrupt + DB trigger | [C], [PC-REAL] (an unapproved/imageless IG post was refused, 0 attempts) | IMPLEMENTED_AND_VERIFIED | Changing the image on an approved post is not possible yet |
| 5a | Schedule | Agent 2 schedule | [C], [PC-REAL] | IMPLEMENTED_AND_VERIFIED | The scheduler loop only simulates (by design) |
| 5b | Publish for real | Meta providers + confirmation | [PC-REAL] FB `…_122100142443582924`, IG `18058523783813310` | IMPLEMENTED_AND_VERIFIED | Live publishing is not logged as an Agent 2 step in agent_memory |
| 6 | Real posts, comments, analytics | `/api/campaigns/{id}/sync` | [PC-REAL] 16 comments; FB/IG metrics | IMPLEMENTED_AND_VERIFIED | Only from the admin's accounts so far (no independent audience) |
| 7 | Sentiment and topics | XLM-R + keyword topics | [PC-REAL] on the real comments; held-out macro-F1 0.6735 | IMPLEMENTED_AND_VERIFIED (with known weaknesses) | Dialect, neutral class, questions (see the sentiment report) |
| 8 | Diagnose performance | Team KPIs + UNAVAILABLE handling | [PC-REAL] | IMPLEMENTED_AND_VERIFIED | Small-sample warning |
| 9 | Evidence-based recommendations | Rules R0–R8 with evidence | [PC-REAL] R4/R7 | IMPLEMENTED_AND_VERIFIED | — |
| 10 | Track impact | Baseline + measured-only | [C] | IMPLEMENTED_NOT_VERIFIED on real data | Needs data recorded after a decision |

## B. Architecture

| Requirement | Status | Evidence |
|---|---|---|
| One LangGraph orchestrator, 4 agents | IMPLEMENTED_AND_VERIFIED | Scenario A trace [C]; campaigns 3/7 `completed/finalize` [PC-REAL] |
| Shared DB and memory | IMPLEMENTED_AND_VERIFIED | Migrations 1-4 applied on the PC (v4 = TikTok); agent_memory handoffs |
| FastAPI | IMPLEMENTED_AND_VERIFIED | [C], [PC] |
| Flutter dashboard | IMPLEMENTED_AND_VERIFIED on Windows | The user ran every screen used in Scenario B (see the Flutter report) |
| Trace IDs and stage durations | PARTIALLY_IMPLEMENTED | thread_id + per-stage ms; no per-request trace ID |

## C. Data provenance

| Requirement | Status | Evidence |
|---|---|---|
| Labels REAL_PLATFORM_API / REAL_LLM / REAL_LOCAL_MODEL / USER_PROVIDED / SIMULATED / ESTIMATED / UNAVAILABLE (+ RULE_BASED) | IMPLEMENTED_AND_VERIFIED | API fields; [PC-REAL] badges "Real platform data (API)" |
| Simulated never mixed with real | IMPLEMENTED_AND_VERIFIED | Dashboard groups by source (test + [PC]) |
| "Real" only from platform APIs (D2) | IMPLEMENTED_AND_VERIFIED | 422 on typed data |
| Unavailable is never 0 | IMPLEMENTED_AND_VERIFIED | [PC-REAL] FB before the metric config; IG reach 0 |

## D. Platform integrations

| Platform | Status | Evidence |
|---|---|---|
| Facebook Pages | IMPLEMENTED_AND_VERIFIED [PC-REAL] | OAuth, identity, publish, permalink, comments, insights, Live mode |
| Instagram Professional | IMPLEMENTED_AND_VERIFIED [PC-REAL] | OAuth (same login), identity, image publish, permalink, comments, insights |
| X | REMOVED FROM SCOPE (owner decision) | Code archived in `_sync/audit_20261215/removed_x_linkedin` |
| LinkedIn | REMOVED FROM SCOPE (owner decision) | Same |

## E. Security and reliability

| Requirement | Status | Evidence |
|---|---|---|
| Token auth, user isolation | IMPLEMENTED_AND_VERIFIED | [C], [PC] (user `admin`) |
| OAuth CSRF (single-use state) | IMPLEMENTED_AND_VERIFIED | [C] tests; [PC-REAL] 3 states created, used once |
| Tokens encrypted, never returned | IMPLEMENTED_AND_VERIFIED | [PC] DB shows the `gAAAAA…` Fernet prefix; tests check API responses |
| Duplicate / unknown-outcome publishing (D1) | IMPLEMENTED_AND_VERIFIED [C, mocked] | Not triggered live |
| Secrets handling | **Incident, partly resolved** | On 2026-12-15 the real `.env` was pasted into chat. `TOKEN_ENCRYPTION_KEY` and `AUTH_SECRET_KEY` were regenerated at 21:58 (verified: old tokens became unreadable and old logins invalid). **Meta App Secret rotation is NOT verifiable from the project and needs manual confirmation in the Meta Developer Dashboard** (a local key reset is not a rotation). See `MARKETMIND_FINAL_AUDIT_2026-12-16.md` |
| Secrets in logs | FIXED 2026-12-16 | httpx logged full Meta request URLs (access token, and `app-id\|app-secret` for `debug_token`) to the backend console at INFO. Now limited to warnings; test `tests/test_log_secrets.py` |

## Defects from the Milestone 1 audit

| ID | Status |
|---|---|
| D1 unknown outcome | FIXED (tests) |
| D2 typed data labelled "real" | FIXED |
| D3 Graph API version | FIXED (v26.0) |
| D4 unsupported platforms in Flutter | FIXED (Facebook, Instagram, TikTok only) |
| New: live publish missing from agent_memory | OPEN |
| New: small-sample warning | OPEN |
| New: campaign card says "simulation" in live mode | OPEN |

---

## Addendum 2026-12-16: TikTok (added to scope by the project owner)

**TikTok runs in Sandbox mode; the account is private and all TikTok posts are Private (SELF_ONLY).** Facebook and Instagram run on the Live Meta app with public posts.

| Requirement | Status | Evidence |
|---|---|---|
| Connect a TikTok account through official OAuth, with encrypted tokens and PKCE | IMPLEMENTED_AND_VERIFIED | Real connect of @marketmind.ai0; `test_tiktok_connect_uses_pkce_and_encrypts_tokens` |
| Publish an approved, confirmed TikTok photo post | IMPLEMENTED_AND_VERIFIED (private posts) | 2 real private posts; `test_tiktok_private_photo_post_publishes_once_with_self_only` |
| Public TikTok posts | BLOCKED_BY_EXTERNAL_SETUP | Needs TikTok's Content Posting API audit; mocked test `test_tiktok_public_post_gets_real_counts` |
| TikTok metrics (views, likes, comments, shares) | PARTIALLY_IMPLEMENTED | Public posts only (mocked); private posts are UNAVAILABLE by TikTok's API, verified for real |
| TikTok comments + sentiment | NOT_IMPLEMENTED (no official API for this access) | Reported as unsupported in sync, verified for real |
| TikTok video upload | NOT_IMPLEMENTED | Photo posts only (user's choice) |
| Clear-refusal retry vs unknown-outcome block | IMPLEMENTED_AND_VERIFIED | Real refusal followed by a successful retry; `test_tiktok_still_processing_is_unknown_and_needs_manual_check` |
