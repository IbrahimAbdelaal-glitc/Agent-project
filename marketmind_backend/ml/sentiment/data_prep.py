"""Reproducible bilingual (Arabic/English) 3-class sentiment dataset preparation.

Sources (see ml/sentiment/README.md for licenses and terms):
  * clapAI/MultiLingualSentiment (Hugging Face, Apache-2.0): primary, 3 classes, filtered to ar/en and
    customer-facing domains.
  * SemEval-2017 Task 4A tweets via Cardiff NLP mirrors (TweetEval = English, XLM-T = Arabic), 3 classes.
  * HARD balanced hotel reviews (Arabic, binary). Labels stay binary; neutral is never invented.

Pipeline order (dedup BEFORE splitting, so near-identical texts never straddle splits):
  load -> normalise schema -> map labels -> validate language -> clean -> remove empty/invalid ->
  exact + near-duplicate grouping -> drop conflicting-label groups -> split (official test splits kept;
  HARD grouped by hotel) -> remove train/val rows whose dedup key appears in any test set -> report.

Usage:
    python -m ml.sentiment.data_prep --mls-dir <dir with mls_*.parquet> --semeval-dir <dir> \
        --hard-file <balanced-reviews.txt> --out data/sentiment_v2
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import unicodedata
from pathlib import Path

import numpy as np
import pandas as pd

LABELS = ["negative", "neutral", "positive"]
LABEL2ID = {l: i for i, l in enumerate(LABELS)}

# MLS domains, exactly as named in the dataset (verified via the HF statistics API on 2026-12-03;
# names are .strip()-ed because "restaurant reviews " carries a trailing space).
# KEEP = customer-facing feedback relevant to marketing; everything else is dropped and reported.
RELEVANT_DOMAINS = {
    "amazon reviews", "products reviews", "reviews (app, products)", "app reviews", "gpt reviews",
    "company reviews", "organization reviews", "places reviews", "restaurant reviews", "hotel reviews",
    "airlines reviews", "banking reviews", "tweets",
    # Arabic 100K Reviews compilation: hotels, books, movies, products, airlines (mostly customer reviews)
    "reviews (hotels, books, movies, products and a few airlines)",
}
# Explicitly excluded (reported): movie reviews, books reviews, emotion (emotion labels, not sentiment),
# finance, finance news, company news, education, courses reviews, employee reviews, media posts,
# general (reviews, ...), "products reviews, films reviews, wiki", "22 domains" (unspecified mix).

_ARABIC = re.compile(r"[؀-ۿݐ-ݿﭐ-﷿ﹰ-﻿]")
_LATIN = re.compile(r"[A-Za-z]")
_URL = re.compile(r"https?://\S+|www\.\S+")
_MENTION = re.compile(r"@\w+")
_DIACRITICS = re.compile(r"[ً-ْٰـ]")  # harakat + tatweel
_REPEAT = re.compile(r"(.)\1{2,}")
_NON_WORD = re.compile(r"[^\w\s]", re.UNICODE)
_SPACES = re.compile(r"\s+")


def script_language(text: str) -> str | None:
    """'ar' / 'en' by script share; None when neither dominates (mixed or other scripts)."""
    ar = len(_ARABIC.findall(text))
    la = len(_LATIN.findall(text))
    if ar + la == 0:
        return None
    if ar / (ar + la) >= 0.6:
        return "ar"
    if la / (ar + la) >= 0.9:
        return "en"
    return None


def clean_text(text: str) -> str:
    """Light cleaning for model input: keeps wording, anonymises handles/URLs like TweetEval."""
    text = unicodedata.normalize("NFKC", str(text))
    text = _URL.sub("http", text)
    text = _MENTION.sub("@user", text)
    text = re.sub(r"<[^>]+>", " ", text)
    return _SPACES.sub(" ", text).strip()


def dedup_key(text: str) -> str:
    """Aggressive normalisation for duplicate detection only (never fed to the model)."""
    t = unicodedata.normalize("NFKC", text).lower()
    t = _URL.sub(" ", t)
    t = _MENTION.sub(" ", t)
    t = re.sub(r"\brt\b", " ", t)
    t = _DIACRITICS.sub("", t)
    t = re.sub("[إأآٱ]", "ا", t).replace("ى", "ي").replace("ة", "ه")
    t = _REPEAT.sub(r"\1\1", t)
    t = _NON_WORD.sub(" ", t)
    return _SPACES.sub(" ", t).strip()


def near_key(key: str) -> str:
    """Near-duplicate key: digits removed, first 25 tokens (catches truncations / small edits)."""
    toks = re.sub(r"\d+", "", key).split()
    return hashlib.md5(" ".join(toks[:25]).encode()).hexdigest()


# ---------------------------------------------------------------- loaders

def load_mls(mls_dir: Path, report: dict) -> pd.DataFrame:
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    frames, raw = [], []
    split_files = {"train": sorted(mls_dir.glob("mls_train_*.parquet")),
                   "validation": [mls_dir / "mls_validation.parquet"], "test": [mls_dir / "mls_test.parquet"]}
    if not split_files["train"]:
        raise FileNotFoundError(f"No mls_train_*.parquet in {mls_dir}")
    for split, files in split_files.items():
        for f in files:
            if not f.exists():
                raise FileNotFoundError(f"Missing {f}. Run download_marketmind_v2.bat first.")
            # stream row groups and keep only ar/en rows: the shards mix ~100 languages (7 GB RAM limit)
            for batch in pq.ParquetFile(f).iter_batches(
                    batch_size=50_000, columns=["text", "label", "source", "domain", "language"]):
                batch = batch.filter(pc.is_in(batch.column("language"), value_set=pa.array(["ar", "en"])))
                if not batch.num_rows:
                    continue
                part = batch.to_pandas()
                part["domain"] = part["domain"].str.strip()
                part["label"] = part["label"].str.lower().str.strip()
                raw.append(part[["language", "domain", "source"]])
                part = part[part["domain"].str.lower().isin(RELEVANT_DOMAINS)]
                part["orig_split"] = split
                frames.append(part)
    meta = pd.concat(raw, ignore_index=True)
    del raw
    report["mls_raw_ar_en"] = int(len(meta))
    report["mls_domains_ar_en"] = meta.groupby(["language", "domain"]).size().unstack(0, fill_value=0).to_dict()
    report["mls_sources_ar_en"] = meta.groupby(["language", "source"]).size().unstack(0, fill_value=0).to_dict()
    dropped = meta[~meta["domain"].str.lower().isin(RELEVANT_DOMAINS)]
    report["mls_dropped_irrelevant_domains"] = (
        dropped.groupby(["language", "domain"]).size().reset_index(name="n").to_dict("records"))
    del meta, dropped
    df = pd.concat(frames, ignore_index=True)
    frames.clear()
    df["dataset"] = "mls"
    df["label_scheme"] = "3class"
    df["group"] = df["source"]
    return df


def load_semeval(semeval_dir: Path) -> pd.DataFrame:
    """TweetEval (en) / XLM-T (ar) label files: 0=negative 1=neutral 2=positive (mapping.txt checked)."""
    mapping = {0: "negative", 1: "neutral", 2: "positive"}
    rows = []
    for lang, name in (("en", "semeval2017_en_tweeteval"), ("ar", "semeval2017_ar_xlmt")):
        for split, orig in (("train", "train"), ("val", "validation"), ("test", "test")):
            texts = (semeval_dir / f"{lang}_{split}_text.txt").read_text(encoding="utf-8").splitlines()
            labels = (semeval_dir / f"{lang}_{split}_labels.txt").read_text(encoding="utf-8").split()
            if len(texts) != len(labels):
                raise ValueError(f"SemEval {lang}/{split}: {len(texts)} texts vs {len(labels)} labels")
            for t, l in zip(texts, labels):
                rows.append({"text": t, "label": mapping[int(l)], "source": name, "domain": "tweets",
                             "language": lang, "orig_split": orig})
    df = pd.DataFrame(rows)
    df["dataset"] = "semeval2017"
    df["label_scheme"] = "3class"
    df["group"] = df["source"]
    return df


def load_hard(hard_file: Path) -> pd.DataFrame:
    """HARD balanced: ratings 1-2 -> negative, 4-5 -> positive. Binary; no neutral exists here."""
    d = pd.read_csv(hard_file, sep="\t", encoding="utf-16")
    d = d[d["rating"].isin([1, 2, 4, 5])]
    return pd.DataFrame({
        "text": d["review"].astype(str),
        "label": d["rating"].map(lambda r: "negative" if r <= 2 else "positive"),
        "source": "hard_balanced", "domain": "hotel reviews", "language": "ar",
        "orig_split": None, "dataset": "hard", "label_scheme": "binary",
        "group": "hotel:" + d["Hotel name"].astype(str),
    })


# ---------------------------------------------------------------- pipeline

def assign_hard_splits(df: pd.DataFrame, seed: int = 42) -> pd.Series:
    """Hotel-grouped 80/10/10 split so reviews of one hotel never appear in two splits."""
    groups = pd.Series(df["group"].unique()).sample(frac=1.0, random_state=seed).tolist()
    n = len(groups)
    test_g, val_g = set(groups[: n // 10]), set(groups[n // 10: n // 5])
    return df["group"].map(lambda g: "test" if g in test_g else "validation" if g in val_g else "train")


def prepare(mls_dir: Path | None, semeval_dir: Path, hard_file: Path | None, out: Path) -> dict:
    report: dict = {}
    parts = [load_semeval(semeval_dir)]
    if mls_dir:
        parts.append(load_mls(mls_dir, report))
    if hard_file:
        parts.append(load_hard(hard_file))
    df = pd.concat(parts, ignore_index=True)
    report["loaded"] = df.groupby(["dataset", "language"]).size().reset_index(name="n").to_dict("records")

    # labels
    bad_label = ~df["label"].isin(LABELS)
    report["invalid_labels_removed"] = int(bad_label.sum())
    df = df[~bad_label]

    # cleaning + empty/invalid
    # chunked: clean text, digests of the normalised keys, detected script (bounded memory, same semantics)
    import pyarrow as pa
    cols: dict[str, list] = {"text": [], "key": [], "near": [], "detected_lang": []}
    short: list[bool] = []
    for i in range(0, len(df), 50_000):
        cleaned = [clean_text(str(t)) for t in df["text"].iloc[i:i + 50_000].tolist()]
        ks = [dedup_key(t) for t in cleaned]
        short.extend(len(k) < 3 for k in ks)
        cols["near"].append(pa.array([near_key(k) for k in ks], pa.string()))
        cols["key"].append(pa.array([hashlib.md5(k.encode()).hexdigest() for k in ks], pa.string()))
        cols["detected_lang"].append(pa.array([script_language(t) for t in cleaned], pa.string()))
        cols["text"].append(pa.array(cleaned, pa.large_string()))
        del cleaned, ks
    for name, chunks in cols.items():
        df[name] = pd.Series(pd.arrays.ArrowExtensionArray(pa.chunked_array(chunks)), index=df.index).astype("str")
    del cols
    too_short = np.array(short)
    report["empty_or_too_short_removed"] = int(too_short.sum())
    df = df[~too_short]

    # language validation against declared language
    mismatch = df["detected_lang"] != df["language"]
    report["language_mismatch_removed"] = df[mismatch].groupby(["dataset", "language"]).size().reset_index(
        name="n").to_dict("records")
    df = df[~mismatch].copy()

    # exact duplicates and conflicting labels (by normalised key, across ALL datasets and splits)
    labels_per_near = df.groupby("near")["label"].nunique()
    conflicting = set(labels_per_near[labels_per_near > 1].index)
    report["conflicting_label_rows_removed"] = int(df["near"].isin(conflicting).sum())
    report["conflicting_removed_by_dataset_split_language"] = (
        df[df["near"].isin(conflicting)].groupby(["dataset", "orig_split", "language"], dropna=False).size()
        .reset_index(name="n").to_dict("records"))
    report["conflicting_label_groups"] = len(conflicting)
    df = df[~df["near"].isin(conflicting)].copy()

    # HARD has no official split
    hard = df["dataset"] == "hard"
    df.loc[hard, "orig_split"] = assign_hard_splits(df[hard])

    # keep one row per near-duplicate group; prefer the test copy (test sets stay intact)
    order = {"test": 0, "validation": 1, "train": 2}
    df["_o"] = df["orig_split"].map(order)
    before = len(df)
    exact_dups = int(df.duplicated("key").sum())
    dup_mask = df.sort_values(["_o"], kind="stable").duplicated("near", keep="first")
    report["duplicates_removed_by_dataset_split_language"] = (
        df.loc[dup_mask[dup_mask].index].groupby(["dataset", "orig_split", "language"]).size()
        .reset_index(name="n").to_dict("records"))
    df = df.sort_values(["_o"], kind="stable").drop_duplicates("near", keep="first").drop(columns="_o")
    # leakage audit (must all be 0)
    per_near = df.groupby("near")["orig_split"].nunique()
    per_key = df.groupby("key")["orig_split"].nunique()
    hard_rows = df[df["dataset"] == "hard"]
    report["leakage_audit"] = {
        "near_duplicate_groups_in_more_than_one_split": int((per_near > 1).sum()),
        "exact_text_keys_in_more_than_one_split": int((per_key > 1).sum()),
        "hard_hotels_in_more_than_one_split": int((hard_rows.groupby("group")["orig_split"].nunique() > 1).sum()),
        "rule": "one row per near-duplicate group across ALL datasets/splits; test copy preferred",
    }
    report["hard_label_check"] = {
        "labels": sorted(hard_rows["label"].unique().tolist()),
        "label_scheme": sorted(hard_rows["label_scheme"].unique().tolist()),
        "neutral_rows": int((hard_rows["label"] == "neutral").sum()),
    }
    report["exact_duplicates"] = exact_dups
    report["duplicates_removed_total_exact_plus_near"] = before - len(df)
    # (one row per near key also guarantees no cross-split leakage)

    df = df.rename(columns={"orig_split": "split"})
    df["label_id"] = df["label"].map(LABEL2ID)
    out.mkdir(parents=True, exist_ok=True)
    cols = ["text", "label", "label_id", "language", "dataset", "source", "domain", "label_scheme", "group", "split"]
    df[cols].to_parquet(out / "all_clean.parquet", index=False)

    dist = lambda by: df.groupby(by).size().reset_index(name="n").to_dict("records")  # noqa: E731
    report["final_rows"] = int(len(df))
    report["class_distribution"] = dist(["split", "language", "label"])
    report["dataset_distribution"] = dist(["split", "dataset", "language"])
    report["domain_distribution"] = dist(["language", "domain"])
    (out / "prep_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    return report


def build_training_subset(clean: pd.DataFrame, per_lang_label: int, hard_cap_share: float,
                          per_source_cap: int, seed: int = 42) -> pd.DataFrame:
    """Balanced CPU-sized train subset: equal language x label cells, per-source cap,
    HARD limited to a share of Arabic negatives/positives so it cannot dominate."""
    tr = clean[clean["split"] == "train"]
    parts = []
    for lang in ("ar", "en"):
        for label in LABELS:
            cell = tr[(tr["language"] == lang) & (tr["label"] == label)]
            if cell.empty:
                continue
            hard = cell[cell["dataset"] == "hard"]
            other = cell[cell["dataset"] != "hard"]
            n_hard = min(len(hard), int(per_lang_label * hard_cap_share))
            # per-source cap keeps any single source from dominating a cell
            # explicit loop (pandas 3 groupby.apply drops the grouping column); same order, same draws
            other = pd.concat([g.sample(min(len(g), per_source_cap), random_state=seed)
                               for _, g in other.groupby("source", sort=True)])
            n_other = min(len(other), per_lang_label - n_hard)
            parts.append(other.sample(n_other, random_state=seed))
            if n_hard:
                parts.append(hard.sample(n_hard, random_state=seed))
    return pd.concat(parts).sample(frac=1.0, random_state=seed).reset_index(drop=True)


def subset_report(clean: pd.DataFrame, subset: pd.DataFrame) -> dict:
    """Exact counts the user reviews BEFORE training (per split, language, label, domain, source)."""
    def cnt(df, by):
        return df.groupby(by).size().reset_index(name="n").to_dict("records")
    evals = clean[clean["split"].isin(["validation", "test"])]
    return {
        "training_subset": {"rows": int(len(subset)),
                            "by_language_label": cnt(subset, ["language", "label"]),
                            "by_language_dataset": cnt(subset, ["language", "dataset"]),
                            "by_language_domain": cnt(subset, ["language", "domain"]),
                            "by_language_source": cnt(subset, ["language", "source"])},
        "all_clean_by_split_language_label": cnt(clean, ["split", "language", "label"]),
        "validation_test_by_split_language_dataset": cnt(evals, ["split", "language", "dataset"]),
        "validation_test_by_split_language_domain": cnt(evals, ["split", "language", "domain"]),
        "validation_test_by_split_language_source": cnt(evals, ["split", "language", "source"]),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mls-dir", type=Path)
    ap.add_argument("--semeval-dir", type=Path, required=True)
    ap.add_argument("--hard-file", type=Path)
    ap.add_argument("--out", type=Path, default=Path("data/sentiment_v2"))
    ap.add_argument("--per-lang-label", type=int, default=4000)
    ap.add_argument("--hard-share", type=float, default=0.25)
    ap.add_argument("--per-source-cap", type=int, default=3000)
    a = ap.parse_args()
    rep = prepare(a.mls_dir, a.semeval_dir, a.hard_file, a.out)
    clean = pd.read_parquet(a.out / "all_clean.parquet")
    subset = build_training_subset(clean, a.per_lang_label, a.hard_share, a.per_source_cap)
    sub_rep = subset_report(clean, subset)
    (a.out / "subset_report.json").write_text(json.dumps(sub_rep, indent=2, ensure_ascii=False), encoding="utf-8")
    print("Wrote prep_report.json and subset_report.json - review them before training (nothing was trained).")
    print(json.dumps({k: rep[k] for k in ("final_rows", "exact_duplicates", "duplicates_removed_total_exact_plus_near",
                                          "conflicting_label_rows_removed", "empty_or_too_short_removed")}, indent=2))


if __name__ == "__main__":
    main()
