# Agent project: MarketMind AI

MarketMind AI is a multi-agent marketing assistant. It has one LangGraph orchestrator and 4 agents:
- **Strategy & Content**
- **Campaign Execution**
- **Analytics & Audience**
- **Decision & Optimization**

It is built on a FastAPI backend with SQLite and a Flutter Windows dashboard. It plans a campaign, drafts posts for human approval, publishes approved posts to Facebook, Instagram or TikTok, and analyses comments with a fine-tuned Arabic/English sentiment model.

```
Agent-project/
  marketmind_backend/   Python backend: FastAPI, LangGraph agents, database, tests, reports
  AURENZA/              Flutter app (Windows desktop)
```

Run it in **simulation mode** on any Windows laptop. No social account or API key is needed.

## Honest status

| Part | Status |
|---|---|
| Sentiment analysis | **Real model:** fine-tuned XLM-RoBERTa base (Arabic + English, negative/neutral/positive). Held-out macro-F1 0.6735. Weak on questions, the neutral class and short Egyptian-dialect comments |
| Post captions, hashtags, CTA | **Template-based** by default (`LLM_MOCK_MODE=true`). An LLM provider is implemented but not active |
| Strategy, KPIs, recommendations | Rule-based and labelled `RULE_BASED`. Expected impact is labelled "Estimate (not measured)" |
| Facebook Page / Instagram Professional | Real publishing, comments and metrics through the Meta Graph API (Meta app Live, public posts) |
| TikTok | Real photo posting through the Content Posting API in **Sandbox mode**. The account is private and **every post is Private**, so TikTok gives no metrics or comments |
| Simulation | The default. Nothing is sent to any platform, and every simulated value is labelled SIMULATED |

Full details are in `marketmind_backend/reports/`; start with `MARKETMIND_FINAL_AUDIT_2026-12-16.md`.

## Requirements

