# MarketMind AI: platform setup guide

Status: **Facebook and Instagram were walked through with real accounts on 2026-12-15 (Meta app Live, public posts). TikTok was walked through on 2026-12-16 in Sandbox mode: the account is private and all TikTok posts are Private (see §4).** Actual differences found during setup are noted in `CONTINUATION_STATE.md` §7j: Login for Business requires a config_id and a business portfolio, the Page must be inside the portfolio, and Development mode makes posts visible only to app roles.

Portal screens change often. If a button name below differs, look for the closest match and note it in `CONTINUATION_STATE.md`.

## Rules for every platform

- **Secrets go only into `marketmind_backend\.env`** on your PC. Never paste an App Secret, Client Secret or token into chat, Flutter or Git.
- **The backend must run with real login** before you connect any account (`AUTH_MODE=token`). Then sign in from the app's Settings screen.
- **Keep `SOCIAL_SIMULATION_MODE=true`** until you deliberately run a real publishing test.
- **Every live post needs:**
  - your approval in AI Content;
  - "Publish live…" in Schedule;
  - the confirmation dialog.

## 0. One-time backend preparation (all platforms)

1. In `marketmind_backend\`, copy `.env.example` to `.env` if you have no `.env` yet.
2. In a terminal in `marketmind_backend\`, generate two values. Run each line separately and paste each result **into `.env` only**:
   ```
   .venv\Scripts\python -c "import secrets;print(secrets.token_urlsafe(48))"
   .venv\Scripts\python -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())"
   ```
   - The first output goes into `AUTH_SECRET_KEY=`.
   - The second output goes into `TOKEN_ENCRYPTION_KEY=`. Keep it: if you change it, you must reconnect every account.
3. In `.env`, set:
   - `AUTH_MODE=token`
   - `PUBLIC_BASE_URL=http://localhost:8000`
4. Install the new dependency: `.venv\Scripts\pip install "cryptography>=42"`
5. Restart the backend (`run_backend.bat`).
6. In the app, open Settings → Account → **Create account**, then sign in.

## 1. Facebook Page (Meta)

**What you need:**
- a Facebook account that is **admin of the Page**;
- a Meta for Developers account;
- one Meta app.

**Access needed for this project:** an app in **Development mode**, used by you as app admin, has **Standard Access** to your own Page. This needs no App Review.
- **App Review + Business Verification** are only needed for **other people's** Pages (Advanced Access).

**Steps:**

1. **Register as a developer.** Open https://developers.facebook.com, log in with the Facebook account that manages the Page, and complete "Get started" (accept the terms; verify your phone or email if asked).
2. **Create the app.**
   1. Go to **My Apps → Create App**.
   2. Name it `MarketMind AI Dev` and enter your contact email.
   3. Use case: **"Manage everything on your Page"**.
   4. Business portfolio: you can skip connecting one for now.
   5. Create the app.
3. **Add the Instagram use case** to the same app. Choose the Instagram use case that uses **Facebook Login** (content publishing, comments and insights for a Business/Creator account linked to a Page).
4. **Add permissions.** Open each use case → **Customize**, then add:
   - Pages: `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`, `pages_read_user_content`, `pages_manage_engagement`, `read_insights` (`business_management` is added automatically).
   - Instagram: `instagram_basic`, `instagram_content_publish`, `instagram_manage_comments`, `instagram_manage_insights`.
   - **If the dashboard shows a different name** for any of these, note it. MarketMind's list can be overridden with `META_OAUTH_SCOPES` in `.env`.
5. **Set the redirect URI.** In Facebook Login (for Business) **Settings → Valid OAuth Redirect URIs**, add exactly:
   `http://localhost:8000/api/connections/meta/callback`
   - Meta may require HTTPS here. If the field refuses the `http://localhost` address, stop and tell Claude: an HTTPS tunnel will be set up instead.
6. **Copy the app credentials.** In **App settings → Basic**, copy the **App ID** into `META_APP_ID=` and the **App Secret** into `META_APP_SECRET=` in `.env`.
   - The App ID is not secret; you may share it.
   - The App Secret is secret; never share it.
7. **Restart and connect.**
   1. Restart the backend.
   2. In the app: Settings → Connected Social Accounts → Facebook Page → **Connect Facebook + Instagram**.
   3. In the Facebook dialog, **select your Page and your Instagram account**, then allow the permissions.
   4. The browser shows "Facebook connected: Page '…' and Instagram @…".
8. **Verify.** Back in the app, press **Refresh**, then **Verify with platform**. It should show your Page name. This is the first real API check.
9. **Live test (only with your confirmation).**
   1. Set `SOCIAL_SIMULATION_MODE=false` and restart the backend.
   2. Create a small test campaign (platform Facebook) and approve **one** post.
   3. In Schedule, choose **Publish live on Facebook…**, then confirm.
   4. Check that the post opens via **Open post**.
10. **Insight metric names.** Meta replaced `impressions` with `views` in November 2025, so do not guess these names:
    1. Open https://developers.facebook.com/tools/explorer, select your app and Page token, and request `GET /{post-id}/insights?metric=<name>` on the test post.
    2. Put the names that work into `FACEBOOK_POST_INSIGHT_METRICS`, e.g. `reach=<name>,impressions=<name>,clicks=<name>`.
    3. Any metric not configured or not provided is shown as **Unavailable**, never as 0.
11. In Analytics, press **Fetch real data**. Real comments and metrics are stored as `REAL_PLATFORM_API`.

## 2. Instagram Professional (same Meta app)

**Requirements:**
- an Instagram **Business or Creator** account. Personal accounts are not supported by Meta's API.
- That account must be **linked to the Facebook Page** you connect. Link it in Meta Accounts Center or in the Page settings → Linked accounts.

