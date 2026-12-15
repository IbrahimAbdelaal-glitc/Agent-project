# MarketMind AI: final acceptance and consistency audit

**Date:** 2026-12-16, 01:00–01:40 Cairo time.

**How the audit was done:**
- Read all 11 reports, the backend README and the Flutter docs.
- Checked them against the code, the PC database (read-only), the evidence files, and test runs on the user's Windows PC.
- **No post was published or deleted, and no platform setting or account was changed during this audit.** No secret value was printed.

**Evidence labels:**
- **[PC]**: measured on the user's Windows 11 PC in this audit.
- **[DB]**: a read-only query of `data/marketmind.db` in this audit.
- **[CODE]**: read in the source.
- **[EARLIER]**: recorded on 2026-12-15/16 before this audit, with its evidence file named.
- **[UNVERIFIED]**: could not be checked here.

## 1. Verdict

| Question | Answer |
|---|---|
| **Ready for a university demonstration?** | **Yes, with the limitations in §6 stated openly and the manual actions in §7 done first** (above all the Meta App Secret). |
| **Ready for production?** | **No.** TikTok is unaudited (private only); there is no real LLM; there is no independent audience data. Sentiment has known weaknesses. It runs on localhost with dev tooling, so Meta reconnects need Development mode. Secrets sit in a OneDrive-synced folder, and secret rotation is unconfirmed. |

## 2. Verified platform status

| Platform | Mode | Post visibility | Publish | Read back | Evidence |
|---|---|---|---|---|---|
| Facebook Page "MarketMind AI Demo" | Meta app **Live** | **Public** | ✅ text posts (1 live post) | ✅ comments (11 stored), metrics (reactions, comments, shares, `post_total_media_view_unique`, `post_media_view`, `post_clicks`) | [DB] connection `connected`; posts `Published/live`; analytics `real` [EARLIER] e2e_scenario_B_real_meta_evidence_20261215.json |
| Instagram @aure.nzaaurenza | Same Meta app, **Live** | **Public** | ✅ image posts (1 live post) | ✅ comments (7 stored), metrics (likes, comments, reach, views, shares) | same |
| TikTok @marketmind.ai0 | **Sandbox app** (not audited by TikTok) | **Private only.** The account is private; `TIKTOK_PRIVACY_LEVEL=SELF_ONLY` [CODE + .env key name checked, value is not a secret] | ✅ 2 private photo posts | ❌ **Unavailable**: no public post id, the video list returns public posts only, and there is no comments API for this access | [DB] 2 posts `Published/live` with `publish:<id>` references and **0 analytics rows**; sync log reports "unavailable" [EARLIER] e2e_scenario_B_tiktok_evidence_20261216.json |

**Other checks:**
- **Public TikTok posting:** requires TikTok's Content Posting API audit, which was **not requested**. [CODE] TikTok's own refusal was observed: `unaudited_client_can_only_post_to_private_accounts` [DB publish_attempts].
- **Conversions:** **not fetched from any platform** [CODE: no conversions entry in any metric map]. [DB] all 7 real analytics rows list `conversions` in `unavailable_json`. The legacy NOT NULL column holds 0, but the API and Flutter read `unavailable_json` and show Unavailable.
- **Simulated vs real:**
  - [DB] analytics: real 7, simulated 1. Comments: real 18.
  - **No campaign mixes data sources** (query by campaign over analytics and comments).
  - Simulated publishing gives status `Simulated` and provenance `SIMULATED` [CODE + tests].
- **Tokens:**
  - **TikTok:** the access token lasts 24 h and refreshes automatically. The refresh token is valid until **2027-06-13** (the value TikTok returned) [DB].
  - **Meta:** the connection stored **no expiry**, because Meta returned none for the Login for Business token [DB]. The earlier "60 days" claim was **removed** as unverified. Reconnecting while the app is Live needs a temporary switch to Development mode (observed 2026-12-15).

## 3. Test results (actual, this audit)

