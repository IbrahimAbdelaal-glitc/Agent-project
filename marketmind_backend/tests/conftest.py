from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core import config as config_module  # noqa: E402

# Tests must be hermetic: never read the developer's marketmind_backend/.env (real AUTH_MODE, Meta IDs,
# SOCIAL_SIMULATION_MODE=false...). Each test sets the environment it needs. Found on 2026-12-15 when the
# suite ran on a PC with a real .env: 16 tests failed because the developer settings leaked in.
# The real-model tests still run when SENTIMENT_V2_MODEL_DIR is set in the shell environment.
_real_load_dotenv = config_module._load_dotenv
config_module._load_dotenv = (lambda path: None if Path(path).resolve() == (ROOT / ".env").resolve()
                              else _real_load_dotenv(path))   # other .env files (parser tests) still load

REAL_WEIGHTS = ROOT / "models" / "sentiment" / "sentiment_nn.pt"
REAL_GLOVE = ROOT / "models" / "glove-wiki-gigaword-100.kv"
HAS_REAL_MODEL = REAL_WEIGHTS.exists() and REAL_GLOVE.exists()


class FakeSentiment:
    """Deterministic keyword stand-in with the transformer_v2 output schema (3 classes + uncertain)."""
    engine = "fake_test_engine"

    def __init__(self, available: bool = True, confident: bool = True) -> None:
        self.available = available
        self.confident = confident

    def analyze(self, texts: list[str]) -> dict[str, Any]:
        from app.services.sentiment.service import SentimentUnavailableError
        if not self.available:
            raise SentimentUnavailableError("weights missing (test)")
        preds = []
        for t in texts:
            lang = "ar" if any("\u0600" <= ch <= "\u06ff" for ch in t) else "en"
            if not t.strip() or any("\u4e00" <= ch <= "\u9fff" for ch in t):
                preds.append({"text": t, "label": "unsupported", "language": None, "confidence": None,
                              "probabilities": None, "uncertain": False, "low_confidence": False, "supported": False})
                continue
            low = t.lower()
            label = ("negative" if any(w in low for w in ("bad", "terrible", "awful", "slow", "broken", "worst", "سيئ"))
                     else "neutral" if ("?" in t or "؟" in t) else "positive")
            conf = 0.95 if self.confident else 0.40
            preds.append({"text": t, "label": label, "language": lang, "confidence": conf,
                          "probabilities": {l: (conf if l == label else (1 - conf) / 2) for l in ("negative", "neutral", "positive")},
                          "uncertain": conf < 0.5, "low_confidence": conf < 0.5, "supported": True})
        sup = [p for p in preds if p["supported"]]
        conf_p = [p for p in sup if not p["uncertain"]]
        n = len(conf_p)
        dist = {l: sum(p["label"] == l for p in conf_p) for l in ("negative", "neutral", "positive")}
        langs: dict[str, int] = {}
        for p in preds:
            langs[p["language"] or "unsupported"] = langs.get(p["language"] or "unsupported", 0) + 1
        return {"engine": self.engine, "total": len(preds), "analyzed": n, "uncertain": len(sup) - n,
                "unsupported": len(preds) - len(sup), "distribution": dist,
                "percentages": {l: (round(v / n * 100, 1) if n else None) for l, v in dist.items()},
                "neutral_supported": True, "average_confidence": 0.9 if sup else None,
                "low_confidence_count": len(sup) - n, "language_distribution": langs,
                "predictions": preds, "summary": "fake"}

    def evaluation_report(self):
        return {"test_overall_3class": {"accuracy": 0.8, "macro_f1": 0.75}}

    def limitations(self, report=None):
        return ["fake model"]

    def status(self):
        return {"operational": self.available, "engine": self.engine}

    def predict(self, texts):
        return self.analyze(texts)["predictions"]


@pytest.fixture()
def settings(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "mm.db"))
    monkeypatch.setenv("CHECKPOINT_DB_PATH", str(tmp_path / "ckpt.db"))
    monkeypatch.setenv("LLM_MOCK_MODE", "true")
    monkeypatch.setenv("SOCIAL_SIMULATION_MODE", "true")
    monkeypatch.setenv("SCHEDULER_ENABLED", "false")
    monkeypatch.setenv("SENTIMENT_MIN_COMMENTS", "3")
    config_module.get_settings.cache_clear()
    yield config_module.get_settings()
    config_module.get_settings.cache_clear()


@pytest.fixture()
def service(settings):
    from app.orchestrator.service import MarketMindService
    svc = MarketMindService(settings, sentiment=FakeSentiment())
    yield svc
    svc.close()


@pytest.fixture()
def client(service):
    from fastapi.testclient import TestClient
    from app.main import create_app
    with TestClient(create_app(service)) as c:
        yield c


BRIEF = {
    "name": "Winter Launch", "product_name": "Rain Jacket", "product_type": "Clothing",
    "product_description": "Waterproof jacket for daily commutes", "country": "Egypt",
    "platform": "Instagram", "goal": "Sales", "budget": 1200, "duration_days": 28,
}


@pytest.fixture()
def brief():
    return dict(BRIEF)
