"""Reproduction of the team's notebook training + evaluation (nlp_project.ipynb).

Original pipeline, kept as-is:
  1. clean_text() over every review
  2. labels: positive -> 1, negative -> 0
  3. train_test_split(test_size=0.2, random_state=42)
  4. mean GloVe-100 sentence vectors
  5. SentimentNN, BCELoss, Adam(lr=0.001), 10 full-batch epochs
  6. threshold 0.5, accuracy on the 20% held-out split

Differences from the notebook (documented, not silent):
  * torch.manual_seed(42) is set so the run is reproducible. The notebook set no
    seed, so its 0.6796 accuracy cannot be reproduced bit-for-bit.
  * Precision, recall, F1 and the confusion matrix are added to the report.
  * Cross-split duplicate reviews are counted and a duplicate-free test score
    is reported, because the dataset has 418 duplicated reviews.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import torch
import torch.nn as nn
import torch.optim as optim
from sklearn.metrics import accuracy_score, confusion_matrix, precision_recall_fscore_support
from sklearn.model_selection import train_test_split

from .model import SentimentNN, sentence_matrix
from .preprocessing import clean_text

ORIGINAL_CONFIG = {
    "test_size": 0.2,
    "split_random_state": 42,
    "epochs": 10,
    "learning_rate": 0.001,
    "batch": "full-batch (all 40,000 training rows per step)",
    "threshold": 0.5,
    "embeddings": "glove-wiki-gigaword-100 (mean of word vectors)",
    "torch_seed": 42,
}


def _metrics(y_true: np.ndarray, y_pred: np.ndarray) -> dict[str, Any]:
    precision, recall, f1, support = precision_recall_fscore_support(
        y_true, y_pred, labels=[0, 1], zero_division=0
    )
    cm = confusion_matrix(y_true, y_pred, labels=[0, 1])
    return {
        "accuracy": round(float(accuracy_score(y_true, y_pred)), 4),
        "per_class": {
            name: {
                "precision": round(float(precision[i]), 4),
                "recall": round(float(recall[i]), 4),
                "f1": round(float(f1[i]), 4),
                "support": int(support[i]),
            }
            for i, name in enumerate(["negative", "positive"])
        },
        "macro_f1": round(float(np.mean(f1)), 4),
        "confusion_matrix": {
            "labels": ["negative", "positive"],
            "rows_true_cols_predicted": cm.tolist(),
        },
    }


EXTENDED_CONFIG = {
    **ORIGINAL_CONFIG,
    "epochs": "up to 40, best validation loss kept (early stopping, patience 5)",
    "batch": "mini-batch 256, shuffled",
    "validation": "10% of the 40,000 training rows (random_state=42); the test split is never used for selection",
}


def _train_original(model: SentimentNN, X: torch.Tensor, y: torch.Tensor) -> list[float]:
    criterion = nn.BCELoss()
    optimizer = optim.Adam(model.parameters(), lr=ORIGINAL_CONFIG["learning_rate"])
    losses = []
    for _ in range(ORIGINAL_CONFIG["epochs"]):
        model.train()
        loss = criterion(model(X), y)
        optimizer.zero_grad()
        loss.backward()
        optimizer.step()
        losses.append(round(float(loss.item()), 6))
    return losses


def _train_extended(model: SentimentNN, X: torch.Tensor, y: torch.Tensor) -> tuple[list[float], dict[str, Any]]:
    """Same model, data and features; only the optimisation schedule differs."""
    idx_train, idx_val = train_test_split(np.arange(len(X)), test_size=0.1, random_state=42)
    Xt, yt, Xv, yv = X[idx_train], y[idx_train], X[idx_val], y[idx_val]
    criterion = nn.BCELoss()
    optimizer = optim.Adam(model.parameters(), lr=ORIGINAL_CONFIG["learning_rate"])
    gen = torch.Generator().manual_seed(42)
    best = (float("inf"), None, 0)
    val_losses, patience = [], 0
    for epoch in range(40):
        model.train()
        perm = torch.randperm(len(Xt), generator=gen)
        for start in range(0, len(Xt), 256):
            b = perm[start:start + 256]
            loss = criterion(model(Xt[b]), yt[b])
            optimizer.zero_grad()
            loss.backward()
            optimizer.step()
        model.eval()
        with torch.no_grad():
            vl = float(criterion(model(Xv), yv).item())
        val_losses.append(round(vl, 6))
        if vl < best[0] - 1e-4:
            best, patience = (vl, {k: v.clone() for k, v in model.state_dict().items()}, epoch + 1), 0
        else:
            patience += 1
            if patience >= 5:
                break
    model.load_state_dict(best[1])
    with torch.no_grad():
        val_acc = float(((model(Xv) >= 0.5).float() == yv).float().mean())
    return val_losses, {"best_epoch": best[2], "validation_loss": round(best[0], 6),
                        "validation_accuracy": round(val_acc, 4)}


def train_and_evaluate(dataset_csv: str, word_vectors: Any, out_dir: str, profile: str = "original") -> dict[str, Any]:
    if profile not in ("original", "extended"):
        raise ValueError("profile must be 'original' or 'extended'")
    torch.manual_seed(ORIGINAL_CONFIG["torch_seed"])
    np.random.seed(ORIGINAL_CONFIG["torch_seed"])

    raw = pd.read_csv(dataset_csv)  # original file is only read, never modified
    df = raw.copy()
    df["review"] = df["review"].astype(str).apply(clean_text)
    df["sentiment"] = df["sentiment"].map({"positive": 1, "negative": 0})
    if df["sentiment"].isna().any():
        raise ValueError("Dataset contains labels other than 'positive'/'negative'.")

    # Keep the raw text index so duplicates can be traced across the split.
    X_train, X_test, y_train, y_test = train_test_split(
        df["review"], df["sentiment"],
        test_size=ORIGINAL_CONFIG["test_size"],
        random_state=ORIGINAL_CONFIG["split_random_state"],
    )

    X_train_t = torch.tensor(sentence_matrix(X_train, word_vectors))
    X_test_t = torch.tensor(sentence_matrix(X_test, word_vectors))
    y_train_t = torch.tensor(y_train.values, dtype=torch.float32).view(-1, 1)

    model = SentimentNN()
    selection = None
    if profile == "original":
        losses = _train_original(model, X_train_t, y_train_t)
    else:
        losses, selection = _train_extended(model, X_train_t, y_train_t)

    model.eval()
    with torch.no_grad():
        probs = model(X_test_t).numpy().ravel()
    y_pred = (probs >= ORIGINAL_CONFIG["threshold"]).astype(int)
    y_true = y_test.values.astype(int)

    # Leakage check: identical raw reviews present in both train and test.
    train_raw = set(raw.loc[X_train.index, "review"])
    leaked_mask = raw.loc[X_test.index, "review"].isin(train_raw).values
    clean_mask = ~leaked_mask

    report = {
        "model": "SentimentNN (GloVe-100 mean vector + 2-layer MLP), reproduced from nlp_project.ipynb",
        "task": "binary sentiment (positive / negative); no neutral class",
        "dataset": {
            "file": Path(dataset_csv).name,
            "rows": int(len(raw)),
            "label_counts": raw["sentiment"].value_counts().to_dict(),
            "duplicate_reviews": int(raw["review"].duplicated().sum()),
            "train_rows": int(len(X_train)),
            "test_rows": int(len(X_test)),
            "test_rows_also_in_train": int(leaked_mask.sum()),
        },
        "profile": profile,
        "config": ORIGINAL_CONFIG if profile == "original" else EXTENDED_CONFIG,
        "training_loss_per_epoch" if profile == "original" else "validation_loss_per_epoch": losses,
        "model_selection": selection,
        "test_metrics": _metrics(y_true, y_pred),
        "test_metrics_without_cross_split_duplicates": _metrics(y_true[clean_mask], y_pred[clean_mask]),
        "notebook_reported_accuracy": 0.6796,
        "trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    suffix = "" if profile == "extended" else "_original"
    torch.save(model.state_dict(), out / f"sentiment_nn{suffix}.pt")
    (out / f"metrics{suffix}.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report
