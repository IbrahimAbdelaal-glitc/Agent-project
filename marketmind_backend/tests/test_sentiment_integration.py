"""Sentiment integration safety tests (configuration, integrity, error hygiene) and, when the real
XLM-R checkpoint is installed, behaviour tests on Arabic/English examples.

Real-model tests run when SENTIMENT_V2_MODEL_DIR (or models/sentiment_v2) holds the trained checkpoint;
they check behaviour and schema, not accuracy (accuracy is in reports/sentiment_v2_xlmr_evaluation.md)."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest

pytest.importorskip("transformers")

from app.services.sentiment.service import SentimentUnavailableError  # noqa: E402
from app.services.sentiment.transformer_service import LABELS, TransformerSentimentService  # noqa: E402
from tests.test_sentiment_v2 import build_tiny_checkpoint  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
REAL_V2 = Path(os.getenv("SENTIMENT_V2_MODEL_DIR") or ROOT / "models" / "sentiment_v2")
HAS_REAL_V2 = (REAL_V2 / "model.safetensors").exists()


def _service(monkeypatch, model_dir: Path, **env) -> TransformerSentimentService:
    monkeypatch.setenv("SENTIMENT_V2_MODEL_DIR", str(model_dir))
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    from app.core.config import get_settings
    get_settings.cache_clear()
    return TransformerSentimentService(get_settings())


def _write_manifest(d: Path, tamper: str | None = None) -> None:
    man = {}
    for f in d.iterdir():
        if f.is_file():
            digest = hashlib.sha256(f.read_bytes()).hexdigest()
            man[f.name] = {"bytes": f.stat().st_size, "sha256": ("0" * 64 if f.name == tamper else digest)}
    (d / "FILES_SHA256.json").write_text(json.dumps(man))


# ------------------------------------------------------------ configuration

def test_dotenv_inline_comments_and_quotes(tmp_path, monkeypatch):
    from app.core.config import _load_dotenv
    env = tmp_path / ".env"
    env.write_text('A_ENGINE=transformer_v2         # comment here\nB_QUOTED="has # hash"\nC_PLAIN=x#y\n',
                   encoding="utf-8")
    for k in ("A_ENGINE", "B_QUOTED", "C_PLAIN"):
        monkeypatch.delenv(k, raising=False)
    _load_dotenv(env)
    assert os.environ["A_ENGINE"] == "transformer_v2"
    assert os.environ["B_QUOTED"] == "has # hash"
    assert os.environ["C_PLAIN"] == "x#y"          # '#' without preceding whitespace is part of the value


def test_invalid_engine_name_fails_fast(settings, monkeypatch):
    from app.core.config import get_settings
    from app.services.sentiment import service as svc_mod
    monkeypatch.setenv("SENTIMENT_ENGINE", "transformer_v3")
    get_settings.cache_clear(); svc_mod.reset_sentiment_service()
    with pytest.raises(ValueError, match="SENTIMENT_ENGINE"):
        svc_mod.get_sentiment_service()
    svc_mod.reset_sentiment_service()


# ------------------------------------------------------------ integrity + error hygiene

def test_checksum_manifest_ok_loads(settings, tmp_path, monkeypatch):
    d = build_tiny_checkpoint(tmp_path / "v2")
    _write_manifest(d)
    svc = _service(monkeypatch, d)
    assert svc.predict(["good product"])[0]["supported"] is True
    assert svc.status()["checksums_verified"] is True


def test_checksum_mismatch_refuses_to_load(settings, tmp_path, monkeypatch):
    d = build_tiny_checkpoint(tmp_path / "v2")
    _write_manifest(d, tamper="config.json")
    svc = _service(monkeypatch, d)
    with pytest.raises(SentimentUnavailableError, match="checksum mismatch for config.json"):
        svc.predict(["good"])
    assert svc.status()["loaded"] is False


def test_checksum_check_can_be_disabled(settings, tmp_path, monkeypatch):
    d = build_tiny_checkpoint(tmp_path / "v2")
    _write_manifest(d, tamper="config.json")
    svc = _service(monkeypatch, d, SENTIMENT_V2_VERIFY_CHECKSUMS="false")
    assert svc.predict(["good"])[0]["supported"] is True


def test_errors_and_status_never_expose_filesystem_paths(settings, tmp_path, monkeypatch):
    secret_dir = tmp_path / "very_private_location" / "model"
    svc = _service(monkeypatch, secret_dir)
    with pytest.raises(SentimentUnavailableError) as err:
        svc.predict(["good"])
    status = json.dumps(svc.status())
    for leaked in (str(tmp_path), "very_private_location"):
        assert leaked not in str(err.value) and leaked not in status


def test_api_sentiment_error_has_no_path(settings, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from app.core.config import get_settings
    from app.services.sentiment import service as svc_mod
    monkeypatch.setenv("SENTIMENT_V2_MODEL_DIR", str(tmp_path / "hidden_dir_xyz"))
    monkeypatch.setenv("SENTIMENT_ENGINE", "transformer_v2")
    get_settings.cache_clear(); svc_mod.reset_sentiment_service()
    from app.main import create_app
    with TestClient(create_app()) as client:
        r1 = client.get("/api/sentiment/status", headers={"X-User-Id": "tester"})
        r2 = client.post("/api/sentiment/analyze", json={"texts": ["good"]}, headers={"X-User-Id": "tester"})
    for r in (r1, r2):
        assert "hidden_dir_xyz" not in r.text and str(tmp_path) not in r.text
    svc_mod.reset_sentiment_service()


# ------------------------------------------------------------ real checkpoint behaviour

pytestmark_real = pytest.mark.skipif(not HAS_REAL_V2, reason="real XLM-R checkpoint not installed")


@pytest.fixture(scope="module")
def real_svc():
    if not HAS_REAL_V2:
        pytest.skip("real XLM-R checkpoint not installed")
    os.environ["SENTIMENT_V2_MODEL_DIR"] = str(REAL_V2)
    from app.core.config import get_settings
    get_settings.cache_clear()
    svc = TransformerSentimentService(get_settings())
    svc.predict(["warm up"])
    yield svc
    get_settings.cache_clear()


@pytestmark_real
def test_real_checkpoint_integrity_and_metadata(real_svc):
    st = real_svc.status()
    assert st["engine"] == "transformer_v2" and st["loaded"] and st["checksums_verified"]
    assert st["labels"] == LABELS and st["neutral_supported"] is True
    assert st["base_model"]["repo"] == "FacebookAI/xlm-roberta-base"
    assert st["test_metrics"]["macro_f1"] > 0 and set(st["test_by_language"]) == {"ar", "en"}
    assert "research prototype" in (st["status_note"] or "")


@pytestmark_real
@pytest.mark.parametrize("text,expected", [
    ("The product quality is excellent.", "positive"),
    ("Love it! Fast shipping and it works perfectly.", "positive"),
    ("The delivery was late and customer service was terrible.", "negative"),
    ("Terrible delivery, very slow and bad service", "negative"),
    ("المنتج ممتاز والخدمة كانت رائعة.", "positive"),
    ("تجربة رائعة، المنتج يستحق كل قرش وأنصح الجميع بشرائه.", "positive"),
    ("التوصيل اتأخر جدًا وخدمة العملاء سيئة.", "negative"),
    ("للأسف المنتج وصل تالفاً ولم يتم الرد على شكواي حتى الآن", "negative"),
])
def test_real_model_clear_cases(real_svc, text, expected):
    p = real_svc.predict([text])[0]
    assert p["label"] == expected and p["supported"] and p["confidence"] >= 0.5


@pytestmark_real
def test_real_model_neutral_questions(real_svc):
    preds = real_svc.predict(["ممكن أعرف تفاصيل أكتر عن المنتج؟", "هل يوجد توصيل للإسكندرية؟"])
    assert [p["label"] for p in preds] == ["neutral", "neutral"]


@pytestmark_real
def test_real_model_edge_inputs(real_svc):
    edge = ["", "   ", None, "😀😀😀", "Привет, как дела", "12345 !!!", "good " * 5000, "ممتاز " * 3000]
    preds = real_svc.predict(edge)
    assert [p["label"] for p in preds[:6]] == ["unsupported"] * 6
    assert all(p["supported"] is False and p["confidence"] is None for p in preds[:6])
    for p in preds[6:]:                      # very long inputs are truncated, never crash
        assert p["supported"] and p["label"] in LABELS and set(p["probabilities"]) == set(LABELS)
        assert abs(sum(p["probabilities"].values()) - 1) < 1e-3


@pytestmark_real
def test_real_model_uncertain_is_not_converted_to_a_label(real_svc):
    preds = real_svc.predict(["x" * 300, "Can you tell me more about the available features?", "ok"])
    unc = [p for p in preds if p["uncertain"]]
    assert unc, "expected at least one low-confidence prediction in this set"
    for p in unc:
        assert p["confidence"] < real_svc._threshold and p["reason"] == "below calibrated confidence threshold"
    a = real_svc.analyze(["x" * 300, "Perfect!", "زفت"])
    assert a["analyzed"] + a["uncertain"] + a["unsupported"] == a["total"] == 3
    assert sum(a["distribution"].values()) == a["analyzed"]           # uncertain rows are not counted


@pytestmark_real
def test_real_model_analyze_schema(real_svc):
    a = real_svc.analyze(["Great product", "منتج سيء جدا", "Do you ship to Alexandria?", ""])
    for k in ("engine", "total", "analyzed", "uncertain", "unsupported", "distribution", "percentages",
              "neutral_supported", "average_confidence", "low_confidence_count", "language_distribution",
              "confidence_threshold", "predictions", "summary"):
        assert k in a
    assert a["engine"] == "transformer_v2" and a["unsupported"] == 1
    assert set(a["language_distribution"]) <= {"en", "ar", "unsupported"}