| Item | Version | Notes |
|---|---|---|
| Windows | 10 or 11, 64-bit | The Flutter app runs as a Windows desktop app |
| Disk / RAM | about 6 GB free, 8 GB RAM | The sentiment model uses about 1.8 GB of RAM once loaded |
| [Python](https://www.python.org/downloads/windows/) | 3.12 or 3.13 (tested 3.13.7) | Tick **Add python.exe to PATH** |
| [Flutter SDK](https://docs.flutter.dev/get-started/install/windows/desktop) | Stable, Dart 3.12.2 or newer (tested Flutter 3.50.1 / Dart 3.14.0) | Check with `flutter --version` |
| [Visual Studio 2022](https://visualstudio.microsoft.com/downloads/) | Community is enough | Workload **Desktop development with C++** (not VS Code) |
| Windows Developer Mode | On | Settings → System → For developers. Flutter plugins need it |
| Git | Any | To clone this repository |

### Libraries

**Python** (`marketmind_backend/requirements.txt`, installed by pip):

| Package | Purpose |
|---|---|
| fastapi, uvicorn[standard], pydantic | API server |
| langgraph, langgraph-checkpoint-sqlite | Orchestrator and workflow checkpoints |
| httpx | Platform API calls |
| cryptography | Encrypts stored platform tokens (Fernet) |
| torch (CPU), transformers, tokenizers, sentencepiece | XLM-R sentiment model |
| numpy, pandas, scikit-learn, pyarrow | Analytics and data preparation |
| gensim | Old GloVe baseline sentiment model (optional) |
| pytest | Tests |

**Flutter** (`AURENZA/pubspec.yaml`, installed by `flutter pub get`):

| Package | Purpose |
|---|---|
| http | Calls the backend |
| fl_chart | Charts |
| shared_preferences | Local settings |
| url_launcher | Opens the platform sign-in pages |
| cupertino_icons, flutter_lints, flutter_test | Icons, lints, tests |

## 1. Get the code

```powershell
cd C:\
git clone https://github.com/IbrahimAbdelaal-glitc/Agent-project.git MarketMind
cd C:\MarketMind
```

Use a short path outside OneDrive if you can.

## 2. Backend

First-time setup (PowerShell):

```powershell
cd C:\MarketMind\marketmind_backend
py -3.13 -m venv .venv
.venv\Scripts\python -m pip install --upgrade pip
.venv\Scripts\python -m pip install torch --index-url https://download.pytorch.org/whl/cpu
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env
```

- Write `py -3.12` if that is your Python version.
- The PyTorch line installs the CPU build and must come before `requirements.txt`.

The `.env` defaults are safe and need no keys:

| Setting | Default | Meaning |
|---|---|---|
| `AUTH_MODE` | `dev` | No login on your own laptop |
| `SOCIAL_SIMULATION_MODE` | `true` | Nothing is sent to any platform |
| `LLM_MOCK_MODE` | `true` | Captions come from templates |
| `SENTIMENT_V2_MODEL_DIR` | `models/sentiment_v2` | Point it to the model folder (step 3) |

Start the backend (every time):

```powershell
cd C:\MarketMind\marketmind_backend
.\run_backend.bat
```

Keep the window open. Check it at http://127.0.0.1:8000/docs.

## 3. Sentiment model (not in the repository, 556 MB)

1. Get the folder `sentiment_v2_xlmr_20261203` from the project's Google Drive link (ask Ibrahim).
2. Put it at `C:\Users\<you>\Downloads\marketmind_data\models\sentiment_v2_xlmr_20261203\`.
3. Set the same path in `.env`:
   ```
   SENTIMENT_V2_MODEL_DIR=C:\Users\<you>\Downloads\marketmind_data\models\sentiment_v2_xlmr_20261203
   ```
4. Restart the backend. http://127.0.0.1:8000/api/sentiment/status should show `"loaded": true` and `"checksums_verified": true`.

Don't edit the model files: the backend checks their SHA-256 checksums. Without the model the app still runs, and sentiment is reported as unavailable.

## 4. Flutter app

```powershell
flutter doctor
cd C:\MarketMind\AURENZA
flutter pub get
flutter run -d windows
```

- `flutter doctor` needs green checks for **Flutter** and **Visual Studio - develop Windows apps**.
- The first build takes 3–10 minutes.
- The app expects the backend at `http://127.0.0.1:8000`.

## 5. Check it works (simulation)

1. **Campaigns → New campaign:** for example `Rain Jacket`, `Clothing`, `Egypt`, `Instagram`, `Sales`, budget `1500` → **Create**.
2. **AI Content:** approve the drafts, choose **Simulate publishing now**, then **Submit review**. The posts become **Simulated**, never "Published".
3. **Demo analytics data** (labelled simulated): `.venv\Scripts\python scripts\seed_demo.py`, then open "Demo - Rain Jacket Launch".

## 6. Tests

```powershell
cd C:\MarketMind\marketmind_backend
$env:SENTIMENT_V2_MODEL_DIR = "C:\Users\<you>\Downloads\marketmind_data\models\sentiment_v2_xlmr_20261203"
.venv\Scripts\python -m pytest -q
cd ..\AURENZA
flutter analyze
flutter test
```

Results recorded on 2026-12-16 (Windows 11):

| Check | Result |
|---|---|
| Backend tests | 173 passed, 2 skipped (the skips are the old GloVe baseline). Without the model folder: about 158 passed, 17 skipped |
| `flutter analyze` | 0 errors, 0 warnings, 21 info notes |
| `flutter test` | 10/10 passed |

## 7. Real platforms

Real publishing needs your **own** Meta and TikTok developer apps. Follow `marketmind_backend/reports/MARKETMIND_PLATFORM_SETUP_GUIDE.md`. Also set:
- `AUTH_MODE=token`
- `SOCIAL_SIMULATION_MODE=false`
- secrets entered with `python scripts\set_local_secrets.py` (never committed, never pasted into chat)

Every live post still needs approval and a confirmation click.

## Security

- `.env`, `data/` (the database with encrypted account tokens) and `.venv/` are git-ignored. **Never commit them.**
- Use `.env.example` as the template.

## Troubleshooting

| Problem | Fix |
|---|---|
| `py` / `python` not recognized | Reinstall Python with **Add to PATH**, then open a new window |
| "running scripts is disabled" | Use `.venv\Scripts\python ...` as above; you don't need to activate |
| Port 8000 busy | Another backend is running: close it |
| "Building with plugins requires symlink support" | Turn on Windows Developer Mode |
| "Unable to find suitable Visual Studio toolchain" | Install VS 2022 with **Desktop development with C++** |
| Sentiment unavailable | Check `SENTIMENT_V2_MODEL_DIR`, restart, open `/api/sentiment/status` |
