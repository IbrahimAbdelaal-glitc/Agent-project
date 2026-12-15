# MarketMind AI: platform integration audit

**Milestone 2, part 1 (assessment). 2026-12-15. Platforms in scope now: Facebook, Instagram (Meta app Live, public posts) and TikTok (Sandbox, private posts only; §8).**

Sources are official developer documentation, read on 2026-12-15 and listed per section. Two kinds of item are marked:
- **VERIFY IN PORTAL:** the docs were incomplete or unclear, so the value must be confirmed in the developer portal during setup.
- **Not implemented** or **Implemented**: describes MarketMind's code, not the platform.

## 0. Current MarketMind state

| Platform | Code today |
|---|---|
| Facebook Pages | `FacebookPagesAdapter`: POST `/{page-id}/feed` with a static Page token from `.env`. Graph version `v21.0`, expiring 2027-01-21. No OAuth, no reads. Never run against Meta |
| Instagram | Nothing (capability flag `live_publishing: False`) |
| X | Nothing |
| LinkedIn | Nothing. Agent 1 and the team strategy code reject LinkedIn |

## 1. Facebook Pages (Meta Graph API)

- **Version:** latest is v26.0 (released 2026-07-29, no expiry date set). v25.0 expires 2028-07-29. **Plan:** make the version configurable, default `v26.0`, and replace the hard-coded v21.0.
- **Developer account:** a Meta for Developers account (a Facebook account registered as a developer) → https://developers.facebook.com
- **App:** create an app and add the use case **"Manage everything on your Page"**.
  - It always includes `business_management`, `pages_show_list` and `public_profile`.
  - Further permissions are added from the use-case screen.
- **Permissions for posting a text post** (Pages API "Posts" doc): `pages_manage_posts`, `pages_read_engagement`, plus `pages_manage_engagement` / `pages_read_user_engagement`. **VERIFY IN PORTAL** the exact names shown in the use case (`pages_read_user_content` in older docs).
- **Token:** a Page access token, obtained through Facebook Login by a person who can do CREATE_CONTENT, MANAGE and MODERATE tasks on the Page. Read it from `/me/accounts` after login.
  - Long-lived user token: about 60 days.
  - A Page token derived from a long-lived user token has no expiry date, but stops working if the password changes, the app is removed or permissions are revoked. **Plan:** check it with `debug_token` on every connection-status call.
