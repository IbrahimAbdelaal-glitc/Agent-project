"""TransformerSentimentService tests.

Mechanics (loading, batching, calibration, uncertainty, unsupported input, engine selection) are
tested with a tiny synthetic BERT checkpoint built on the fly. Quality on real comments is tested
against the real checkpoint in models/sentiment_v2 when it exists (skipped otherwise).
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
import torch

pytest.importorskip("transformers")
from transformers import BertConfig, BertForSequenceClassification, PreTrainedTokenizerFast  # noqa: E402
from tokenizers import Tokenizer, models, pre_tokenizers  # noqa: E402

from app.services.sentiment.service import SentimentUnavailableError  # noqa: E402
from app.services.sentiment.transformer_service import TransformerSentimentService  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
# real checkpoint: SENTIMENT_V2_MODEL_DIR (as set for the app) or the default location
REAL_V2 = Path(os.getenv("SENTIMENT_V2_MODEL_DIR") or ROOT / "models" / "sentiment_v2")
HAS_REAL_V2 = (REAL_V2 / "config.json").exists()


def build_tiny_checkpoint(path: Path, bias=(0.0, 0.0, 5.0), labels=("negative", "neutral", "positive"),
                          temperature=1.0, threshold=0.5) -> Path:
    words = ["[PAD]", "[UNK]", "[CLS]", "[SEP]", "good", "bad", "product", "المنتج", "ممتاز", "سيئ"]
    tok = Tokenizer(models.WordLevel({w: i for i, w in enumerate(words)}, unk_token="[UNK]"))
    tok.pre_tokenizer = pre_tokenizers.Whitespace()
    fast = PreTrainedTokenizerFast(tokenizer_object=tok, unk_token="[UNK]", pad_token="[PAD]",
                                   cls_token="[CLS]", sep_token="[SEP]")
    cfg = BertConfig(vocab_size=len(words), hidden_size=16, num_hidden_layers=1, num_attention_heads=2,
                     intermediate_size=32, num_labels=3, id2label=dict(enumerate(labels)),
                     label2id={l: i for i, l in enumerate(labels)})
    model = BertForSequenceClassification(cfg)
    with torch.no_grad():
        model.classifier.weight.zero_()
        model.classifier.bias.copy_(torch.tensor(bias))
    path.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(path)
    fast.save_pretrained(path)
    (path / "calibration.json").write_text(json.dumps({"temperature": temperature,
                                                       "low_confidence_threshold": threshold}))
    (path / "metrics.json").write_text(json.dumps({"base_model": "tiny-test",
                                                   "test_overall_3class": {"macro_f1": 0.5, "accuracy": 0.5},
                                                   "test_by_language_3class": {"ar": {"macro_f1": 0.5, "accuracy": 0.5}}}))
    return path


def make_service(tmp_path, monkeypatch, **kw) -> TransformerSentimentService:
    d = build_tiny_checkpoint(tmp_path / "v2", **kw)
    monkeypatch.setenv("SENTIMENT_V2_MODEL_DIR", str(d))
    from app.core.config import get_settings
    get_settings.cache_clear()
    return TransformerSentimentService(get_settings())


def test_loads_checkpoint_and_predicts_three_classes(settings, tmp_path, monkeypatch):
    svc = make_service(tmp_path, monkeypatch)
    out = svc.analyze(["good product", "المنتج ممتاز", "bad"])
    assert out["engine"] == "transformer_v2" and out["neutral_supported"] is True
    for p in out["predictions"]:
        assert set(p["probabilities"]) == {"negative", "neutral", "positive"}
        assert abs(sum(p["probabilities"].values()) - 1) < 1e-3
        assert p["label"] == "positive" and not p["uncertain"]
    assert out["distribution"] == {"negative": 0, "neutral": 0, "positive": 3}
    assert out["language_distribution"] == {"en": 2, "ar": 1}
    assert svc.status()["operational"] is True


def test_low_confidence_is_uncertain_and_not_counted(settings, tmp_path, monkeypatch):
    svc = make_service(tmp_path, monkeypatch, bias=(0.1, 0.0, 0.0), threshold=0.6)  # max prob ~0.35
    out = svc.analyze(["good product", "bad product"])
    assert out["analyzed"] == 0 and out["uncertain"] == 2 and out["low_confidence_count"] == 2
    assert all(p["uncertain"] and p["reason"] for p in out["predictions"])
    assert out["percentages"]["positive"] is None


def test_temperature_is_applied(settings, tmp_path, monkeypatch):
    hot = make_service(tmp_path / "a", monkeypatch, bias=(0.0, 0.0, 2.0), temperature=1.0)
    p1 = hot.predict(["good"])[0]["confidence"]
    cold = make_service(tmp_path / "b", monkeypatch, bias=(0.0, 0.0, 2.0), temperature=4.0)
    p2 = cold.predict(["good"])[0]["confidence"]
    assert p2 < p1  # higher temperature -> softer probabilities


def test_empty_invalid_and_unsupported_inputs(settings, tmp_path, monkeypatch):
    svc = make_service(tmp_path, monkeypatch)
    preds = svc.predict(["", "   ", None, "这个产品很好", "12345 !!!"])
    assert [p["label"] for p in preds] == ["unsupported"] * 5
    assert svc.analyze([])["total"] == 0
    with pytest.raises(ValueError):
        svc.predict("not a list")
    with pytest.raises(ValueError):
        svc.predict(["x"] * 501)


def test_model_loaded_once(settings, tmp_path, monkeypatch):
    svc = make_service(tmp_path, monkeypatch)
    import transformers
    calls = {"n": 0}
    original = transformers.AutoModelForSequenceClassification.from_pretrained

    def counting(*a, **k):
        calls["n"] += 1
        return original(*a, **k)

    monkeypatch.setattr(transformers.AutoModelForSequenceClassification, "from_pretrained", counting)
    for _ in range(3):
        svc.predict(["good product"])
    assert calls["n"] == 1


def test_wrong_label_order_is_rejected(settings, tmp_path, monkeypatch):
    svc = make_service(tmp_path, monkeypatch, labels=("positive", "neutral", "negative"))
    with pytest.raises(SentimentUnavailableError, match="label order"):
        svc.predict(["good"])


def test_missing_checkpoint_reports_unavailable(settings, tmp_path, monkeypatch):
    monkeypatch.setenv("SENTIMENT_V2_MODEL_DIR", str(tmp_path / "nothing"))
    from app.core.config import get_settings
    get_settings.cache_clear()
    svc = TransformerSentimentService(get_settings())
    with pytest.raises(SentimentUnavailableError, match="not found"):
        svc.predict(["good"])
    assert svc.status()["weights_present"] is False


def test_factory_selects_engine(settings, tmp_path, monkeypatch):
    from app.core.config import get_settings
    from app.services.sentiment import service as svc_mod
    build_tiny_checkpoint(tmp_path / "v2")
    monkeypatch.setenv("SENTIMENT_V2_MODEL_DIR", str(tmp_path / "v2"))
    get_settings.cache_clear(); svc_mod.reset_sentiment_service()
    assert svc_mod.get_sentiment_service().engine == "transformer_v2"
    monkeypatch.setenv("SENTIMENT_ENGINE", "glove_baseline")
    get_settings.cache_clear(); svc_mod.reset_sentiment_service()
    assert svc_mod.get_sentiment_service().engine == "glove_baseline"
    monkeypatch.setenv("SENTIMENT_ENGINE", "transformer_v2")
    monkeypatch.setenv("SENTIMENT_V2_MODEL_DIR", str(tmp_path / "missing"))
    get_settings.cache_clear(); svc_mod.reset_sentiment_service()
    fallback = svc_mod.get_sentiment_service()
    assert fallback.engine == "glove_baseline" and "missing" in fallback.status()["fallback_reason"]
    svc_mod.reset_sentiment_service()


# ------------------------------------------------------------ real model (after training)

SMOKE = json.loads((ROOT / "ml" / "sentiment" / "smoke_tests.json").read_text(encoding="utf-8"))["items"]


@pytest.mark.skipif(not HAS_REAL_V2, reason="trained checkpoint not present")
def test_real_model_is_the_new_model_and_handles_clear_cases(monkeypatch):
    monkeypatch.setenv("SENTIMENT_V2_MODEL_DIR", str(REAL_V2))
    from app.core.config import get_settings
    get_settings.cache_clear()
    svc = TransformerSentimentService(get_settings())
    clear = [i for i in SMOKE if i["kind"] in ("positive", "negative", "positive_msa", "negative_msa")]
    preds = svc.predict([i["text"] for i in clear])
    assert svc.status()["engine"] == "transformer_v2"
    correct = sum(p["label"] == i["expected"] for p, i in zip(preds, clear))
    assert correct >= len(clear) - 1, [(i["text"], p["label"]) for p, i in zip(preds, clear)]
    # the example the old model got wrong
    assert svc.predict(["Terrible delivery, very slow and bad service"])[0]["label"] == "negative"
