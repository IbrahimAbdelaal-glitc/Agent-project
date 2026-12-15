"""End-to-end CPU smoke test of ml.sentiment.train with a tiny model and synthetic data.
Checks the data rules (subset only from train, separate selection holdout, full val/test evaluation,
HARD binary, fingerprint refusal, new output dir) - not model quality."""
import json
import sys

import pandas as pd
import pytest

pytest.importorskip("torch")
pytest.importorskip("transformers")

from ml.sentiment import train as T  # noqa: E402
from tests.test_sentiment_v2 import build_tiny_checkpoint  # noqa: E402

WORDS = {"negative": "bad", "neutral": "product", "positive": "good"}


def synthetic_clean(n=40) -> pd.DataFrame:
    rows = []
    for split in ("train", "validation", "test"):
        for lang, word in (("en", None), ("ar", None)):
            for label, w in WORDS.items():
                for dom in ("tweets", "hotel reviews"):
                    for i in range(n):
                        rows.append(dict(text=f"{w} {lang} {split} {dom} {label} {i}", label=label,
                                         language=lang, dataset="mls", source=f"src_{dom}", domain=dom,
                                         label_scheme="3class", group=f"src_{dom}", split=split))
        for label in ("negative", "positive"):
            for i in range(n):
                rows.append(dict(text=f"{WORDS[label]} hard {split} {i}", label=label, language="ar",
                                 dataset="hard", source="hard_balanced", domain="hotel reviews",
                                 label_scheme="binary", group=f"hotel{i % 7}", split=split))
    df = pd.DataFrame(rows)
    df["label_id"] = df["label"].map(T.LABEL2ID)
    return df


@pytest.fixture
def setup(tmp_path, monkeypatch):
    data = tmp_path / "all_clean.parquet"
    synthetic_clean().to_parquet(data)
    base = build_tiny_checkpoint(tmp_path / "base")
    monkeypatch.setattr(T, "verify_base_dir", lambda name, d: {"config.json": "test"})
    return data, base


def run(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["train", *map(str, args)])
    T.main()


def test_train_pipeline_end_to_end(setup, tmp_path, monkeypatch):
    data, base = setup
    out = tmp_path / "models" / "sentiment_v2_test"
    run(monkeypatch, "--candidate", "multilingual-e5-small", "--base", base, "--data", data, "--out", out,
        "--per-lang-label", 30, "--selection-per-cell", 5, "--epochs", 1, "--batch", 8, "--eval-every", 10,
        "--max-len", 16, "--min-class-support", 10)
    for f in ("config.json", "model.safetensors", "tokenizer.json", "training_config.json", "metrics.json",
              "calibration.json", "model_card.json", "train_log.json", "training_subset_manifest.parquet",
              "validation_predictions.parquet", "test_predictions.parquet"):
        assert (out / f).exists(), f
    m = json.loads((out / "metrics.json").read_text())
    cfg = json.loads((out / "training_config.json").read_text())
    clean = pd.read_parquet(data)
    # full natural val/test evaluated
    assert m["validation"]["rows"] == int((clean.split == "validation").sum())
    assert m["test"]["rows"] == int((clean.split == "test").sum())
    # service keys unchanged
    assert {"test_overall_3class", "test_by_language_3class", "calibration"} <= set(m)
    # HARD binary, scored on neg/pos only
    hard = m["test"]["by_dataset_language"]["hard/ar"]
    assert set(hard["per_class"]) == {"negative", "positive"} and "neutral_predicted_share" in hard
    # data checks
    c = cfg["data_checks"]
    assert c["training_rows_all_from_train_split"] and c["training_rows_in_validation_or_test"] == 0
    assert c["selection_rows_in_training"] == 0 and c["selection_rows_in_validation_or_test"] == 0
    assert "selection holdout" in json.loads((out / "calibration.json").read_text())["fitted_on"]
    # domain rule: macro-F1 only with enough support of all 3 classes
    for d in m["test"]["by_language_domain"].values():
        assert d["macro_f1_reported"] == all(v >= 10 for v in d["support"].values())
    # confusion matrices present
    assert len(m["test"]["overall_3class"]["confusion_matrix"]["rows_true_cols_pred"]) == 3


def test_refuses_wrong_fingerprint_and_existing_dir(setup, tmp_path, monkeypatch):
    data, base = setup
    out = tmp_path / "m2"
    with pytest.raises(SystemExit, match="fingerprint"):
        run(monkeypatch, "--candidate", "multilingual-e5-small", "--base", base, "--data", data, "--out", out,
            "--per-lang-label", 30, "--expect-subset-sha", "0" * 64)
    out.mkdir()
    (out / "keep.txt").write_text("old model")
    with pytest.raises(SystemExit, match="already exists"):
        run(monkeypatch, "--candidate", "multilingual-e5-small", "--base", base, "--data", data, "--out", out)
    assert (out / "keep.txt").read_text() == "old model"
