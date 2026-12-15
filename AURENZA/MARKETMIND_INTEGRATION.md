# AURENZA ↔ MarketMind backend integration

The existing design, navigation (sidebar + IndexedStack, 7 screens), theme and widgets are kept.
State management is still plain `StatefulWidget` + `setState`; no new framework was added.

## Run

1. Start the backend (`../marketmind_backend/README.md`).
2. `flutter pub get` (adds one dependency: `http`).
3. Run:

| Target | Command | Backend address used |
|---|---|---|
| Web | `flutter run -d chrome` | `http://localhost:8000` |
| Android emulator | `flutter run` | `http://10.0.2.2:8000` |
| Physical phone | `flutter run`, then **Settings → Backend connection** → `http://<your-PC-LAN-IP>:8000` | saved on the device |
| Production | `flutter build web --dart-define=API_BASE_URL=https://api.example.com` | the HTTPS URL |

## What changed and why

| File | Change |
|---|---|
| `pubspec.yaml` | + `http` (there was no HTTP client). |
| `lib/config/app_config.dart` (new) | Central base URL (saved value → `--dart-define` → platform default), user id, timeouts. |
| `lib/services/api_client.dart` (new) | One HTTP layer: timeouts, envelope parsing, network/HTTP/invalid-JSON errors, de-duplication of identical in-flight GETs. |
| `lib/services/api_service.dart` | The in-memory mock (unused by every screen) was replaced by typed backend calls; same `ApiService.instance` entry point. |
| `lib/services/data_events.dart` (new) | A `ValueNotifier`: when one screen changes data (approve, schedule…), the other screens kept alive by the IndexedStack reload. |
| `lib/models/*` | `CampaignModel` / `PostModel` match the backend schemas (int IDs, statuses incl. Simulated). Fields used by `CampaignCard` are kept. + `insights.dart`, `json_utils.dart`. |
| `lib/widgets/state_views.dart` (new) | Loading / error (with Retry) / empty cards, data-source chip, campaign picker. |
| `main.dart` | One line: `await AppConfig.load()`. |
| Dashboard | Real figures. "Followers" became "Pending Approval", because follower counts are not available from any connected source. Every figure shows its data source. |
| Campaigns | Backend list. The dialog asks for the product brief Agent 1 needs (product, type, description, country, goal). Status menu (Active/Paused/Completed), delete with confirmation, a details sheet with strategy, KPI targets, budget split and calendar. |
| AI Content | New **Review campaign content** section (approve / reject / edit each draft, then schedule or simulate). The existing studio calls Agent 1; "Save Draft" / "Schedule Post" (session-only placeholders) were removed. |
| Schedule | Real posts. Schedule / reschedule and "Simulate publish now". The fake "Mark Published" option was removed. |
| Analytics | Campaign picker, KPI cards (Reach, Engagement rate, CTR, Conversion rate), per-post chart through the existing `AnalyticsChart` widget, KPI-vs-target, team insights, "Add metrics" (manual/simulated), "Run analysis". |
| Audience Insights | Sentiment distribution: positive / neutral / negative from the Arabic + English XLM-R model. Uncertain predictions are listed separately and not counted. The language mix and the reason when sentiment is not used for decisions are shown. Also: recurring topics, complaint/praise terms, questions, posting-time comparison, Agent 4 recommendations with Accept/Dismiss, "Add comments". Demo interests were removed. |
| Settings | Backend address + Test connection; server mode, AI and sentiment status; social account rows now reflect the server configuration. |
| Android | `INTERNET` permission in the main manifest (release builds had none). `network_security_config`: release = HTTPS except emulator/loopback; debug = HTTP allowed (LAN testing). |
| iOS | `NSAllowsLocalNetworking` for the local dev backend. |
| `test/api_models_test.dart` (new) | Parses real responses captured from the backend (contract test). The fixture was regenerated on 2026-12-04 from the end-to-end run with the real XLM-R model (3 classes, `neutral_supported: true`). |

## Verification status

* Dart syntax of every file was checked with a Dart parser, and every JSON key the models read was checked
  against real backend responses.
* **Not compiled here:** the Flutter SDK and pub.dev were not reachable from the build environment. Please run
  `flutter pub get`, `flutter analyze` and `flutter test`, then `flutter run -d chrome` and Android.
* **iOS was not built or tested.**

## Verification status (2026-12-04)

* **Syntax:** all 24 `lib/` files and the test file parse without syntax errors (tree-sitter Dart grammar).
* **API contract:** 139 distinct JSON keys are read by the Dart code. 133 appear in the real API responses of the end-to-end run. The other 6 are expected:
  * `success`, `data`, `code` and `token` belong to the response envelope or the login response;
  * `reason` appears only when analytics is unavailable;
  * `explanation` is optional.
* **Not done here:** `flutter pub get`, `flutter analyze`, `flutter test` and `flutter run` have **not** been executed, because the Flutter SDK is not available in this environment. Run them locally:

```powershell
cd AURENZA
flutter pub get
flutter analyze
flutter test
flutter run -d windows      # or: -d chrome / an emulator; backend must be running (run_backend.bat)
```