The connection is created by the same **Connect Facebook + Instagram** button.

**Posting:** Instagram accepts **only image (or video) posts** through the API.
- Each Instagram post in MarketMind needs an **https:// URL of a JPEG image that is publicly reachable** (for example an image already on a website).
- Set it on the draft before approval (`PATCH /api/posts/{id}` with `media_url`; the Flutter field is planned for Milestone 4).

**Limit:** up to 100 API posts per rolling 24 hours (the docs also mention 50).

**Insight names:** verify them in Graph API Explorer as in step 1.10, then set `INSTAGRAM_MEDIA_INSIGHT_METRICS`.

## 3. X and LinkedIn: removed from scope (TikTok: section 4)

By the project owner's decision (2026-12-15), MarketMind supports **Facebook Pages and Instagram Professional only**. The X and LinkedIn integration code and settings were removed; the research on them stays in `MARKETMIND_PLATFORM_INTEGRATION_AUDIT.md`.

## Troubleshooting

| Message | Meaning |
|---|---|
| "Server not configured: set …" | Values are missing in `.env`, or the backend was not restarted |
| "This sign-in link expired or was already used" | Start again from Settings. Links last 10 minutes and work once |
| "Outcome unknown: … Verify on platform" | The platform did not answer after the post was sent. Do **not** publish again; use **Verify on platform** |
| "permission denied" | A permission was not granted in the dialog, or not added to the app. Reconnect and accept all the listed permissions |

---

## Reconnecting when the Meta app is Live (verified 2026-12-15)

Meta allows `http://localhost` redirects **only in Development mode**. In Live mode the dialog shows "Can't load URL".

**When to reconnect:**
- the Meta connection expired or was invalidated (Meta returned no fixed expiry for the current connection; **Verify with platform** shows its state);
- you ran `set_local_secrets.py --force`, which creates a new TOKEN_ENCRYPTION_KEY, so saved tokens can no longer be read;
- Verify reports an expired or unreadable token.

**Steps:**
1. In the Meta dashboard → **Publish**, unpublish the app (switch it to Development).
2. In MarketMind → Settings → **Reconnect** on Facebook Page, finish the dialog (Instagram is reconnected automatically), then click **Verify with platform**.
3. In the Meta dashboard → **Publish** → **Publish** (back to Live).

**Do not add a Website platform or `localhost` App Domain.** Meta blocks going Live with an unreachable Site URL ("Broken URL detected").

Reconnecting while the app stays Live would need a public HTTPS backend URL, for example a tunnel.

---

## 4. TikTok (added 2026-12-16; verified on the real sandbox)

**What you need**
- A TikTok account (here @marketmind.ai0).
- A GitHub account for the required website.

**Limits of an unaudited (sandbox) app:**
- Photo posts only.
- The account must be **Private**, and the posts are private (SELF_ONLY).
- No comments API.
- No metrics for private posts.
- Access token lasts 24 h (refreshed automatically); reconnect needed after about 180 days (refresh-token expiry shown in Settings).

**Steps**
1. **Website (GitHub Pages).** Repo `marketmind` (public) containing `index.html`, `privacy.html`, `terms.html` and a `media/` folder (files in `Desktop\AURENZA\tiktok_site\marketmind\`). Then Settings → Pages → branch `main`, `/ (root)`. Site: `https://ibrahimabdelaal-glitc.github.io/marketmind/`.
2. **Developer portal** (developers.tiktok.com): create an organization (MarketMind AI), then Connect an app.
3. **Verify URL properties → URL prefix** `https://ibrahimabdelaal-glitc.github.io/marketmind/`: download the `tiktok….txt` signature file, upload it to the repo root, wait for the Pages deployment, then Verify. The **sandbox has its own signature file**.
4. **Production / Sandbox → Create sandbox** "MarketMind Sandbox". Fill in:
   - icon, category, description;
   - Terms and Privacy URLs;
   - **Desktop** platform URL.
5. **Products:**
   - Login Kit: Desktop redirect URI `http://localhost:8000/api/connections/tiktok/callback`.
   - Content Posting API: Direct Post ON; Verify domains with the URL prefix.
6. **Scopes:** `user.info.basic` (automatic), `video.publish`, `video.list`. There is no separate "Display API" product anymore.
7. **Sandbox settings → Target users:** add the TikTok account. Then **Apply changes**.
8. **`.env`:**
   - `TIKTOK_CLIENT_KEY=<sandbox client key>`
   - `TIKTOK_MEDIA_URL_PREFIX=https://ibrahimabdelaal-glitc.github.io/marketmind/`
   - `TIKTOK_PRIVACY_LEVEL=SELF_ONLY`
   - Secret: `python scripts\set_local_secrets.py --tiktok` (paste **once**; a double paste gives `invalid_client`).
9. **TikTok app:** Settings and privacy → Privacy → **Private account ON**.
10. **MarketMind:** Settings → **Connect TikTok** → authorize.
11. **Posting:**
    - Create a TikTok campaign and add a JPG/WEBP image URL under the prefix.
    - Approve the post, then **Publish live on TikTok…**

**Errors seen during the real setup and their fixes**
| Error | Cause / fix |
|---|---|
| Portal: "This URL is not verified" | Verify the URL prefix (step 3) |
| Sandbox verify: "couldn't find your verification signature" | Upload the sandbox's own signature file and wait for the Pages deployment |
| Authorize page: "Something went wrong … scope" | A requested scope is not added in the sandbox; add it, or set `TIKTOK_SCOPES=user.info.basic,video.publish` |
| Callback: `invalid_client` | Client secret wrong (it had been pasted twice); re-run `set_local_secrets.py --tiktok` |
| Publish: "only lets unaudited apps post to PRIVATE accounts" | Make the TikTok account private, then retry (allowed for a clearly refused post) |
