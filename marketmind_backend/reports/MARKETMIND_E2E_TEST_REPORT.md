# MarketMind AI: end-to-end test report

**Date:** 2026-12-15. **Scope:** Facebook Pages and Instagram Professional. X and LinkedIn were removed from scope by the project owner on 2026-12-15, so Scenarios C and D do not apply.

| Label | Meaning |
|---|---|
| **[C]** | Claude's Linux container, mocked platforms |
| **[PC-REAL]** | The user's Windows PC (backend + Flutter Windows app) against Meta's real APIs, accounts and data |

## Scenario A: simulation mode [C]

- **Evidence:** `reports/e2e_scenario_A_simulation_20261215.json`. HTTP API with token auth, mock LLM, and a **fake sentiment stand-in** (the XLM-R checkpoint is not in the container).
- **Reproduce:** `python3 <scratch>/scenario_a.py`. The script logic is in this report's evidence; the equivalent automated test is `tests/test_workflow_api.py::test_full_campaign_lifecycle`.

| Step | HTTP | ms | Result |
|---|---|---|---|
| Create campaign (Agent 1) | 201 | 65 | 4 posts, `generated_by=template`, `content_provenance=RULE_BASED`, Pending Approval |
| Approve all + simulate (Agent 2) | 200 | 71 | Status **Simulated**, `execution_provenance=SIMULATED`, no platform IDs |
| Import simulated metrics | 201 | 21 | `data_source=simulated` |
| Import simulated comments | 201 | 5 | `data_source=simulated` |
| Typed comment labelled "real" | **422** | — | "'real' comments are recorded only by Sync from a connected platform API" |
| Analyze (Agents 3 + 4) | 200 | 27 | Performance `SIMULATED`; comments `SIMULATED`; sentiment `REAL_LOCAL_MODEL` (here the fake engine) |
| Recommendations | — | — | R2, R4, R5 have `confidence=low` + "Based on SIMULATED data"; R7 medium; all `RULE_BASED`, impact `ESTIMATED` |
| Connections | — | — | facebook / instagram `not_connected`: **no fake connection is shown** |
| Dashboard | — | — | `data_labels=[simulated]`, provenance `SIMULATED`, execution mode `simulation` |

**Result: PASS.** Every simulated result is labelled.

## Scenario B: real Facebook and Instagram [PC-REAL]

**Evidence:** `reports/e2e_scenario_B_real_meta_evidence_20261215.json` (read-only extract of `data/marketmind.db`), plus the user's screenshots during the session.

| # | Step | Facebook (campaign 3) | Instagram (campaign 7) |
|---|---|---|---|
| 1 | Connect (OAuth, Login for Business config `1481390613505657`) | ✅ Page "MarketMind AI Demo" (`1563289893529525`); token stored encrypted (Fernet) | ✅ @aure.nzaaurenza, linked to the Page |
| 2 | Identity check with Meta ("Verify with platform") | ✅ 18:35 and again after Live mode at 21:03 | ✅ 20:02 |
| 3 | Campaign generated → approved by the user | ✅ 1 template post | ✅ 1 template post + an image URL added by the user |
| 4 | Publish **after explicit confirmation** | ✅ `1563289893529525_122100142443582924`, 3 s | ✅ `18058523783813310`, 16 s |
| 5 | Permalink read back from the API | ✅ facebook.com/…/posts/122100142443582924 | ✅ instagram.com/p/Dg-qcmUDlKm/ |
| 6 | Real comments fetched | ✅ 9 (5 + 4; dedup on re-sync) | ✅ 7 |
| 7 | Real metrics | ✅ reactions 1, comments 9, shares 0, unique viewers 1, views 1, clicks 0 | ✅ likes 1, comments 7, reach 0, views 0, shares 0 |
| 8 | XLM-R on the real comments | ✅ 8 confident + 1 uncertain | ✅ 7 confident |
| 9 | Evidence-based recommendations | ✅ R4 (negative 50%) + R7 (questions) | ✅ R4 (negative 42.9%) + R7 |
| 10 | Persistence + Flutter display | ✅ "Real platform data (API)" badge; unavailable KPIs show "Unavailable" | ✅ ER "Unavailable: denominator is 0" |

**Result: PASS**, with these honest limits:
- **Not an independent audience.** All comments came from the app admin's own accounts. While the app was in Development mode, posts were visible only to app roles, and adding a tester failed (Meta's search only finds the admin's friends).
- **The app is now Live (21:03),** so public comments are possible. None were collected yet.
- **Metrics are meaningless at this sample size:** FB reach 1 gives ER 1000%; IG reach 0 makes ER undefined.
- **Agent 1 used templates**; no real LLM was configured.

## Scenario E: failure and recovery

| Case | Where | Result |
|---|---|---|
| Instagram post without an image | **[PC-REAL]** | Refused before sending; 0 attempts |
| Instagram image with an invalid aspect ratio | **[PC-REAL]** | Meta error 36003/2207009 recorded; post `Failed`, **not** unknown; nothing published |
| Facebook Login with plain `scope` on a Login for Business app | **[PC-REAL]** | Meta "content isn't available"; fixed by supporting `config_id` |
| Meta dialog "Could not connect … to MarketMind" | **[PC-REAL]** | Meta-side error. After the app was attached to the business portfolio, a retry worked |
| Wrong metric names (e.g. `post_impressions`) | **[PC-REAL]** | Meta #100 reported per metric by the probe; the others still worked |
| Expired / revoked token | [C, mocked] | `validate` gives status `expired`/`revoked`; publish is refused (`test_validate_detects_expired_token`) |
| Rate limit (429 / Meta codes 4, 17, 32, 613) | [C, mocked] | `rate_limited` with retry_after (`test_rate_limit_and_disconnect`) |
| Network timeout / 5xx after sending | [C, mocked] | Outcome `unknown`; retry blocked; verify finds or clears it (`test_unknown_outcome_*`) |
| Duplicate publish | [C, PC-REAL] | `already_done`; 1 platform call |
| LLM failure | [C] | Circuit breaker + labelled template fallback (`test_performance_safety.py`) |
| Sentiment model unavailable | [C] | `model_unavailable`; no sentiment recommendations (`test_sentiment_unavailable_is_handled`) |
| Backend restart mid-workflow | [C] + PC | SQLite checkpointer resumes (`test_workflow_survives_restart`). On the PC the backend was restarted several times during setup; the connections, campaigns and analyses persisted |
| Network disconnection | **Not tested live** | Covered only by the mocked `network` / `outcome_unknown` paths |

## Scenario B-TikTok: real TikTok account [PC-REAL, 2026-12-16]

**TikTok runs in Sandbox mode; the account is private and all TikTok posts are Private (SELF_ONLY).**

| Step | Result |
|---|---|
| Connect (Login Kit Desktop, PKCE, sandbox target user) | Connected as @marketmind.ai0 |
| Campaign on TikTok → 4 template posts → image URL on 2 posts → approve | OK |
| Live publish while the account was public | **Refused by TikTok** (`unaudited_client_can_only_post_to_private_accounts`). Marked Failed with a clear message; nothing was posted |
| Account set to Private → retry with confirmation | **PUBLISH_COMPLETE** for both posts (about 7 s each), privacy SELF_ONLY; one successful request per post |
| Fetch real data | Post data, metrics and comments reported **unavailable** with the reason; no analytics snapshot stored |

Evidence: `e2e_scenario_B_tiktok_evidence_20261216.json`.

## Scenarios C and D (X, LinkedIn)

**Not applicable:** removed from scope by the project owner (2026-12-15). Their mocked tests and code were deleted together with the feature.
