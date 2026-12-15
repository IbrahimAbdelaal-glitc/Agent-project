"""Production sentiment engine: fine-tuned multilingual transformer (Arabic + English, 3 classes).

* Loads the checkpoint in SENTIMENT_V2_MODEL_DIR once (thread-safe) and reuses it.
* Batch inference with dynamic padding; texts are lightly cleaned exactly as in training.
* Returns positive / neutral / negative with calibrated class probabilities (temperature scaling
  fitted on a selection holdout from the train split, see calibration.json).
* A prediction whose calibrated confidence is below the validated threshold is flagged
  "uncertain" and is NOT counted in the sentiment distribution: confidence is a signal, not proof.
* Unsupported input (empty, no Arabic/Latin letters, other scripts) is returned as "unsupported".
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from collections import Counter
from pathlib import Path
from typing import Any, Optional

import torch

from app.core.config import Settings, get_settings

from .service import MAX_TEXT_LENGTH, MAX_TEXTS_PER_CALL, SentimentUnavailableError

log = logging.getLogger(__name__)

LABELS = ["negative", "neutral", "positive"]


class ModelIntegrityError(ValueError):
    """Checkpoint problems we detect ourselves; the message never contains a filesystem path."""
ENGINE_NAME = "transformer_v2"


def _lang_and_clean(text: str):
    # Same cleaning/language rules as ml/sentiment/data_prep.py (imported lazily to keep app deps small)
    from ml.sentiment.data_prep import clean_text, script_language
    cleaned = clean_text(text)
    return cleaned, script_language(cleaned)


class TransformerSentimentService:
    engine = ENGINE_NAME

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()
        self.model_dir = Path(self.settings.sentiment_v2_model_dir)
        self._lock = threading.Lock()
        self._model = None
        self._tok = None
        self._temperature = 1.0
        self._threshold = 0.5
        self._load_error: Optional[str] = None
        self._checksums_verified = False
        self._loading = False
        self._load_seconds: Optional[float] = None

    # ------------------------------------------------------------ loading

    def _ensure_loaded(self) -> None:
        if self._model is not None:
            return
        with self._lock:
            if self._model is not None:
                return
            if not (self.model_dir / "config.json").exists():
                log.error("Sentiment v2 checkpoint not found in %s", self.model_dir)
                self._load_error = ("Sentiment model files not found. Set SENTIMENT_V2_MODEL_DIR to the "
                                    "installed checkpoint (see README: model installation).")
                raise SentimentUnavailableError(self._load_error)
            self._loading = True
            t_start = time.perf_counter()
            try:
                if getattr(self.settings, "sentiment_v2_verify_checksums", True):
                    self._verify_checksums()
                from transformers import AutoModelForSequenceClassification, AutoTokenizer
                tok = AutoTokenizer.from_pretrained(self.model_dir)
                # safetensors only (never unpickle); fp16-stored checkpoints are upcast for CPU inference
                model = AutoModelForSequenceClassification.from_pretrained(
                    self.model_dir, use_safetensors=True, dtype=torch.float32)
                model.eval()
                if [model.config.id2label[i] for i in range(3)] != LABELS:
                    raise ModelIntegrityError(f"Unexpected label order {model.config.id2label}")
                calib_file = self.model_dir / "calibration.json"
                if calib_file.exists():
                    calib = json.loads(calib_file.read_text(encoding="utf-8"))
                    self._temperature = float(calib.get("temperature", 1.0))
                    self._threshold = float(calib.get("low_confidence_threshold", 0.5))
            except SentimentUnavailableError:
                self._loading = False
                raise
            except Exception as exc:
                self._loading = False
                # details (paths, library messages) go to the server log only, never to API clients
                log.exception("Sentiment v2 load failed from %s", self.model_dir)
                detail = str(exc) if isinstance(exc, ModelIntegrityError) else f"{type(exc).__name__}; see server log"
                self._load_error = f"Failed to load the sentiment model ({detail})."
                raise SentimentUnavailableError(self._load_error) from exc
            self._tok, self._model, self._load_error = tok, model, None
            self._loading = False
            self._load_seconds = round(time.perf_counter() - t_start, 1)
            log.info("Sentiment v2 loaded: %s in %.1f s (checksums verified: %s, T=%.3f, threshold=%.2f)",
                     self.model_version(), self._load_seconds, self._checksums_verified,
                     self._temperature, self._threshold)
            log.debug("Sentiment v2 directory: %s", self.model_dir)

    def model_version(self) -> Optional[str]:
        """Run name of the installed checkpoint (from its training config; never a local path)."""
        cfg = self.model_dir / "training_config.json"
        try:
            out = json.loads(cfg.read_text(encoding="utf-8"))["args"]["out"]
            return str(out).replace("\\", "/").rstrip("/").split("/")[-1] or None
        except Exception:
            return None

    # files whose integrity matters for correct predictions
    _CHECKSUMMED = ("model.safetensors", "config.json", "tokenizer.json", "tokenizer_config.json", "calibration.json")

    def _verify_checksums(self) -> None:
        """If the checkpoint ships FILES_SHA256.json, refuse to load files that do not match it."""
        manifest_file = self.model_dir / "FILES_SHA256.json"
        if not manifest_file.exists():
            log.warning("No FILES_SHA256.json in the sentiment model directory; integrity not verified")
            return
        manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
        for name in self._CHECKSUMMED:
            if name not in manifest:
                continue
            path = self.model_dir / name
            if not path.exists():
                raise ModelIntegrityError(f"{name} listed in FILES_SHA256.json is missing")
            h = hashlib.sha256()
            with open(path, "rb") as fh:
                for block in iter(lambda: fh.read(1 << 20), b""):
                    h.update(block)
            if h.hexdigest() != manifest[name]["sha256"]:
                raise ModelIntegrityError(f"checksum mismatch for {name}")
        self._checksums_verified = True

    def model_card(self) -> Optional[dict[str, Any]]:
        path = self.model_dir / "model_card.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def evaluation_report(self) -> Optional[dict[str, Any]]:
        path = self.model_dir / "metrics.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def limitations(self, report: Optional[dict[str, Any]] = None) -> list[str]:
        report = report or self.evaluation_report() or {}
        by_lang = report.get("test_by_language_3class", {})
        items = []
        if by_lang:
            parts = [f"{k}: macro-F1 {v['macro_f1']:.2f}" for k, v in by_lang.items()]
            items.append("Held-out test results (3 classes) - " + ", ".join(parts) + ".")
        neutral = ((report.get("test_overall_3class") or {}).get("per_class") or {}).get("neutral")
        if neutral:
            items.append(f"Neutral is the weakest class (test F1 {neutral['f1']:.2f}, precision "
                         f"{neutral['precision']:.2f}): English negative/positive reviews are often called neutral.")
        items += [
            "Arabic and English only; other scripts are returned as 'unsupported'. Latin-script text is assumed to be English.",
            "Mixed opinions (e.g. good product, bad shipping) usually come out as 'neutral'; check the probabilities.",
            "Sarcasm and dialect slang are often misread.",
            "Only the first 128 tokens of a long comment are read.",
            "Low-confidence predictions are shown as 'uncertain' and excluded from the distribution.",
            "Research prototype: evaluated on held-out data only, not validated for production decisions.",
        ]
        return items

    def status(self) -> dict[str, Any]:
        report = self.evaluation_report() or {}
        return {
            "engine": ENGINE_NAME,
            "operational": self._model is not None,
            "loaded": self._model is not None,
            "weights_present": (self.model_dir / "config.json").exists(),
            "last_error": self._load_error,
            "checksums_verified": self._checksums_verified,
            "state": ("loaded" if self._model is not None else "loading" if self._loading
                      else "failed" if self._load_error else "not_loaded"),
            "load_seconds": self._load_seconds,
            "model_version": self.model_version(),
            "model": f"{report.get('base_model', 'multilingual transformer')} fine-tuned (3 classes)",
            "base_model": (self.model_card() or {}).get("base"),
            "labels": LABELS,
            "neutral_supported": True,
            "languages": ["arabic", "english"],
            "training_data": "MultiLingualSentiment (ar/en customer-facing domains) + SemEval-2017 Task 4 + HARD (capped)",
            "status_note": (self.model_card() or {}).get("status"),
            "test_metrics": report.get("test_overall_3class"),
            "test_by_language": {k: {"macro_f1": v["macro_f1"], "accuracy": v["accuracy"]}
                                 for k, v in report.get("test_by_language_3class", {}).items()},
            "calibration": report.get("calibration"),
            "limitations": self.limitations(report),
        }

    # ------------------------------------------------------------ inference

    def predict(self, texts: list[str], batch_size: int = 32) -> list[dict[str, Any]]:
        if not isinstance(texts, list):
            raise ValueError("texts must be a list of strings")
        if len(texts) > MAX_TEXTS_PER_CALL:
            raise ValueError(f"At most {MAX_TEXTS_PER_CALL} texts per request")
        self._ensure_loaded()

        results: list[dict[str, Any]] = []
        todo: list[tuple[int, str]] = []
        for i, raw in enumerate(texts):
            if not isinstance(raw, str) or not raw.strip():
                results.append(self._unsupported(raw, None, "empty or invalid text"))
                continue
            cleaned, lang = _lang_and_clean(raw[:MAX_TEXT_LENGTH])
            if lang is None:
                results.append(self._unsupported(raw, None, "no Arabic or English text detected"))
                continue
            results.append({"text": raw, "language": lang})
            todo.append((i, cleaned))

        order = sorted(range(len(todo)), key=lambda k: len(todo[k][1]))
        try:
            with torch.no_grad():
                for s in range(0, len(order), batch_size):
                    chunk = [todo[k] for k in order[s:s + batch_size]]
                    enc = self._tok([c[1] for c in chunk], truncation=True, max_length=128,
                                    padding=True, return_tensors="pt")
                    probs = torch.softmax(self._model(**enc).logits / self._temperature, dim=-1).numpy()
                    for (idx, _), p in zip(chunk, probs):
                        best = int(p.argmax())
                        conf = float(p[best])
                        uncertain = conf < self._threshold
                        results[idx].update(
                            label=LABELS[best],
                            probabilities={l: round(float(p[j]), 4) for j, l in enumerate(LABELS)},
                            confidence=round(conf, 4), low_confidence=uncertain, uncertain=uncertain,
                            supported=True, reason="below calibrated confidence threshold" if uncertain else None)
        except Exception as exc:
            log.exception("Sentiment inference failed")
            raise SentimentUnavailableError(f"Inference failed: {exc}") from exc
        return results

    @staticmethod
    def _unsupported(raw: Any, lang: Optional[str], reason: str) -> dict[str, Any]:
        return {"text": raw if isinstance(raw, str) else "", "language": lang, "label": "unsupported",
                "probabilities": None, "confidence": None, "low_confidence": False, "uncertain": False,
                "supported": False, "reason": reason}

    def analyze(self, texts: list[str]) -> dict[str, Any]:
        if not texts:
            return self._empty()
        preds = self.predict(texts)
        supported = [p for p in preds if p["supported"]]
        confident = [p for p in supported if not p["uncertain"]]
        counts = Counter(p["label"] for p in confident)
        n = len(confident)
        pct = {l: (round(counts.get(l, 0) / n * 100, 1) if n else None) for l in LABELS}
        avg_conf = round(sum(p["confidence"] for p in supported) / len(supported), 4) if supported else None
        if n:
            summary = (f"{n} confident predictions out of {len(preds)} comments: {pct['positive']}% positive, "
                       f"{pct['neutral']}% neutral, {pct['negative']}% negative"
                       f"{f'; {len(supported) - n} uncertain' if len(supported) > n else ''}.")
        else:
            summary = "No confident prediction (comments empty, unsupported or uncertain)."
        return {
            "engine": ENGINE_NAME,
            "total": len(preds),
            "analyzed": n,
            "uncertain": len(supported) - n,
            "unsupported": len(preds) - len(supported),
            "distribution": {l: counts.get(l, 0) for l in LABELS},
            "percentages": pct,
            "neutral_supported": True,
            "average_confidence": avg_conf,
            "low_confidence_count": len(supported) - n,
            "language_distribution": dict(Counter(p["language"] or "unsupported" for p in preds)),
            "confidence_threshold": self._threshold,
            "predictions": preds,
            "summary": summary,
        }

    @staticmethod
    def _empty() -> dict[str, Any]:
        return {"engine": ENGINE_NAME, "total": 0, "analyzed": 0, "uncertain": 0, "unsupported": 0,
                "distribution": {l: 0 for l in LABELS}, "percentages": {l: None for l in LABELS},
                "neutral_supported": True, "average_confidence": None, "low_confidence_count": 0,
                "language_distribution": {}, "predictions": [], "summary": "No comments to analyze."}
