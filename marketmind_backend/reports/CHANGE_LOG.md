# MarketMind AI: change log

## 2026-12-15: Milestone 2, real platform integration layer (Claude)

**Backup of the state before this change:** `Desktop\AURENZA\_sync\audit_20261215\src_snapshot.tgz` (sha256 add5c1a8…967d). It holds the backend source and Flutter `lib/` and `test/`. Per-file copies of every overwritten PC file are in `_sync\audit_20261215\backup_before_m2\`.

### Backend

#### New files

| File | Purpose |
|---|---|
| `app/schemas/provenance.py` | Provenance vocabulary: REAL_PLATFORM_API, REAL_LLM, REAL_LOCAL_MODEL, USER_PROVIDED, SIMULATED, ESTIMATED, UNAVAILABLE, plus RULE_BASED for templates and rules |
| `app/core/crypto.py` | Fernet encryption of platform tokens at rest. There is no plain-text fallback |
| `app/services/social/providers/base.py` | Shared HTTP rules: reads are retried; writes are retried only on connect errors. A timeout or a 5xx after sending is `outcome_unknown`. Also rate-limit, expired-token and permission errors |
| `app/services/social/providers/meta.py` | Facebook Pages + Instagram (Facebook Login): OAuth, long-lived token, `/me/accounts`, publish, post, comments, insights (configurable metric names), `debug_token` |
| `app/services/social/providers/x.py` | X OAuth 2.0 PKCE, refresh, `/2/users/me`, `POST /2/tweets`, `public_metrics`. Replies are not fetched (paid) |
| `app/services/social/providers/linkedin.py` | LinkedIn OpenID + Share on LinkedIn (member posts). Reads are UNAVAILABLE |
| `app/services/social/connections.py` | OAuth start/callback with single-use `state` (CSRF), encrypted token store, status, validate, disconnect, Page selection, X token refresh |
| `tests/test_platform_integration.py` | 17 tests against mocked platform HTTP |

#### Database
- **Migration v3** (additive):
  - new tables `platform_connections` and `oauth_states`;
  - new columns `posts.permalink`, `posts.live_outcome_unknown_at`, `publish_attempts.outcome`, `comments.platform_comment_id` and `comments.fetched_at` (with a unique index), and `analytics.unavailable_json`, `raw_json` and `fetched_at`.

#### Defects fixed
- **D1:** an unknown live outcome no longer marks the post Failed. Live retries are blocked until `POST /api/posts/{id}/verify-live` finds the post on the platform or confirms it is absent.
- **D2:** `data_source=real` is refused for typed comments and metrics. Only platform Sync writes real data.
- **D3:** the Graph API version is now configurable, default `v26.0`.

#### Authenticity issues fixed
- **A1:** `provenance` fields on posts, analytics, audience and recommendations.
- **A3:** dashboard totals are no longer summed across sources. The headline uses one source; the others are listed separately.
- **Metrics the platform does not provide are UNAVAILABLE (null), not 0.** KPIs that need them are null.

#### Changed files
- **Agent 2:**
  - uses the connected account (the legacy `.env` token is a fallback);
  - Instagram requires a public https image;
  - outcome `unknown`;
  - `verify_live`.
- **Agent 3:** unavailable metrics and provenance labels.
- **Agent 4:** guards for null KPIs; provenance on recommendations.
- **API:**
  - `/api/connections` (status, start, callback, select-page, validate, delete)
  - `POST /api/campaigns/{id}/sync`
  - `POST /api/posts/{id}/verify-live`
  - `PATCH /api/posts/{id}` now takes `media_url`.
- **Config and `.env.example`:** Meta, X and LinkedIn placeholders, `TOKEN_ENCRYPTION_KEY`, `PUBLIC_BASE_URL`.
- **`requirements.txt`:** `cryptography>=42`.

#### Tests changed
- `tests/test_agents.py::test_live_not_implemented_platform_is_refused`: Instagram live publishing is now implemented, so the test asserts that it is refused **without a connection** (and that nothing is sent) instead of "not implemented". Same strictness.
- `tests/test_database.py`: the expected migrations are now [1, 2, 3].

#### Results
- **Claude's container:** 137 passed, 17 skipped (the skips are only the absent model and GloVe files).
- **Not run on the Windows PC yet.**

### Flutter

- **New:** `lib/widgets/platform_connections_card.dart`, in Settings. It connects, verifies and disconnects accounts, chooses the Page, and shows the redirect URIs.
- **Schedule:**
  - "Publish live on …" with a confirmation dialog showing the account, the exact text, the X cost warning and a "cannot be undone" note;
  - "Verify on platform" for unknown outcomes;
  - "Open post" (permalink);
  - "Live on platform" chip.
- **Analytics:** "Fetch real data" (Sync). Unavailable KPIs show as "Unavailable", never 0. The chart skips posts without data.
- **Dashboard:** reach can be Unavailable.
- **Data label chip:** "Real platform data (API)", "Manual data (you entered it)", "Simulated data (demo)".
- **Post model:** permalink, media URL, unknown-outcome flag, provenance.
- **D4:** TikTok and LinkedIn were removed from the campaign and content platform lists (the backend cannot create those campaigns yet).
- **`pubspec.yaml`:** `url_launcher: ^6.3.1`.

**Verification:** all 30 Dart files parse (tree-sitter, 0 errors). **Not compiled or run:** `flutter pub get`, `analyze`, `test` and `run` must run on the PC.

## 2026-12-15 (evening): Meta setup fixes and scope reduction (Claude)

### Changes made during the real Meta setup
Each change has a backup under `_sync\audit_20261215\backup_before_*`.

| Change | Why |
|---|---|
| `META_LOGIN_CONFIG_ID` support | Facebook Login for Business requires `config_id`; the plain `scope` dialog was refused |
| Facebook and Instagram connections store the 60-day token expiry | — |
| `scripts/set_local_secrets.py` | Writes the secrets into `.env` with hidden input |
| `POST /api/connections/{facebook,instagram}/probe-metrics/{post_id}` | Finds the insight metric names that are valid today |
| KPIs with a 0 denominator are UNAVAILABLE, not 0% | Instagram reported reach 0 |
| Flutter "Add image" (`media_url`) in AI Content | Instagram posts need an image |

### Scope reduction (user decision)
X and LinkedIn were **removed from scope**:
- Deleted: `providers/x.py` and `providers/linkedin.py` (archived in `_sync\audit_20261215\removed_x_linkedin\`), their settings in `config.py` and `.env.example`, and their connection flows.
- X campaigns are now rejected with an explicit message. The team's legacy database and strategy modules are unchanged; they still accept "X" internally, but the API never sends it.
- Flutter: the platform lists, the Settings card and the Schedule screen offer Facebook and Instagram only, and the X cost warning was removed.

### Tests changed for the new scope
| Test | Change |
|---|---|
| `test_agents.py` | X moved from the supported list to the unsupported list. The platform-limit test now uses Instagram's 2,200-character limit |
| `test_platform_integration.py` | The X and LinkedIn tests were removed (their code no longer exists). New `test_only_meta_platforms_are_listed`. The configuration test now uses `META_APP_ID` |

**Result in the container:** 138 passed, 17 skipped.

## 2026-12-15 (late): Milestones 7–8

- **`tests/conftest.py`:** the tests no longer read the project `.env`. This fixes 16 Windows failures caused by the developer's real settings leaking in. No test was removed or weakened.
- **New scripts:** `scripts/bench_sentiment.py` (read-only benchmark) and `scripts/set_local_secrets.py`.
- **Reports:** all 11 required reports written or updated, plus the evidence JSON files.

## 2026-12-15 (22:15): an unreadable saved token gave "Unexpected server error"

- **Cause:** after `set_local_secrets.py --force` the TOKEN_ENCRYPTION_KEY changed. Saved Meta tokens could no longer be decrypted, and Verify, publish and sync returned HTTP 500.
- **Fix (`connections.py`):**
  - The connection is now marked `expired` with the message "Reconnect it in Settings".
  - Page selection returns 409 `reconnect_required`.
- **New test:** `test_changed_encryption_key_asks_to_reconnect_instead_of_500`.
- **Container result:** 139 passed, 17 skipped.

## 2026-12-16: TikTok integration (photo posts)

**Backend**
- New `providers/tiktok.py`: Login Kit Desktop with PKCE, Content Posting API photo posts with status polling, video list/query, refresh and revoke.
- `connections.py` gains the `tiktok` provider and automatic token refresh. Migration v4 lets `platform_connections` accept `tiktok`.
- Config: `TIKTOK_*` settings. Enums, legacy strategy and Agent 1 now support TikTok, with a TikTok text limit of 4000.
- Agent 2 checks the photo URL before publishing.
- Sync stores no snapshot when nothing was measured.
- `set_local_secrets.py --tiktok`.

**Flutter**
- TikTok connection tile (photo prefix and privacy).
- TikTok in campaign and content platform lists; image hints.
- Live-publish wording; 3-minute publish timeout.
- A Failed (clearly refused) post can be retried. An unknown outcome still cannot.

**Website:** `tiktok_site/marketmind` (GitHub Pages: index, privacy, terms, media) for TikTok URL verification.

**Tests:** +16 TikTok tests (`tests/test_tiktok_integration.py`). Premises updated where TikTok was asserted unsupported. Container and PC: 157 passed, 17 skipped.

**Real run:** 2 private TikTok photo posts published (see PLATFORM_INTEGRATION_AUDIT §8).

## 2026-12-16 (01:20): final reports updated for three platforms
- **FINAL_ACCEPTANCE:** rewritten for Facebook, Instagram and TikTok, with a platform status table. TikTok is clearly marked **Sandbox, account private, all posts Private**.
- **PC results recorded:** 172 passed, 2 skipped (real model); Flutter analyze 0 errors/warnings; Flutter test 10/10.
- **TikTok notes added to:** traceability, data authenticity, platform audit, agents, sentiment, backend tests, Flutter tests, E2E, performance and the setup guide.
- **Backups:** `_sync/audit_20261215/backup_before_tiktok_reports/`.


## 2026-12-16 (01:40): final acceptance and consistency audit
- **Security fix:** `app/main.py` now keeps `httpx`/`httpcore` logging at WARNING, because Meta request web addresses (access tokens, App Secret) were printed to the console. New test `tests/test_log_secrets.py`.
- **Reports corrected:**
  - "AI caption" → template-generated;
  - Meta "60 days" → no expiry returned;
  - TikTok no longer listed as rejected;
  - scope, migration and test counts;
  - comment-origin wording;
  - the old FINAL_INTEGRATION_REPORT marked historical.
- **README** platforms row updated. The team setup guide wording is fixed (doc + Word file).
- **New:** `reports/MARKETMIND_FINAL_AUDIT_2026-12-16.md`.
- **Final PC results:** backend 173 passed, 2 skipped; Flutter analyze 0 errors/warnings (21 info); Flutter test 10/10.
- **Backups:** `_sync/audit_20261215/backup_before_final_audit/`.
