# MarketMind AI: Flutter test report

**Date:** 2026-12-15. **Environment:** the user's Windows 11 PC with the Flutter SDK installed (version not captured). Claude's container has no Flutter SDK; there, the Dart files were only parse-checked with tree-sitter (30 files, 0 errors).

## Results

| Check | Result | Evidence |
|---|---|---|
| `flutter pub get` (adds `url_launcher`) | ✅ | Run by the user on 2026-12-15 before `flutter run` |
| `flutter analyze` | ✅ **0 errors, 0 warnings, 21 info** | `reports/flutter_analyze_20261215.txt` |
| `flutter test` | ✅ **10 / 10 passed** | `reports/flutter_test_20261215.txt` |
| `flutter run -d windows` | ✅ built and ran | Used for the whole real session (screenshots in chat) |

**The 21 info notes:**
- 17 are `material.dart` deprecation notices from the installed Flutter SDK.
- 4 are `use_null_aware_elements` style hints.
- None block anything.

**Test contents:**
- `test/api_client_test.dart` (3): GET completion (the deadlock fixed on 2026-12-04), concurrent GET dedupe, and the error envelope becoming an `ApiException`.
- `test/api_models_test.dart`: parses the real backend JSON.
- `test/widget_test.dart`: the app opens. With no backend in the test, every request returns 400 and the screens show error states without crashing.

## Screens used on Windows during the real session [PC-REAL]

| Screen | Exercised |
|---|---|
| **Settings** | Sign up and sign in (token auth); Platform connections: Connect, Reconnect, Verify with platform, status and expiry; sentiment model status "loaded" |
| **Campaigns** | Create (Facebook, Instagram and **TikTok**); detail with strategy, KPI targets, budget, calendar and posts |
| **AI Content** | Review, Approve, Edit caption, **Add image** (Instagram; TikTok with the JPG/WEBP hint), choose Schedule vs Simulate, Submit |
| **Schedule** | **Publish live** dialog (account + exact text + confirmation); refusal message (no image); Failed status; Published + "Live on platform" + **Open post** |
| **Analytics** | "Real platform data (API)" chip; **Fetch real data**; Run analysis; "Unavailable" KPIs with reasons; the chart skips posts without data |
| **Audience** | Real sentiment distribution, uncertain count, languages, questions, Agent 4 recommendations with evidence, model limitations |

**Not exercised on Windows in this session:**
- the Dashboard after the scope change;
- the Content Studio standalone generator;
- loading and empty states beyond what appeared naturally.

**Known UI issue:** the campaign detail card still says "execution (simulation)" in live mode (wording only).


## Update 2026-12-16: TikTok [PC]
- `flutter analyze`: **0 errors, 0 warnings, 21 infos** (unchanged). `flutter test`: **10/10 passed**. Logs: `flutter_analyze_tiktok_20261216.txt`, `flutter_test_tiktok_20261216.txt`.
- **Used for real:**
  - Settings: TikTok tile, Connect TikTok, photo prefix and privacy shown;
  - TikTok campaign creation;
  - Add image;
  - Schedule: "Publish live on TikTok…" dialog with the private-post wording;
  - refusal message (account not private);
  - retry of a Failed post;
  - "Published".
- **TikTok runs in Sandbox mode, and all TikTok posts are Private (SELF_ONLY).**


## Final audit run (2026-12-16) [PC]
- **Environment:** Flutter 3.50.1 (stable), Dart 3.14.0 (`flutter_version_final_20261216.txt`).
- **`flutter analyze`:** 0 errors, 0 warnings, 21 info. The command exits non-zero ("21 issues found") because infos count as issues (`flutter_analyze_final_20261216.txt`).
- **`flutter test`:** **10/10 passed** (`flutter_test_final_20261216.txt`).
