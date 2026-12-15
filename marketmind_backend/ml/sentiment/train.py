"""Fine-tune a multilingual transformer for 3-class (negative/neutral/positive) Arabic/English sentiment.

Base models (ml/sentiment/candidates.py, pinned revisions, SHA-256 verified, safetensors only):
  * xlm-roberta-base       - primary, trained on a GPU (Google Colab)
  * multilingual-e5-small  - lightweight CPU candidate (not trained yet; later baseline)
  * twitter-xlm-roberta-base is listed but NOT approved (no stated license, pickle-only weights).

Data rules enforced here (see reports/sentiment_v2_data_report.md):
  * TRAINING rows = the approved balanced subset of the cleaned TRAIN split (build_training_subset).
    Its SHA-256 fingerprint must equal --expect-subset-sha, otherwise training is refused.
  * SELECTION rows = a separate stratified holdout drawn from the TRAIN split (disjoint from the
    training rows; 3-class sources only). It is the ONLY data used for checkpoint selection,
    early stopping, temperature calibration and the low-confidence threshold.
  * VALIDATION and TEST splits are never used for training, balancing, selection, calibration or
    thresholds. Both are evaluated once, after training, in full (natural distributions).
  * HARD is binary: it trains only with its true negative/positive labels and is evaluated
    separately on negative/positive only. No neutral label is ever invented.

Colab (primary):
  python -m ml.sentiment.train --candidate xlm-roberta-base --base models/base/xlm-roberta-base \
      --data data/sentiment_v2/all_clean.parquet --out models/sentiment_v2_xlmr_<date> \
      --per-lang-label 4000 --expect-subset-sha <sha> --epochs 3 --batch 32 --freeze-embeddings no --save-fp16
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
import random
import time
from pathlib import Path

import numpy as np
import pandas as pd
import torch
from sklearn.metrics import accuracy_score, confusion_matrix, precision_recall_fscore_support
from torch.nn import functional as F
from transformers import AutoModelForSequenceClassification, AutoTokenizer, get_linear_schedule_with_warmup

from .candidates import CANDIDATES, get_candidate, verify_base_dir
from .data_prep import LABELS, build_training_subset

ID2LABEL = dict(enumerate(LABELS))
LABEL2ID = {v: k for k, v in ID2LABEL.items()}
SKEWED_DOMAINS = {"en/banking reviews": "97% negative in train/test; no domain-level performance claim is made"}


# ---------------------------------------------------------------- reproducibility / fingerprints

def set_seed(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)
    torch.backends.cudnn.deterministic = True
    torch.backends.cudnn.benchmark = False


def fingerprint(df: pd.DataFrame) -> str:
    """Order-independent SHA-256 of (text, label) rows: proves the exact same data was used."""
    h = hashlib.sha256()
    for t, lab in sorted(zip(df["text"], df["label"])):
        h.update(t.encode()); h.update(b"\t"); h.update(lab.encode()); h.update(b"\n")
    return h.hexdigest()


def build_selection_set(clean: pd.DataFrame, train_rows: pd.DataFrame, per_cell: int, seed: int) -> pd.DataFrame:
    """Stratified (language x label) holdout from the TRAIN split, disjoint from the training rows.
    3-class sources only (HARD excluded: it has no neutral class)."""
    pool = clean[(clean["split"] == "train") & (clean["label_scheme"] == "3class")
                 & ~clean["text"].isin(set(train_rows["text"]))]
    parts = [g.sample(min(len(g), per_cell), random_state=seed) for _, g in pool.groupby(["language", "label"])]
    return pd.concat(parts).sample(frac=1.0, random_state=seed).reset_index(drop=True)


# ---------------------------------------------------------------- batching / inference

def batches(texts, labels, tok, max_len, batch_size, shuffle, seed=0):
    """Length-bucketed batches (dynamic padding)."""
    idx = np.argsort([len(t) for t in texts], kind="stable")
    chunks = [idx[i:i + batch_size] for i in range(0, len(idx), batch_size)]
    if shuffle:
        random.Random(seed).shuffle(chunks)
    for c in chunks:
        enc = tok([texts[i] for i in c], truncation=True, max_length=max_len, padding=True, return_tensors="pt")
        yield c, enc, (torch.tensor([labels[i] for i in c]) if labels is not None else None)


@torch.no_grad()
def predict_logits(model, tok, texts, max_len, device, batch_size=128) -> np.ndarray:
    model.eval()
    out = np.zeros((len(texts), len(LABELS)), dtype=np.float32)
    for c, enc, _ in batches(texts, None, tok, max_len, batch_size, shuffle=False):
        enc = {k: v.to(device) for k, v in enc.items()}
        with torch.autocast(device_type=device.type, dtype=torch.float16, enabled=device.type == "cuda"):
            out[c] = model(**enc).logits.float().cpu().numpy()
    return out


# ---------------------------------------------------------------- metrics

def metrics(y_true, y_pred, labels=(0, 1, 2)) -> dict:
    p, r, f, s = precision_recall_fscore_support(y_true, y_pred, labels=list(labels), zero_division=0)
    mp, mr, mf, _ = precision_recall_fscore_support(y_true, y_pred, labels=list(labels), average="macro", zero_division=0)
    all_pred_labels = sorted(set(labels) | set(np.unique(y_pred).tolist()))
    return {
        "n": int(len(y_true)),
        "accuracy": round(float(accuracy_score(y_true, y_pred)), 4),
        "macro_precision": round(float(mp), 4), "macro_recall": round(float(mr), 4), "macro_f1": round(float(mf), 4),
        "per_class": {ID2LABEL[l]: {"precision": round(float(p[i]), 4), "recall": round(float(r[i]), 4),
                                    "f1": round(float(f[i]), 4), "support": int(s[i])} for i, l in enumerate(labels)},
        "confusion_matrix": {"labels_true": [ID2LABEL[l] for l in labels],
                             "labels_pred": [ID2LABEL.get(l, "unsupported") for l in all_pred_labels],
                             "rows_true_cols_pred": confusion_matrix(y_true, y_pred, labels=all_pred_labels)
                             [[all_pred_labels.index(l) for l in labels]].tolist()},
    }


def fit_temperature(logits: np.ndarray, labels: np.ndarray) -> float:
    lg, y = torch.tensor(logits), torch.tensor(labels)
    log_t = torch.zeros(1, requires_grad=True)
    opt = torch.optim.LBFGS([log_t], lr=0.1, max_iter=100)

    def closure():
        opt.zero_grad()
        loss = F.cross_entropy(lg / log_t.exp(), y)
        loss.backward()
        return loss

    opt.step(closure)
    return float(log_t.exp().item())


def ece(probs: np.ndarray, labels: np.ndarray, bins: int = 10) -> float:
    conf, pred = probs.max(1), probs.argmax(1)
    edges = np.linspace(0, 1, bins + 1)
    total = 0.0
    for lo, hi in zip(edges[:-1], edges[1:]):
        m = (conf > lo) & (conf <= hi)
        if m.any():
            total += m.mean() * abs((pred[m] == labels[m]).mean() - conf[m].mean())
    return round(float(total), 4)


def domain_metrics(g: pd.DataFrame, pred: np.ndarray, min_support: int, key: str) -> dict:
    """Macro-F1 only when all three classes have >= min_support rows; otherwise per-class metrics
    for the classes that are present, with the limitation stated."""
    y = g["label_id"].values
    support = {ID2LABEL[l]: int((y == l).sum()) for l in range(3)}
    full = metrics(y, pred)
    res = {"n": int(len(y)), "support": support, "accuracy": full["accuracy"],
           "confusion_matrix": full["confusion_matrix"]}
    if all(v >= min_support for v in support.values()):
        res.update(macro_f1=full["macro_f1"], per_class=full["per_class"], macro_f1_reported=True)
    else:
        present = {k: v for k, v in full["per_class"].items() if v["support"] > 0}
        missing = [k for k, v in support.items() if v < min_support]
        res.update(macro_f1=None, macro_f1_reported=False, per_class=present,
                   limitation=f"macro-F1 not reported: class(es) {missing} have < {min_support} test rows; "
                              "precision for a class can be lowered by predictions of classes absent here")
    if key in SKEWED_DOMAINS:
        res["limitation_skew"] = SKEWED_DOMAINS[key]
    return res


def evaluate_split(df: pd.DataFrame, probs: np.ndarray, min_support: int) -> dict:
    df = df.reset_index(drop=True)
    pred = probs.argmax(1)
    three = (df["label_scheme"] == "3class").values
    out = {
        "rows": int(len(df)),
        "overall_3class": metrics(df.loc[three, "label_id"].values, pred[three]),
        "by_language_3class": {lang: metrics(g["label_id"].values, pred[g.index.values])
                               for lang, g in df[three].groupby("language")},
        "by_dataset_language": {},
        "by_language_domain": {},
        "ece_3class_calibrated": ece(probs[three], df.loc[three, "label_id"].values),
    }
    for (ds, lang), g in df.groupby(["dataset", "language"]):
        i = g.index.values
        if (g["label_scheme"] == "binary").all():
            res = metrics(g["label_id"].values, pred[i], labels=(0, 2))
            res["neutral_predicted_share"] = round(float((pred[i] == 1).mean()), 4)
            res["note"] = ("binary dataset (no neutral labels exist): scored on negative/positive only; "
                           "a 'neutral' prediction counts as an error")
        else:
            res = metrics(g["label_id"].values, pred[i])
        out["by_dataset_language"][f"{ds}/{lang}"] = res
    for (lang, dom), g in df[three].groupby(["language", "domain"]):
        key = f"{lang}/{dom}"
        out["by_language_domain"][key] = domain_metrics(g, pred[g.index.values], min_support, key)
    return out


# ---------------------------------------------------------------- main

def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, required=True)
    ap.add_argument("--candidate", choices=[k for k, v in CANDIDATES.items() if v["approved"]], required=True)
    ap.add_argument("--base", type=Path, required=True, help="local dir with the verified base model files")
    ap.add_argument("--out", type=Path, required=True, help="NEW versioned output dir (must not exist)")
    ap.add_argument("--freeze-embeddings", choices=["auto", "yes", "no"], default="auto")
    ap.add_argument("--save-fp16", action="store_true")
    ap.add_argument("--per-lang-label", type=int, default=4000)
    ap.add_argument("--hard-share", type=float, default=0.25)
    ap.add_argument("--per-source-cap", type=int, default=3000)
    ap.add_argument("--selection-per-cell", type=int, default=500)
    ap.add_argument("--expect-subset-sha", type=str, default=None)
    ap.add_argument("--expect-val-sha", type=str, default=None)
    ap.add_argument("--expect-test-sha", type=str, default=None)
    ap.add_argument("--epochs", type=float, default=3.0)
    ap.add_argument("--batch", type=int, default=32)
    ap.add_argument("--lr", type=float, default=None)
    ap.add_argument("--warmup", type=float, default=0.06)
    ap.add_argument("--weight-decay", type=float, default=0.01)
    ap.add_argument("--max-len", type=int, default=None)
    ap.add_argument("--eval-every", type=int, default=200)
    ap.add_argument("--patience", type=int, default=4)
    ap.add_argument("--min-class-support", type=int, default=100)
    ap.add_argument("--threads", type=int, default=0)
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args()

    if a.out.exists() and any(a.out.iterdir()):
        raise SystemExit(f"{a.out} already exists and is not empty - choose a new versioned directory")
    cand = get_candidate(a.candidate)
    verified = verify_base_dir(a.candidate, a.base)
    a.lr = a.lr or cand["defaults"]["lr"]
    a.max_len = a.max_len or cand["defaults"]["max_len"]
    freeze = cand["defaults"]["freeze_embeddings"] if a.freeze_embeddings == "auto" else a.freeze_embeddings == "yes"
    set_seed(a.seed)
    if a.threads:
        torch.set_num_threads(a.threads)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    use_amp = device.type == "cuda"

    # ---- data (fingerprint-checked)
    clean = pd.read_parquet(a.data)
    train = build_training_subset(clean, a.per_lang_label, a.hard_share, a.per_source_cap, a.seed)
    val_full = clean[clean["split"] == "validation"].reset_index(drop=True)
    test_full = clean[clean["split"] == "test"].reset_index(drop=True)
    fps = {"training_subset": fingerprint(train), "validation": fingerprint(val_full), "test": fingerprint(test_full)}
    for name, exp in (("training_subset", a.expect_subset_sha), ("validation", a.expect_val_sha),
                      ("test", a.expect_test_sha)):
        if exp and fps[name] != exp:
            raise SystemExit(f"{name} fingerprint {fps[name]} != approved {exp} - refusing to train")
    checks = {
        "training_rows_all_from_train_split": bool(clean.loc[clean["text"].isin(set(train["text"])), "split"].eq("train").all()),
        "training_rows_in_validation_or_test": int(train["text"].isin(set(val_full["text"]) | set(test_full["text"])).sum()),
        "hard_neutral_rows": int(((clean["dataset"] == "hard") & (clean["label"] == "neutral")).sum()),
    }
    selection = build_selection_set(clean, train, a.selection_per_cell, a.seed)
    fps["selection_holdout"] = fingerprint(selection)
    checks["selection_rows_in_training"] = int(selection["text"].isin(set(train["text"])).sum())
    checks["selection_rows_in_validation_or_test"] = int(
        selection["text"].isin(set(val_full["text"]) | set(test_full["text"])).sum())
    assert checks["training_rows_all_from_train_split"] and checks["training_rows_in_validation_or_test"] == 0
    assert checks["hard_neutral_rows"] == 0 and checks["selection_rows_in_training"] == 0
    assert checks["selection_rows_in_validation_or_test"] == 0
    del clean
    print(json.dumps({"fingerprints": fps, "checks": checks, "train": len(train), "selection": len(selection),
                      "validation": len(val_full), "test": len(test_full)}, indent=2), flush=True)

    # ---- model
    tok = AutoTokenizer.from_pretrained(a.base)
    model = AutoModelForSequenceClassification.from_pretrained(
        a.base, num_labels=3, id2label=ID2LABEL, label2id=LABEL2ID, use_safetensors=True)
    assert model.config.id2label == ID2LABEL and model.config.label2id == LABEL2ID
    if freeze:
        model.get_input_embeddings().weight.requires_grad_(False)
    model.to(device)

    a.out.mkdir(parents=True, exist_ok=False) if not a.out.exists() else None
    best_dir = a.out.parent / f"{a.out.name}_tmp_best"  # kept outside the deliverable directory
    config = {
        "args": {k: (str(v) if isinstance(v, Path) else v) for k, v in vars(a).items()},
        "device": str(device), "gpu": torch.cuda.get_device_name(0) if use_amp else None,
        "mixed_precision_fp16": use_amp, "frozen_word_embeddings": freeze,
        "versions": {"python": platform.python_version(), "torch": torch.__version__,
                     "transformers": __import__("transformers").__version__, "pandas": pd.__version__},
        "base_candidate": {"name": a.candidate, "repo": cand["repo"], "revision": cand["revision"],
                           "license": cand["license"], "verified_sha256": verified},
        "label_mapping": ID2LABEL, "data_fingerprints_sha256": fps, "data_checks": checks,
        "checkpoint_strategy": f"evaluate every {a.eval_every} steps and at the end; keep only the best checkpoint "
                               f"by selection-holdout macro-F1 (3 classes); early stop after {a.patience} evaluations "
                               "without improvement",
        "selection_metric": "macro-F1 on the selection holdout (from the train split, disjoint from training rows)",
        "calibration_data": "selection holdout only (temperature + low-confidence threshold)",
        "evaluation_data": "full validation and full test splits, natural distributions, after training",
    }
    (a.out / "training_config.json").write_text(json.dumps(config, indent=2, ensure_ascii=False), encoding="utf-8")
    train.assign(text_sha256=train["text"].map(lambda t: hashlib.sha256(t.encode()).hexdigest())).drop(
        columns=["text"]).to_parquet(a.out / "training_subset_manifest.parquet", index=False)

    texts, labels = train["text"].tolist(), train["label_id"].tolist()
    sel_texts, sel_y = selection["text"].tolist(), selection["label_id"].values
    steps_per_epoch = math.ceil(len(texts) / a.batch)
    total_steps = int(steps_per_epoch * a.epochs)
    opt = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=a.lr, weight_decay=a.weight_decay)
    sched = get_linear_schedule_with_warmup(opt, int(a.warmup * total_steps), total_steps)
    scaler = torch.amp.GradScaler("cuda", enabled=use_amp)

    best_f1, best_step, bad_evals, step, log = -1.0, 0, 0, 0, []
    t0 = time.time()
    done, epoch = False, 0
    while not done:
        model.train()
        for _, enc, y in batches(texts, labels, tok, a.max_len, a.batch, shuffle=True, seed=a.seed + epoch):
            enc = {k: v.to(device) for k, v in enc.items()}
            with torch.autocast(device_type=device.type, dtype=torch.float16, enabled=use_amp):
                loss = F.cross_entropy(model(**enc).logits.float(), y.to(device))
            scaler.scale(loss).backward()
            scaler.unscale_(opt)
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            scaler.step(opt); scaler.update(); sched.step(); opt.zero_grad(set_to_none=True)
            step += 1
            if step % 50 == 0:
                print(f"step {step}/{total_steps} epoch {epoch} loss={loss.item():.4f} {time.time()-t0:.0f}s", flush=True)
            if step % a.eval_every == 0 or step == total_steps:
                sl = predict_logits(model, tok, sel_texts, a.max_len, device)
                f1 = metrics(sel_y, sl.argmax(1))["macro_f1"]
                log.append({"step": step, "epoch": epoch, "train_loss": round(loss.item(), 4),
                            "selection_macro_f1": f1, "elapsed_s": round(time.time() - t0)})
                print(f"  eval step {step}: selection macro-F1 {f1}", flush=True)
                if f1 > best_f1 + 1e-4:
                    best_f1, best_step, bad_evals = f1, step, 0
                    model.save_pretrained(best_dir, safe_serialization=True)
                else:
                    bad_evals += 1
                    done = bad_evals >= a.patience
                model.train()
            if step >= total_steps or done:
                done = True
                break
        epoch += 1
    train_time = round(time.time() - t0)
    (a.out / "train_log.json").write_text(json.dumps(log, indent=2), encoding="utf-8")

    # ---- best checkpoint; calibration on the selection holdout only
    model = AutoModelForSequenceClassification.from_pretrained(best_dir, use_safetensors=True).to(device)
    sl = predict_logits(model, tok, sel_texts, a.max_len, device)
    temp = fit_temperature(sl, sel_y)
    sprobs = torch.softmax(torch.tensor(sl) / temp, -1).numpy()
    conf, correct = sprobs.max(1), sprobs.argmax(1) == sel_y
    threshold = 0.5
    for th in np.arange(0.40, 0.95, 0.01):
        keep = conf >= th
        if keep.sum() >= 0.5 * len(conf) and correct[keep].mean() >= 0.85:
            threshold = round(float(th), 2)
            break
    calib = {"temperature": round(temp, 4), "low_confidence_threshold": threshold,
             "ece_before": ece(torch.softmax(torch.tensor(sl), -1).numpy(), sel_y), "ece_after": ece(sprobs, sel_y),
             "coverage_at_threshold": round(float((conf >= threshold).mean()), 4),
             "accuracy_at_threshold": (round(float(correct[conf >= threshold].mean()), 4)
                                       if (conf >= threshold).any() else None),
             "fitted_on": "selection holdout from the train split (not validation, not test)"}
    (a.out / "calibration.json").write_text(json.dumps(calib, indent=2), encoding="utf-8")

    # ---- final evaluation: full validation + full test, once
    results = {}
    for name, df in (("validation", val_full), ("test", test_full)):
        lg = predict_logits(model, tok, df["text"].tolist(), a.max_len, device)
        probs = torch.softmax(torch.tensor(lg) / temp, -1).numpy()
        results[name] = evaluate_split(df, probs, a.min_class_support)
        df.drop(columns=["text"]).assign(
            text_sha256=df["text"].map(lambda t: hashlib.sha256(t.encode()).hexdigest()),
            pred=[LABELS[i] for i in probs.argmax(1)], confidence=probs.max(1).round(4),
            low_confidence=probs.max(1) < threshold,
        ).to_parquet(a.out / f"{name}_predictions.parquet", index=False)

    report = {
        "model": f"{cand['repo']} fine-tuned for 3-class sentiment",
        "base_model": cand["repo"], "labels": LABELS, "training_config_file": "training_config.json",
        "train_size": len(train), "selection_size": len(selection),
        "train_distribution": train.groupby(["language", "dataset", "label"]).size().reset_index(name="n").to_dict("records"),
        "steps_run": step, "best_step": best_step, "best_selection_macro_f1": best_f1, "eval_log": log,
        "training_time_s": train_time, "calibration": calib,
        # keys read by the sentiment service (API unchanged)
        "test_overall_3class": results["test"]["overall_3class"],
        "test_by_language_3class": results["test"]["by_language_3class"],
        "validation": results["validation"], "test": results["test"],
        "min_class_support_for_domain_macro_f1": a.min_class_support,
        "data_fingerprints_sha256": fps, "data_checks": checks,
        "test_note": "Validation and test rows were never used for training, balancing, selection, early stopping, "
                     "calibration or thresholds. HARD is scored as binary only.",
    }
    (a.out / "metrics.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    (a.out / "model_card.json").write_text(json.dumps({
        "engine": "transformer_v2", "labels": LABELS, "base": config["base_candidate"],
        "status": "research prototype - evaluated on held-out data only; not validated for production use",
        "training_data": "Approved 24,000-row balanced subset (ar/en x 3 classes) of the cleaned train split: "
                         "MultiLingualSentiment (customer-facing domains), SemEval-2017 Task 4, HARD (binary, capped)",
        "selection_and_calibration": "stratified holdout from the train split",
        "test_macro_f1_3class": results["test"]["overall_3class"]["macro_f1"],
        "test_by_language_macro_f1": {k: v["macro_f1"] for k, v in results["test"]["by_language_3class"].items()},
        "known_limitations": [
            "Neutral exists only in some domains; domains without neutral are reported per class only.",
            "Banking reviews are 97% negative; no banking-domain performance claim is made.",
            "MLS review labels are derived from star ratings (label noise).",
            "HARD is binary; its results are reported separately on negative/positive only.",
        ],
    }, indent=2, ensure_ascii=False), encoding="utf-8")

    # final weights at the top level (service loads model_dir directly); half precision if requested
    if a.save_fp16:
        model = model.half()
    model.save_pretrained(a.out, safe_serialization=True)
    tok.save_pretrained(a.out)
    print(json.dumps({"best_selection_macro_f1": best_f1, "best_step": best_step,
                      "validation_macro_f1": results["validation"]["overall_3class"]["macro_f1"],
                      "test_macro_f1": results["test"]["overall_3class"]["macro_f1"],
                      "test_by_language": {k: v["macro_f1"] for k, v in results["test"]["by_language_3class"].items()}},
                     indent=2))


if __name__ == "__main__":
    main()
