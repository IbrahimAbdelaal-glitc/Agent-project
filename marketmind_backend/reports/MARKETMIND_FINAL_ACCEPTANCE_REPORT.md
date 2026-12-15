# MarketMind AI: final acceptance report

**Date:** 2026-12-16 (supersedes the 2026-12-15 version, which is kept in `_sync/audit_20261215/backup_before_tiktok_reports/`). **Checked and corrected by the final audit: see `MARKETMIND_FINAL_AUDIT_2026-12-16.md`.**

**Scope (project owner's decisions):**
- **Facebook Pages, Instagram Professional and TikTok.**
- X and LinkedIn were removed from scope on 2026-12-15.
- One LangGraph orchestrator, 4 agents, FastAPI, SQLite and the Flutter Windows dashboard.

## Verdict

**Accepted for a university demo, with the limitations listed below.**

MarketMind **publishes to real accounts on all three platforms through their official APIs**. It **reads back and analyses real comments and metrics from Facebook and Instagram**. TikTok returns no comments or metrics for the private sandbox posts, so nothing is analysed for TikTok. Every live post needs human approval and an explicit confirmation. Simulation mode is kept and clearly labelled. No fabricated real-looking data was found.

## Platform status at a glance

| Platform | Mode | Visibility of MarketMind's posts | What works for real | Verified |
|---|---|---|---|---|
| **Facebook Page** | Meta app **Live** | **Public** | Connect, verify, publish text posts, permalink, read comments, read metrics, sentiment, recommendations | PC-REAL, 2026-12-15 |
| **Instagram Professional** | Same Meta app (**Live**) | **Public** | Connect (with the Page), publish image posts, permalink, read comments, read metrics, sentiment | PC-REAL, 2026-12-15 |
| **TikTok** | **Sandbox app** ("MarketMind Sandbox", not audited by TikTok) | **Private only** (`SELF_ONLY`, visible only to the account owner). The TikTok account itself must be set to Private | Connect (Login Kit, PKCE), publish photo posts with a **template-generated** caption (no LLM active), status tracking, clear-refusal handling | PC-REAL, 2026-12-16 |

> **TikTok clarification:** the TikTok integration runs in **Sandbox mode**. TikTok only lets an unaudited app post to a **private account**, and **every TikTok post is set to Private (SELF_ONLY)**.
> - Private posts get no public link or post ID, so their metrics and comments are **Unavailable** (never shown as 0).
> - Public TikTok posting and real TikTok metrics need TikTok's Content Posting API audit, which has not been requested.

## Evidence summary

| Area | Result | Where tested | Report |
|---|---|---|---|
| Backend tests (final) | **173 passed, 2 skipped** with the real XLM-R model, after the log-security fix (the 2 skips need the old GloVe baseline) | **User's Windows PC**, final audit 2026-12-16 (`pytest_windows_final2_20261216.txt`) | BACKEND_TEST_REPORT |
| Backend tests | 158 passed, 17 skipped (no model files) | Claude's container | BACKEND_TEST_REPORT |
| Flutter | `flutter analyze`: **0 errors, 0 warnings** (21 style infos); `flutter test`: **10/10 passed** | User's Windows PC, 2026-12-16 | FLUTTER_TEST_REPORT |
| Scenario A (simulation) | PASS: every result labelled SIMULATED | Container | E2E_TEST_REPORT |
| Scenario B, Facebook + Instagram | PASS: connect → verify → approve → **confirmed publish** → permalink → real comments → real metrics → XLM-R → recommendations | **Real Meta APIs** | E2E_TEST_REPORT |
| Scenario B, TikTok (Sandbox, private) | PASS: connect → approve → TikTok refused while the account was public (recorded as a clear failure, nothing posted) → account set to Private → **2 private photo posts published, one request each** → sync reports metrics/comments **unavailable** | **Real TikTok API** | E2E_TEST_REPORT; PLATFORM_INTEGRATION_AUDIT §8 |
| Scenario E (failures) | **Real:** missing image, bad aspect ratio, Login-for-Business errors, Meta Live-mode localhost redirect, changed encryption key (500 fixed), TikTok scope / client-secret / private-account errors. **Mocked:** expiry, revoke, rate limit, unknown outcome, LLM down, model unavailable, restart | PC-REAL + container | E2E_TEST_REPORT |
| Sentiment | Held-out macro-F1 **0.6735** (ar 0.678, en 0.671); neutral F1 0.559; 18.4% uncertain at threshold 0.5; **20.6 ms/comment**, 8.1 s load, 1.76 GB | Colab metrics + PC bench | SENTIMENT_VALIDATION |
| Agents | All 4 verified on real data (Facebook/Instagram); Agent 1 template-only; Agents 3–4 receive no TikTok data while posts are private | PC-REAL + container | AI_AGENTS_VALIDATION |
| Provenance | All labels implemented; "real" only from APIs; unavailable never shown as 0 (also checked on TikTok) | PC-REAL + container | DATA_AUTHENTICITY_AUDIT |

## Real platform IDs (reproducible evidence)

| Platform | Item |
|---|---|
| Facebook | Page `1563289893529525` "MarketMind AI Demo"; post `1563289893529525_122100142443582924` (public) |
| Instagram | @aure.nzaaurenza; media `18058523783813310` (https://www.instagram.com/p/Dg-qcmUDlKm/, public) |
| Meta app | `2112077372824498` (**Live**); Login for Business configuration `1481390613505657` |
| TikTok | @marketmind.ai0 (**private account**); app "MarketMind AI", **sandbox "MarketMind Sandbox"**; publish IDs `p_pub_url~v2.7719663938463680533` and `p_pub_url~v2.7719664334137526324` (**private posts**, so there is no public ID or link) |
| TikTok website | https://ibrahimabdelaal-glitc.github.io/marketmind/ (URL prefix verified in the TikTok portal; hosts the privacy policy, terms and post photos) |

## Limitations (must be stated in the demo)

1. **TikTok is Sandbox-only, and all TikTok posts are Private.**
   - The account must stay private.
   - There are no TikTok metrics or link for private posts.
   - TikTok has no comments API for this access, so there is no TikTok sentiment.
   - Posts are photos only (JPG/WEBP from the verified site); video upload is not implemented.
   - A reconnect is needed after about 180 days. The 24 h access token renews automatically.
2. **No real LLM was used.** Content came from labelled templates (`LLM_MOCK_MODE=true`), and caption quality is basic.
3. **No verified independent audience yet.** 16 of the 18 real comments came from the admin's own accounts; Meta returned no author for the other 2, and reach is 0–1, so engagement rates are not meaningful (FB 1000%, IG undefined). Facebook/Instagram are Live, so public comments are possible.
4. **Sentiment weaknesses:**
   - neutral class and questions (e.g. "How much does it cost?" → negative 0.90);
   - Egyptian-dialect one-word comments near the threshold.
   - It is a research prototype.
5. **Conversions are not retrieved from any platform API** in MarketMind (not in the Facebook, Instagram or TikTok metric maps), so for real data the conversion rate is always **Unavailable**. Only user-typed (`USER_PROVIDED`) or simulated rows can contain conversions, and they are labelled as such.
6. **Unknown-outcome recovery** (timeouts after sending, and TikTok still processing) is tested with mocks only; it never occurred live.
7. **Reconnecting:**
   - **Meta:** Meta returned **no expiry date** for the current connection (stored expiry is empty), so no fixed lifetime is claimed. Meta can still invalidate it (password change, permission removal, App Secret reset); **Verify with platform** shows the real state. While the Meta app is Live, reconnecting needs a temporary switch to Development mode, because Meta allows localhost redirects only in Development.
   - **TikTok:** the sandbox allows localhost, so no switch is needed.

## Open items

| Priority | Item |
|---|---|
| High | **Reset the Meta App Secret** in Meta Developer Dashboard: it was pasted into chat on 2026-12-15 and printed in the backend console by the (now fixed) request logging. Rotation cannot be verified from the project |
| High | Delete `_sync/audit_20261215/backup_before_tiktok/.env.bak` (holds secrets) |
| Medium | TikTok Content Posting API audit (needed for public posts and metrics): review text + demo video |
| Medium | Small-sample warning for KPIs (e.g. reach < 100) |
| Medium | Treat questions as neutral before sentiment |
| Medium | Log live publishing as an Agent 2 step in agent_memory |
| Medium | Allow changing the image of an approved but unpublished post (with re-approval) |
| Low | Show TikTok's publish ID / "private post" note in the Flutter post card |
| Low | Campaign card wording "execution (simulation)" in live mode |
| Low | Per-request trace IDs |
| Low | Consider Meta's "Unified login" (Meta marks Facebook-login Instagram setup as legacy) |
| Low | Configure a real LLM and verify Agent 1 with it |

## Report index (`marketmind_backend/reports/`)

1. MARKETMIND_REQUIREMENTS_TRACEABILITY.md (TikTok addendum)
2. MARKETMIND_DATA_AUTHENTICITY_AUDIT.md
3. MARKETMIND_PLATFORM_INTEGRATION_AUDIT.md (§8 TikTok)
4. MARKETMIND_AI_AGENTS_VALIDATION.md
5. MARKETMIND_SENTIMENT_VALIDATION.md
6. MARKETMIND_BACKEND_TEST_REPORT.md
7. MARKETMIND_FLUTTER_TEST_REPORT.md
8. MARKETMIND_E2E_TEST_REPORT.md (Scenario B-TikTok)
9. MARKETMIND_PERFORMANCE_REPORT.md
10. MARKETMIND_FINAL_ACCEPTANCE_REPORT.md
11. MARKETMIND_PLATFORM_SETUP_GUIDE.md (§4 TikTok)

**Supporting files:**
- CHANGE_LOG.md
- e2e_scenario_A_simulation_20261215.json
- e2e_scenario_B_real_meta_evidence_20261215.json
- **e2e_scenario_B_tiktok_evidence_20261216.json**
- sentiment_bench_20261215.json
- pytest_windows_20261215.txt (+ run1_env_leak)
- **pytest_windows_tiktok_20261216.txt**
- flutter_analyze/test_20261215.txt
- **flutter_analyze_tiktok_20261216.txt**
- **flutter_test_tiktok_20261216.txt**