| Command (user's PC, PowerShell) | Result | Log |
|---|---|---|
| `.venv\Scripts\python -m pytest -q -rs`, with `SENTIMENT_V2_MODEL_DIR` = the real XLM-R checkpoint, **before** the security fix | **172 passed, 2 skipped** (110 s) | `pytest_windows_final_20261216.txt` |
| Same, **after** the security fix (+1 test) | **173 passed, 2 skipped** (103 s) | `pytest_windows_final2_20261216.txt` |
| `flutter analyze` | **0 errors, 0 warnings, 21 info**. The command reports "21 issues found" with a non-zero exit, because infos count as issues | `flutter_analyze_final_20261216.txt` |
| `flutter test` | **10/10 passed** ("All tests passed!") | `flutter_test_final_20261216.txt` |
| Environment | Python 3.13.7, torch 2.15.0+cpu, transformers 5.26.0; Flutter 3.50.1 stable, Dart 3.14.0 | `env_versions_final_20261216.txt`, `flutter_version_final_20261216.txt` |

**Notes on the tests:**
- **Skipped (2):** `tests/test_sentiment.py:51` and `:70`, "model weights / GloVe not prepared". These are the old GloVe baseline, which is not installed. They are **not** the production XLM-R model: its 15 tests ran and passed, so no mock or fallback replaced it.
- **Also run in Claude's Linux container** (no model files): 158 passed, 17 skipped.
- **Not run:**
  - live platform calls (forbidden in this audit);
  - Flutter integration/UI tests (none exist beyond the 10 widget/unit tests);
  - a live unknown-outcome case (it cannot be triggered safely).

## 4. AI functionality: what is real

| Component | Status | Evidence |
|---|---|---|
| **Multilingual sentiment model** (fine-tuned XLM-RoBERTa base, ar/en, 3 classes, temperature 1.2055, threshold 0.5) | **Real, active, verified** | [PC] loaded with checksums (tests). Held-out test macro-F1 **0.6735** (ar 0.6776, en 0.6709), neutral F1 0.559, coverage 81.6% [EARLIER `reports/sentiment_v2_xlmr_20261203/metrics.json`, `model_card.json`]. 20.6 ms per comment, 1.76 GB [EARLIER `sentiment_bench_20261215.json`] |
| **Marketing content (captions, hashtags, CTA)** | **Template-based, not LLM** | `.env` has `LLM_MOCK_MODE=true` [PC]. **All 8 posts in the DB have `generated_by=template`** [DB]. The UI shows "Generated by: template" |
| **LLM integration** | **Implemented in code, not active, never verified with a real model** | `app/services/llm.py` (OpenAI-compatible and local transformers providers, budget + circuit breaker) [CODE]. 0 LLM outputs in the DB, and 0 recommendation explanations from an LLM [DB] |
| Strategy, audience segment, KPI targets | Rule-based (team code), labelled `RULE_BASED` / benchmark | [CODE] |
| Recommendations (Agent 4) | Deterministic rules R0–R8 over labelled evidence; impact marked "Estimate (not measured)" | [DB] 21 of 22 `RULE_BASED`; 1 older row without the field |

**Sentiment limitations** (documented in SENTIMENT_VALIDATION):
- **Neutral class:** English neutral precision is 0.46. Neutral exists only in some training domains.
- **Questions:** questions are often called negative. On real comments, "How much does it cost?" got negative at 0.90 and "بكام" negative at 0.56.
- **Egyptian dialect and very short comments:**
  - "جامد" 0.56, "وحش" 0.52 and "امتي؟" 0.50 sit at the threshold.
  - "ودي" was labelled negative at 0.78.
  - SemEval Arabic tweets reach only macro-F1 0.553.
- **The real comments are not an accuracy test:** 16 of the 18 were written by the admin during testing. Meta returned no author for the other 2 Facebook comments (fetched at 22:47 UTC), so who wrote them is **unverified**.

**Wording corrected:** "AI caption" was replaced by "template-generated caption" in the final acceptance report and in the team setup guide (doc + Word file).

## 5. Security audit

| Check | Result |
|---|---|
| `.env` excluded from Git | ✅ `marketmind_backend/.gitignore` has `.env`, `data/*.db`, `.venv/`. **There is no Git repository for the code** (no `.git` folder), so **Git history could not be checked**. The only GitHub repository (`IbrahimAbdelaal-glitc/marketmind`) holds the public website and TikTok's verification files, which are not secrets |
| Secrets in project files | Scanned 865 files, including inside zip/tgz/docx files. The check matched the **current** secret values (hashed in memory, never printed) and token patterns (Meta `EAA…`, TikTok `act.`/`rft.`, private keys, Bearer, `access_token=`). **Only hit:** `_sync/audit_20261215/backup_before_tiktok/.env.bak`, a backup I made of `.env` that holds 3 secrets. **No hits** in reports, code, docs, the setup guide, the database (tokens are Fernet-encrypted) or the zips |
| Secrets in logs (**bug, fixed**) | `httpx` logged every request web address at INFO in the backend console. Meta calls put the **page/user access token**, the **App Secret** in `client_secret=` during code exchange, and **`app-id\|app-secret`** for `debug_token` in the web address. So the App Secret appeared in the console on each connect or **Verify with platform**. Fix: `app/main.py` keeps `httpx`/`httpcore` at WARNING. A new test (`tests/test_log_secrets.py`) fails without the fix and passes with it. Console output is not saved to files, but anything copied or screenshotted from those windows should be treated as exposed |
| Error messages | [CODE] Provider errors carry the platform's error code/message and never the request web address. Network errors give only the exception type. Stored `publish_attempts.response_json` contains no token patterns [DB scan] |
| OAuth web addresses in the uvicorn access log | Low risk: the callback line shows the one-time `code` and `state`. Both are single-use and already consumed |
| **Meta App Secret rotation** | **NOT VERIFIABLE from the project.** The old value is not available to compare against. A working connection would prove nothing either way: Meta accepts whichever secret is current, so it works whether or not the secret was reset. **A local key reset is not a rotation.** → **Manual confirmation in Meta Developer Dashboard required** (App settings → Basic → App secret → Reset), then update `.env` with `scripts\set_local_secrets.py` and reconnect |
| Local keys (`TOKEN_ENCRYPTION_KEY`, `AUTH_SECRET_KEY`) | ✅ Regenerated at 21:58 on 2026-12-15. Verified indirectly: tokens stored before became unreadable, and old logins were rejected |
| Storage location | `.env` (and the `.env.bak` backup) sit in a **OneDrive-synced** Desktop folder, so the secrets are also in OneDrive's cloud |

## 6. Known limitations and risks

1. **TikTok:**
   - Sandbox only. The account must be private, and **every post is private (SELF_ONLY)**.
   - No metrics, link, comments or sentiment for TikTok.
   - Public posting needs TikTok's audit.
   - Photos only (JPG/WEBP from the verified GitHub Pages prefix); no video.
2. **No real LLM.** Captions are templates and their quality is basic (e.g. "Discover a! a." for product name "a").
3. **No verified independent audience:** 16 of the 18 real comments are the admin's own, and the authors of the other 2 are unknown (Meta returned no author). Reach is 0–1, so engagement rates (e.g. 1000% on Facebook) are not meaningful, and there is no small-sample warning yet.
4. **Sentiment errors on questions and dialect** can push Agent 4 recommendations up a priority level (FB negative share 37.5% → 50% from one mislabelled question).
5. **Unknown-outcome recovery** (timeouts after sending) is tested with mocks only.
6. **Meta reconnects need a switch to Development mode** while the app runs on localhost. Changing `TOKEN_ENCRYPTION_KEY` forces reconnecting every platform.
7. **Wording on the public site:** the website (GitHub Pages) and the TikTok app description say "AI marketing assistant" / "write post drafts with AI". In the current setup the drafts are templates. Reword if strict accuracy is required (§7).
8. **Gaps:**
   - a live publish is not logged as an Agent 2 step in `agent_memory`;
   - the campaign card says "simulation" in live mode;
   - the image of an approved post can't be changed.

## 7. Manual actions still required

| Priority | Action | Who |
|---|---|---|
| **High** | **Reset the Meta App Secret** in Meta Developer Dashboard → App settings → Basic → App secret → Reset. Then run `.venv\Scripts\python scripts\set_local_secrets.py` (Enter at the key prompts keeps the keys; paste the new secret once), restart the backend, and Reconnect Facebook (Development mode → Reconnect → Live) | Ibrahim |
| **High** | **Delete** `Desktop\AURENZA\_sync\audit_20261215\backup_before_tiktok\.env.bak` (it holds secrets). Never share the `_sync` folder | Ibrahim |
| **Medium** | Restart the backend so the log fix is active (done if restarted after 01:33) | Ibrahim |
| Medium | Keep `.env`, `data\` and `_sync\` out of any zip or repository sent to others | Ibrahim |
| Low | Optional: reword "write post drafts with AI" on the GitHub Pages site to "write post drafts (templates by default; an LLM can be configured)" | Ibrahim |

## 8. Verified facts vs unverified claims

| Verified in this audit | Verified earlier, evidence on file | Unverified / not verifiable here |
|---|---|---|
| Test results in §3 [PC] | Real FB/IG publish, comments and metrics (2026-12-15) | Meta App Secret rotation |
| DB state: sources, no mixing, conversions unavailable, generated_by=template, TikTok 0 analytics | TikTok private publish and refusal (2026-12-16) | Git history (no repository) |
| No secrets in reports, docs or code; one backup file with secrets | Sentiment held-out metrics (metrics.json, 2026-12-03 Colab run) | Any real LLM output quality |
| httpx log leak reproduced, fixed and tested | Sentiment runtime bench (2026-12-15) | TikTok public posting and metrics (need the audit) |
| Meta token has no stored expiry | Flutter screens used live (2026-12-15/16) | A live unknown-outcome case |

## 9. Files changed in this audit

**Backups are in** `_sync/audit_20261215/backup_before_final_audit/`.

| File | Change |
|---|---|
| `app/main.py` | `quiet_http_client_logs()`: `httpx`/`httpcore` logged at WARNING (security bug fix) |
| `tests/test_log_secrets.py` (new) | Fails if request web addresses with secrets reach the logs |
| `README.md` | Platforms row (was "Facebook, Instagram, X … TikTok rejected"); live-publishing prerequisites |
| `reports/MARKETMIND_FINAL_ACCEPTANCE_REPORT.md` | **Verdict:** TikTok is publish-only, nothing analysed. **"AI caption"** → template-generated. **Meta token:** "lasts 60 days" → no expiry returned. **Conversions** wording |
| `reports/MARKETMIND_REQUIREMENTS_TRACEABILITY.md` | **Scope:** now includes TikTok. **Counts:** container count, migrations 1-4, D4 platforms. **Secrets:** incident row updated; new "Secrets in logs" row |
| `reports/MARKETMIND_AI_AGENTS_VALIDATION.md` | "TikTok rejected" → supported since 2026-12-16; test name |
| `reports/MARKETMIND_PLATFORM_SETUP_GUIDE.md` | Meta "about 60 days" → no fixed expiry observed |
| `reports/MARKETMIND_PLATFORM_INTEGRATION_AUDIT.md` | §7: observed token lifetime row |
| `reports/MARKETMIND_BACKEND_TEST_REPORT.md`, `MARKETMIND_FLUTTER_TEST_REPORT.md`, `MARKETMIND_SENTIMENT_VALIDATION.md`, `MARKETMIND_DATA_AUTHENTICITY_AUDIT.md` | Final results / DB check appended |
| `reports/FINAL_INTEGRATION_REPORT.md` (2026-12-04) | Marked historical and superseded |
| `reports/CHANGE_LOG.md`, `CONTINUATION_STATE.md` | Audit entry |
| Team setup guide (Claude doc + `Desktop\AURENZA\MarketMind AI setup guide for the team.docx`) | "AI caption" → "template-generated caption" |
| New logs | `pytest_windows_final_20261216.txt`, `pytest_windows_final2_20261216.txt`, `flutter_analyze_final_20261216.txt`, `flutter_test_final_20261216.txt`, `flutter_version_final_20261216.txt`, `env_versions_final_20261216.txt` |

## 10. Unresolved issues

- **Meta App Secret rotation:** unconfirmed (manual action).
- **`.env.bak` with secrets:** still on disk; deleting it needs the user (this audit does not delete files).
- **Product gaps listed in §6:** none of them blocks the demo.
