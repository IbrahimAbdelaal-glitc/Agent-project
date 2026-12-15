"""Score the old GloVe/IMDB baseline on EXACTLY the test rows used for the new model.

The baseline is binary (positive/negative) and English-only, so:
  * 3-class metrics count every neutral item as an error (the model cannot output neutral);
  * a binary view (gold pos/neg rows only) is reported too, to be fair to it;
  * Arabic text yields no known GloVe words -> "unsupported" (counted as wrong).

Usage: python -m ml.sentiment.compare_baseline --predictions <model_dir>/test_predictions.parquet [--clean data/sentiment_v2/all_clean.parquet]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from .train import metrics

LBL = {"negative": 0, "neutral": 1, "positive": 2}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--predictions", type=Path, required=True)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--clean", type=Path, help="all_clean.parquet: restores text when predictions store only text_sha256")
    a = ap.parse_args()

    from app.core.config import get_settings
    from app.services.sentiment.service import SentimentService

    df = pd.read_parquet(a.predictions)
    if "text" not in df.columns:
        import hashlib
        if not a.clean:
            raise SystemExit("predictions contain no text: pass --clean data/sentiment_v2/all_clean.parquet")
        clean = pd.read_parquet(a.clean, columns=["text", "split"])
        clean = clean[clean["split"] == "test"]
        clean["text_sha256"] = clean["text"].map(lambda t: hashlib.sha256(t.encode()).hexdigest())
        df = df.merge(clean[["text_sha256", "text"]], on="text_sha256", how="left", validate="one_to_one")
        if df["text"].isna().any():
            raise SystemExit(f"{int(df['text'].isna().sum())} prediction rows have no matching text")
    svc = SentimentService(get_settings())
    base_pred = []
    for i in range(0, len(df), 500):
        for p in svc.predict(df["text"].iloc[i:i + 500].tolist()):
            base_pred.append(LBL.get(p["label"], -1))  # unsupported -> -1 (always wrong)
    df["baseline"] = base_pred
    df["new"] = df["pred"].map(LBL)

    out = {}
    for (ds, lang), g in df.groupby(["dataset", "language"]):
        key = f"{ds}/{lang}"
        y = g["label_id"].values
        if (g["label_scheme"] == "binary").all():
            res = {"new": metrics(y, g["new"].values, labels=(0, 2)), "baseline": metrics(y, g["baseline"].values, labels=(0, 2))}
        else:
            res = {"new": metrics(y, g["new"].values), "baseline": metrics(y, g["baseline"].values)}
            pn = np.isin(y, [0, 2])
            res["binary_view_pos_neg_rows_only"] = {
                "new_accuracy": round(float((g["new"].values[pn] == y[pn]).mean()), 4),
                "baseline_accuracy": round(float((g["baseline"].values[pn] == y[pn]).mean()), 4)}
        res["baseline_unsupported_share"] = round(float((g["baseline"] == -1).mean()), 4)
        out[key] = {"n": int(len(g)), **{k: (v if not isinstance(v, dict) or "macro_f1" not in v else
                                              {m: v[m] for m in ("accuracy", "macro_f1")}) for k, v in res.items()}}
    target = a.out or a.predictions.parent / "baseline_comparison.json"
    target.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
