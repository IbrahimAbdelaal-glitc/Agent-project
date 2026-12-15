@echo off
REM MarketMind AI backend launcher (Windows).
REM   run_backend.bat        -> http://127.0.0.1:8000  (this PC only)
REM   run_backend.bat lan    -> 0.0.0.0:8000 (phones on the same Wi-Fi; use AUTH_MODE=token)
REM Settings already in the environment or in .env win; nothing here is a secret.
setlocal
cd /d "%~dp0"
set "MODEL=%USERPROFILE%\Downloads\marketmind_data\models\sentiment_v2_xlmr_20261203"
if not defined SENTIMENT_V2_MODEL_DIR (
  findstr /b /c:"SENTIMENT_V2_MODEL_DIR=" .env >nul 2>&1 || (
    if exist "%MODEL%\model.safetensors" (set "SENTIMENT_V2_MODEL_DIR=%MODEL%") else (echo [warn] XLM-R checkpoint not found at %MODEL% - sentiment falls back to the GloVe baseline. See README 4.2.)
  )
)
if not defined SENTIMENT_PRELOAD set "SENTIMENT_PRELOAD=true"
if exist ".venv\Scripts\activate.bat" call ".venv\Scripts\activate.bat"
set "HOST=127.0.0.1"
if /I "%~1"=="lan" set "HOST=0.0.0.0"
echo Starting MarketMind backend on %HOST%:8000 (simulation mode unless .env says otherwise)
python -m uvicorn app.main:app --host %HOST% --port 8000
endlocal