- **Access levels:** Standard Access is granted without App Review, but only for people who have a role on the app (admin, developer, tester). Advanced Access (needed for other people's Pages) requires App Review **and** Business Verification.
  - **For this project:** the user is an app admin managing their own Page, so Standard Access is enough. No App Review is needed for a university demo.
- **Publish:** POST `/{page-id}/feed` with `message`. Response `{"id": "<page_post_id>"}`. Permalink: `https://www.facebook.com/<page_post_id>`, or read the `permalink_url` field.
- **Comments:** GET `/{page-post-id}/comments?fields=id,message,created_time,from`, with cursor paging. The `from` field is returned only when it is requested.
- **Insights:** Meta deprecated `impressions` and the Page-fans metrics on 2025-11-15 and moved to `views`. Post-level metric names **must be verified in the Graph API Explorer** on the user's real post before coding; there is no fixed list in the docs we read.
  - **Plan:** `get_insights` requests a configurable metric list. Metrics that are missing or invalid are returned as `UNAVAILABLE`, never invented.
  - Reaction, comment and share counts come from post fields (`reactions.summary(total_count)`, `comments.summary(true)`, `shares`), which are not insights metrics.
- **Rate limits:** Business Use Case limits, reported in the `X-Business-Use-Case-Usage` header. **Plan:** parse the header, back off on error codes 4, 17, 32 and 613.
- **Production:** App Review plus Business Verification, a privacy policy URL, a data-deletion URL and an app icon. Not needed for the demo with the user's own Page.

Sources: Pages API "Posts", "Create an app (Manage everything on your Page)", "Comments and @mentions", Graph API "Access Levels", Graph API Versions page, Page Insights API updates blog (2025-08-15).

## 2. Instagram Professional (Business or Creator)

- **Personal Instagram accounts are NOT supported.** The docs say the API "cannot access Instagram consumer accounts".
- **There are two official paths:**

  | | Instagram API with **Facebook Login** | Instagram API with **Instagram Login** |
  |---|---|---|
  | Host | graph.facebook.com | graph.instagram.com |
  | Needs a Facebook Page linked to the IG account | Yes | No (per the overview; **VERIFY IN PORTAL**) |
  | Publishing permissions | `instagram_basic`, `instagram_content_publish`, `pages_read_engagement` | `instagram_business_basic`, `instagram_business_content_publish` |
  | Comments | `instagram_manage_comments` | `instagram_business_manage_comments` |
  | Insights | `instagram_manage_insights` | `instagram_business_manage_insights` (**VERIFY IN PORTAL**; not on the login page we read) |
  | Token | Page/user token from the Meta login | Long-lived Instagram user token, 60 days. Refresh via `graph.instagram.com/refresh_access_token` once the token is at least 24 h old |

- **Recommendation:** Facebook Login, the same Meta app and one sign-in for both Facebook and Instagram. This requires the IG Professional account to be linked to the user's Facebook Page. If it isn't linked, fall back to Instagram Login.
- **Publishing is media-only.** It is a 2-step container flow:
  1. POST `/{ig-id}/media` with `image_url` (and `caption`).
  2. POST `/{ig-id}/media_publish` with `creation_id`.
  - Optionally poll `/{container-id}?fields=status_code` (FINISHED / ERROR / EXPIRED / IN_PROGRESS / PUBLISHED) once a minute for at most 5 minutes.
  - **Images must be JPEG on a publicly reachable URL** when publishing. MarketMind runs on localhost and has no public media hosting, so **every Instagram post needs a public JPEG URL supplied by the user** (e.g. an image already on their website). This is a real product gap, not a code bug.
- **Limit:** 100 API-published posts per rolling 24 h (the docs also mention 50, inconsistently). Check it with GET `/{ig-id}/content_publishing_limit`.
- **Permalink:** read the `permalink` field of the media after publishing.

Sources: Instagram Platform "Content Publishing", "Instagram API with Facebook Login", "Business Login for Instagram".

## 3. X (Twitter)

- **Pricing (official, read 2026-12-15): pay-per-use. Credits are bought in advance in the Developer Console.**

  | Operation | Price |
  |---|---|
  | Create a post | $0.015 per request |
  | Create a post **containing a URL** | $0.200 per request |
  | Read posts | $0.005 per resource |
  | Owned reads (your own posts) | $0.001 per resource |
  | User lookup | $0.010 per resource |

  - **No free tier is mentioned.** Without credits, requests fail.
  - A spending limit per billing cycle can be set.
- **OAuth 2.0 Authorization Code with PKCE:**
  - Authorize: `https://x.com/i/oauth2/authorize`
  - Token: `https://api.x.com/2/oauth2/token`
  - The code must be exchanged within 30 s.
  - Access token lifetime: 2 h. A refresh token is issued only with the `offline.access` scope.
  - The callback URL must match exactly. **VERIFY IN PORTAL:** whether `http://127.0.0.1` is accepted.
- **Scopes needed:** `tweet.read`, `tweet.write`, `users.read`, `offline.access`.
- **Endpoints:**
  - `GET /2/users/me` (identity)
  - `POST /2/tweets` (publish; response `data.id`)
  - `GET /2/tweets/{id}?tweet.fields=public_metrics,created_at` (owned read)
  - Replies: search by `conversation_id`. This is a paid read; check the price before enabling.
- **Character limit:** 280 for standard accounts (already enforced in MarketMind).
- **Decision for the user:** X costs real money per call. Posts containing links cost $0.20 each.

Sources: docs.x.com "Pricing", "How billing works", "OAuth 2.0 Authorization Code Flow with PKCE".

## 4. LinkedIn

- **Self-serve products (no approval):**
  - **Sign In with LinkedIn using OpenID Connect** (`openid`, `profile`, `email`).
  - **Share on LinkedIn** (`w_member_social`: post, comment and like **as the signed-in member**).
- **Organization (company Page) posting** needs the **Community Management API**, which is restricted to **registered legal organizations, for commercial use**. It requires:
  - a verified business email;
  - the organization's legal name and address;
  - a website and privacy policy;
  - verification by a Page super admin;
  - a Development tier, then a Standard tier with a screen recording.
  - **Assessment:** a university student project is unlikely to qualify. **Plan:** implement member posting. Org posting stays BLOCKED_BY_EXTERNAL_SETUP and is not claimed.
- **Publish:** `POST https://api.linkedin.com/rest/posts`
  - Headers: `LinkedIn-Version: YYYYMM` (docs currently at `202611`) and `X-Restli-Protocol-Version: 2.0.0`.
  - Body: `author: urn:li:person:{id}` (the `sub` from OpenID userinfo), `commentary`, `visibility: PUBLIC`, `distribution.feedDistribution: MAIN_FEED`, `lifecycleState: PUBLISHED`.
  - The post ID comes back in the `x-restli-id` header.
- **Reading posts, comments and analytics back:** with only the self-serve products, reading member posts, comments or analytics is **not available** (`r_member_social` and member post analytics are not self-serve). MarketMind will report them as `UNAVAILABLE` for LinkedIn. **VERIFY IN PORTAL** at setup.
- **Tokens:** member access tokens last about 60 days. Refresh tokens are available only to approved partners (**VERIFY IN PORTAL**), so plan for re-login when a token expires.

Sources: Microsoft Learn "Getting Access to LinkedIn APIs", "Posts API", "Community Management App Review".

## 5. Capability matrix MarketMind will implement (only what the APIs allow)

| Operation | Facebook Page | Instagram Pro | X | LinkedIn (member) |
|---|---|---|---|---|
| OAuth connect / callback | Facebook Login | via the same Meta login (or Instagram Login) | OAuth 2.0 PKCE | OpenID Connect + w_member_social |
| Identity | `/me`, `/me/accounts` | `/{page}?fields=instagram_business_account`, `/{ig-id}?fields=username` | `/2/users/me` | `/v2/userinfo` |
| Publish text | yes | **no**: image required | yes (paid) | yes |
| Publish image | later | yes (public JPEG URL) | later | later |
| Get post / permalink | yes | yes (`permalink`) | yes (paid, owned read) | id only |
| Comments | yes | yes | replies via search (paid; off by default) | UNAVAILABLE |
| Insights | verified metrics only | `instagram_manage_insights` metrics | `public_metrics` | UNAVAILABLE |
| Token refresh / validate | `debug_token` | same, or IG refresh | refresh_token | re-login at expiry |

## 6. Implementation plan (Milestone 2, part 2)

1. **Provider-adapter interface (`app/services/social/providers/`).** It has the methods `authorization_url`, `exchange_code`, `get_authenticated_account`, `publish`, `get_post`, `get_comments`, `get_insights` and `validate_token`. Each adapter declares the capabilities it supports. Unsupported calls are refused explicitly, not faked.
2. **Token store:** new table `platform_connections`.
   - Tokens are encrypted at rest with a key from the environment (`TOKEN_ENCRYPTION_KEY`).
   - The API returns only status, account name, ID, scopes and expiry, never the token.
3. **OAuth routes:** `/api/connections/{platform}/start` and `/callback`, with a signed `state` (CSRF), PKCE for X, and a redirect to a local page that tells the user to return to the app.
4. **Fix D1:**
   - Add an `unknown` attempt status; the post is blocked from automatic re-send.
   - Add a "verify on platform" action that looks the post up before allowing a retry.
5. **Fix D2 and A1-A3:**
   - Add the `provenance` vocabulary.
   - API imports accept `manual` / `simulated` only.
   - `real` is written only by adapters.
   - Dashboard totals are grouped by provenance.
6. **Platform read sync:** a `/api/campaigns/{id}/sync` endpoint fetches comments and metrics for live-published posts with REAL_PLATFORM_API provenance. Agent 3 then uses them.
7. **Flutter:** a Connections card in Settings, a per-post live-publish dialog (preview + explicit confirmation), and provenance badges.
8. **`.env.example` placeholders** for every platform. Secrets are never written to the repo or shown in chat.

---

## 7. Outcome after the real setup (2026-12-15, evening)

**Scope decision by the project owner:** X and LinkedIn were **removed**. Their code is archived in `_sync/audit_20261215/removed_x_linkedin/`. Sections 3–4 above remain only as research.

### What the real Meta setup showed (differences from the docs read in part 1)

| Item | Real behaviour |
|---|---|
| Login | An app with the "Manage everything on your Page" use case uses **Facebook Login for Business**. The plain `scope` dialog was refused ("content isn't available"); a Login **configuration (`config_id`)** is required |
| Business portfolio | The `config_id` flow **forced a business portfolio** and a **dataset (pixel)**. Only Pages **inside the portfolio** are offered, so a new Page "MarketMind AI Demo" was created there. The user's original Page was untouched |
| Instagram | Instagram had to be added to the portfolio and linked to that Page (Page → Settings → Linked accounts) |
| Development mode | Posts were **visible only to app roles**. Adding a tester requires a developer account and only finds the admin's friends |
| Live mode | The app was **published to Live mode** with a privacy policy and data-deletion URL (Google Doc). The icon upload failed but is not required. Posts became public |
| Insights v26.0 | **FB:** `post_impressions*` and `post_engaged_users` are invalid (#100); `post_media_view`, `post_total_media_view_unique`, `post_clicks` and `post_reactions_by_type_total` work. **IG:** `impressions` unsupported since v22; `reach`, `views`, `likes`, `comments`, `shares`, `saved` and `total_interactions` work |
| Instagram images | A cover-photo thumbnail URL was rejected: "aspect ratio is not supported" (36003/2207009) |
| Token lifetime (observed, final audit 2026-12-16) | The Login for Business connection returned **no `expires_in`**, so the stored expiry is empty. The "about 60 days" figure in §1–2 is from the general docs and was **not observed** for this setup. Reconnecting while the app is Live needs a temporary switch to Development mode (Meta allows localhost redirects only there) |

### Verified capabilities [PC-REAL]

| Capability | Facebook Page | Instagram Pro |
|---|---|---|
| OAuth connect + encrypted storage | ✅ | ✅ (same login) |
| Identity check (`/{page}`, `debug_token`) | ✅ | ✅ |
| Publish | ✅ text | ✅ image + caption |
| Post ID + permalink | ✅ | ✅ |
| Comments (with IDs, dedupe) | ✅ 9 | ✅ 7 |
| Insights | ✅ (configured names) | ✅ (configured names) |
| Unknown-outcome verification | mocked only | mocked only |

## 8. TikTok integration (added 2026-12-16)

**Implementation**
- `providers/tiktok.py`:
  - Login Kit for **Desktop**: OAuth v2 with PKCE (hex SHA-256 challenge, encrypted verifier in `oauth_states`).
  - Content Posting API **photo posts** (`content/init` with `PULL_FROM_URL`, `DIRECT_POST`, privacy from `creator_info`).
  - Status polling (`status/fetch`, max 90 s).
  - Display API `video/list` and `video/query`.
- Tokens are encrypted. The 24 h access token is refreshed automatically with the refresh token. Disconnect revokes the token.
- Migration v4 rebuilds `platform_connections` so its CHECK constraint accepts `tiktok`. Existing Facebook/Instagram rows were preserved on the PC.

**Behaviour verified on the real platform [PC-REAL, 2026-12-16]**
| Check | Result |
|---|---|
| Connect (sandbox, target user @marketmind.ai0) | Connected; scopes `user.info.basic, video.list, video.publish`; refresh valid until 2027-06-13 |
| Publish to a public account (unaudited) | TikTok refused with `unaudited_client_can_only_post_to_private_accounts`; recorded as **failed** (not unknown), nothing posted |
| Publish after switching the account to Private | 2 posts **PUBLISH_COMPLETE** in about 7 s each, privacy SELF_ONLY; one request each, no duplicates |
| Public post id / permalink | None (TikTok gives none for private posts). The publish_id is stored as `publish:<id>` |
| Sync (metrics, comments) | Reported **unavailable** with the reason; **no analytics snapshot stored** (nothing shown as 0) |

Evidence: `reports/e2e_scenario_B_tiktok_evidence_20261216.json`.

**Limits (TikTok rules, not MarketMind bugs)**
- **Before TikTok's audit:** posts are private only, there are no metrics for private posts, and the account must be private.
- **Any time:** there is no comments API, so no TikTok sentiment.
- **What the audit changes:** public posting and real view/like/comment/share counts. That code path is covered by mocked tests only.

**Test coverage:** `tests/test_tiktok_integration.py`, 16 mocked tests:
- PKCE and encrypted tokens;
- photo URL rules;
- private and public posts;
- error mapping;
- unknown outcome while processing;
- token refresh and revoked refresh;
- disconnect and revoke;
- migration;
- retry after a clear refusal.
