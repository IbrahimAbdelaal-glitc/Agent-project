"""Sentiment service: wraps the team's GloVe + SentimentNN model for Agent 3.

* Loads GloVe and the weights once (thread-safe lazy singleton).
* Applies the original clean_text() preprocessing.
* Returns positive / negative only. The model has no neutral class, so
  neutral is reported as unsupported instead of being invented.
* Texts with no known English words (e.g. Arabic) are marked "unsupported";
  the original code would have scored them from a zero vector.
"""

from __future__ import annotations

import json
import logging
import threading
from collections import Counter
from pathlib import Path
from typing import Any, Optional

import numpy as np
import torch

from app.core.config import Settings, get_settings

from .model import SentimentNN, load_glove, sentence_vector
from .preprocessing import clean_text, get_stop_words

log = logging.getLogger(__name__)

MAX_TEXTS_PER_CALL = 500
MAX_TEXT_LENGTH = 5000
LOW_CONFIDENCE_THRESHOLD = 0.60  # max(p, 1-p) below this is flagged, not relabelled


class SentimentUnavailableError(RuntimeError):
    """Model files or embeddings are missing; inference is not operational."""


class SentimentService:
    """GloVe baseline (team notebook). Kept as a rollback option: SENTIMENT_ENGINE=glove_baseline."""
    engine = "glove_baseline"
    fallback_reason: Optional[str] = None

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()
        self._lock = threading.Lock()
        self._model: Optional[SentimentNN] = None
        self._vectors: Any = None
        self._load_error: Optional[str] = None

    # ---------- loading ----------

    def _ensure_loaded(self) -> None:
        if self._model is not None:
            return
        with self._lock:
            if self._model is not None:
                return
            weights = Path(self.settings.sentiment_model_path)
            if not weights.exists():
                log.error("Baseline sentiment weights not found at %s", weights)
                self._load_error = ("Baseline model weights not found (SENTIMENT_MODEL_PATH). Run "
                                    "scripts/train_sentiment.py (the original notebook never saved its trained model).")
                raise SentimentUnavailableError(self._load_error)
            try:
                vectors = load_glove(
                    self.settings.glove_kv_path,
                    self.settings.glove_gensim_name,
                    self.settings.sentiment_allow_download,
                )
                model = SentimentNN()
                model.load_state_dict(torch.load(weights, map_location="cpu", weights_only=True))
                model.eval()
            except FileNotFoundError as exc:
                log.error("Baseline sentiment file missing: %s", exc)
                self._load_error = "Baseline GloVe embeddings not found (GLOVE_KV_PATH); see server log."
                raise SentimentUnavailableError(self._load_error) from exc
            except Exception as exc:  # corrupted files, version mismatch
                log.exception("Sentiment model load failed")
                self._load_error = f"Failed to load the baseline sentiment model ({type(exc).__name__}); see server log."
                raise SentimentUnavailableError(self._load_error) from exc
            self._vectors, self._model, self._load_error = vectors, model, None
            log.info("Sentiment model loaded")

    def evaluation_report(self) -> Optional[dict[str, Any]]:
        path = Path(self.settings.sentiment_metrics_path)
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def status(self) -> dict[str, Any]:
        weights_present = Path(self.settings.sentiment_model_path).exists()
        glove_present = Path(self.settings.glove_kv_path).exists()
        report = self.evaluation_report() or {}
        return {
            "engine": self.engine,
            "fallback_reason": self.fallback_reason,
            "operational": self._model is not None,
            "loaded": self._model is not None,
            "weights_present": weights_present,
            "embeddings_present": glove_present or self.settings.sentiment_allow_download,
            "last_error": self._load_error,
            "model": "GloVe-100 mean vector + SentimentNN (team notebook nlp_project.ipynb)",
            "labels": ["positive", "negative"],
            "neutral_supported": False,
            "languages": ["english"],
            "training_data": "IMDB 50K movie reviews (English)",
            "test_metrics": report.get("test_metrics"),
            "limitations": self.limitations(report),
        }

    @staticmethod
    def limitations(report: Optional[dict[str, Any]] = None) -> list[str]:
        acc = (report or {}).get("test_metrics", {}).get("accuracy")
        items = [
            "Binary model: it predicts positive or negative only; it cannot detect neutral comments.",
            "English only: Arabic or other non-English comments are returned as 'unsupported'.",
            "Trained on movie reviews (IMDB), not marketing comments, so domain shift is expected.",
            "Averaged word vectors ignore word order and negation (\"not good\" ~ \"good\").",
        ]
        if acc is not None:
            items.insert(0, f"Held-out test accuracy of the reproduced model: {acc:.1%}.")
        return items

    # ---------- inference ----------

    def predict(self, texts: list[str]) -> list[dict[str, Any]]:
        if not isinstance(texts, list):
            raise ValueError("texts must be a list of strings")
        if len(texts) > MAX_TEXTS_PER_CALL:
            raise ValueError(f"At most {MAX_TEXTS_PER_CALL} texts per request")
        self._ensure_loaded()

        results: list[dict[str, Any]] = []
        vectors, indices = [], []
        for i, raw in enumerate(texts):
            if not isinstance(raw, str) or not raw.strip():
                results.append(self._unsupported(raw, "empty text"))
                continue
            text = raw[:MAX_TEXT_LENGTH]
            cleaned = clean_text(text)
            vec, known = sentence_vector(cleaned, self._vectors)
            if known == 0:
                results.append(self._unsupported(raw, "no known English words (unsupported language or empty after cleaning)"))
                continue
            results.append({"text": raw, "cleaned_tokens": known})
            vectors.append(vec)
            indices.append(i)

        if vectors:
            with torch.no_grad():
                probs = self._model(torch.from_numpy(np.stack(vectors))).numpy().ravel()
            for idx, p in zip(indices, probs):
                p = float(p)
                label = "positive" if p >= 0.5 else "negative"
                confidence = max(p, 1 - p)
                results[idx].update(
                    label=label,
                    positive_probability=round(p, 4),
                    confidence=round(confidence, 4),
                    low_confidence=confidence < LOW_CONFIDENCE_THRESHOLD,
                    supported=True,
                    reason=None,
                )
        return results

    @staticmethod
    def _unsupported(raw: Any, reason: str) -> dict[str, Any]:
        return {
            "text": raw if isinstance(raw, str) else "",
            "label": "unsupported",
            "positive_probability": None,
            "confidence": None,
            "low_confidence": False,
            "supported": False,
            "cleaned_tokens": 0,
            "reason": reason,
        }

    def analyze(self, texts: list[str]) -> dict[str, Any]:
        """Predictions + distribution + summary statistics for a batch."""
        if not texts:
            return {
                "total": 0, "analyzed": 0, "unsupported": 0,
                "distribution": {"positive": 0, "negative": 0, "neutral": None},
                "percentages": {"positive": None, "negative": None},
                "neutral_supported": False, "average_confidence": None,
                "low_confidence_count": 0, "predictions": [],
                "summary": "No comments to analyze.",
            }
        preds = self.predict(texts)
        supported = [p for p in preds if p["supported"]]
        counts = Counter(p["label"] for p in supported)
        n = len(supported)
        avg_conf = round(sum(p["confidence"] for p in supported) / n, 4) if n else None
        pct = {k: (round(counts.get(k, 0) / n * 100, 1) if n else None) for k in ("positive", "negative")}
        if n:
            summary = (f"{n} of {len(preds)} comments analyzed: {pct['positive']}% positive, "
                       f"{pct['negative']}% negative (binary model, no neutral class).")
        else:
            summary = "No comment could be analyzed (all empty or in an unsupported language)."
        return {
            "engine": self.engine,
            "total": len(preds),
            "analyzed": n,
            "uncertain": 0,
            "unsupported": len(preds) - n,
            "language_distribution": {"en": n, "unsupported": len(preds) - n},
            "distribution": {"positive": counts.get("positive", 0), "negative": counts.get("negative", 0), "neutral": None},
            "percentages": pct,
            "neutral_supported": False,
            "average_confidence": avg_conf,
            "low_confidence_count": sum(1 for p in supported if p["low_confidence"]),
            "predictions": preds,
            "summary": summary,
        }


