import re

import pytest

from app.services.sentiment.preprocessing import clean_text, get_stop_words
from app.services.sentiment.service import SentimentService, SentimentUnavailableError

from .conftest import HAS_REAL_MODEL


def notebook_clean_text(text, stop_words):
    """Verbatim copy of the notebook cell, used as the reference."""
    text = text.lower()
    text = re.sub(r'<.*?>', '', text)
    text = re.sub(r'[^a-zA-Z\s]', '', text)
    words = text.split()
    words = [word for word in words if word not in stop_words]
    return " ".join(words)


@pytest.mark.parametrize("text", [
    "One of the other reviewers has mentioned that <br /><br />The film is GREAT!",
    "I don't like it... 10/10 would NOT buy",
    "جاكيت ممتاز",
    "",
])
def test_preprocessing_matches_notebook(text):
    assert clean_text(text) == notebook_clean_text(text, set(get_stop_words()))


def test_missing_weights_reported_not_faked(settings, monkeypatch, tmp_path):
    monkeypatch.setenv("SENTIMENT_MODEL_PATH", str(tmp_path / "missing.pt"))
    from app.core.config import get_settings
    get_settings.cache_clear()
    svc = SentimentService(get_settings())
    with pytest.raises(SentimentUnavailableError, match="never saved"):
        svc.predict(["great"])
    assert svc.status()["operational"] is False


def test_empty_input(settings):
    out = SentimentService(settings).analyze([])
    assert out["total"] == 0 and out["predictions"] == []


def test_input_type_validation(settings):
    with pytest.raises(ValueError):
        SentimentService(settings).predict("not a list")


@pytest.mark.skipif(not HAS_REAL_MODEL, reason="model weights / GloVe not prepared")
def test_real_model_on_representative_comments():
    from app.core.config import get_settings
    get_settings.cache_clear()
    svc = SentimentService(get_settings())
    res = svc.analyze([
        "I love this jacket, great quality and fast delivery!",
        "Amazing product, highly recommend it to everyone",
        "Terrible service, the worst purchase I ever made",
        "Waste of money, awful quality and very disappointing",
        "بكام الجاكيت؟",
        "   ",
    ])
    labels = [p["label"] for p in res["predictions"]]
    assert labels == ["positive", "positive", "negative", "negative", "unsupported", "unsupported"]
    assert res["distribution"]["neutral"] is None and res["neutral_supported"] is False
    assert res["analyzed"] == 4 and res["unsupported"] == 2


@pytest.mark.skipif(not HAS_REAL_MODEL, reason="model weights / GloVe not prepared")
def test_reported_metrics_are_from_held_out_split():
    from app.core.config import get_settings
    get_settings.cache_clear()
    report = SentimentService(get_settings()).evaluation_report()
    assert report["dataset"]["test_rows"] == 10000
    assert report["profile"] == "extended"
    assert "validation" in report["config"]  # model selection did not use the test split
    assert 0.5 < report["test_metrics"]["accuracy"] < 1.0