def keywords(texts: list[str], top_n: int = 8) -> list[dict[str, Any]]:
    """Recurring words across texts, using the same cleaning and stop words."""
    stop = get_stop_words()
    counter: Counter[str] = Counter()
    for t in texts:
        words = {w for w in clean_text(t or "").split() if len(w) > 2 and w not in stop}
        counter.update(words)  # count each word once per comment
    return [{"term": w, "comments": c} for w, c in counter.most_common(top_n) if c > 1]


_service = None
_service_lock = threading.Lock()


def get_sentiment_service():
    """Engine chosen by SENTIMENT_ENGINE: transformer_v2 (default) or glove_baseline (rollback)."""
    global _service
    if _service is None:
        with _service_lock:
            if _service is None:
                settings = get_settings()
                if settings.sentiment_engine not in {"transformer_v2", "glove_baseline"}:
                    raise ValueError(f"SENTIMENT_ENGINE must be 'transformer_v2' or 'glove_baseline', "
                                     f"got {settings.sentiment_engine!r}")
                if settings.sentiment_engine == "glove_baseline":
                    _service = SentimentService()
                else:
                    from .transformer_service import TransformerSentimentService
                    candidate = TransformerSentimentService(settings)
                    if (candidate.model_dir / "config.json").exists():
                        _service = candidate
                    else:
                        log.warning("SENTIMENT_ENGINE=transformer_v2 but no checkpoint in %s; "
                                    "falling back to the GloVe baseline (reported in /api/sentiment/status)",
                                    candidate.model_dir)
                        _service = SentimentService()
                        _service.fallback_reason = ("transformer_v2 checkpoint missing at SENTIMENT_V2_MODEL_DIR; "
                                                    "using the GloVe baseline")
    return _service


def reset_sentiment_service() -> None:
    global _service
    _service = None
