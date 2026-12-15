r"""Measures the REAL sentiment model on this PC: load time, warm latency, memory, and the
predictions on the real Facebook/Instagram comments stored in data/marketmind.db.
Usage (from marketmind_backend/):  .venv\Scripts\python scripts\bench_sentiment.py
Writes reports/sentiment_bench_<date>.json. Reads the database read-only; sends nothing anywhere."""
from __future__ import annotations

import json
import platform
import sqlite3
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def rss_mb():
    try:
        import psutil
        return round(psutil.Process().memory_info().rss / 2**20, 1)
    except Exception:
        return None


def main() -> None:
    from app.core.config import get_settings
    from app.services.sentiment.service import get_sentiment_service
    out = {"run_at": datetime.now().isoformat(timespec="seconds"), "python": sys.version.split()[0],
           "machine": platform.platform(), "processor": platform.processor(), "rss_mb_before_load": rss_mb()}
    s = get_settings()
    svc = get_sentiment_service()
    t0 = time.perf_counter()
    first = svc.analyze(["warm up"])
    out["first_call_seconds_incl_load"] = round(time.perf_counter() - t0, 2)
    out["rss_mb_after_load"] = rss_mb()
    st = svc.status()
    out["status"] = {k: st.get(k) for k in ("engine", "model_version", "state", "load_seconds", "checksums_verified",
                                            "fallback_reason", "neutral_supported")}
    con = sqlite3.connect(f"file:{s.database_path}?mode=ro", uri=True)
    rows = con.execute("""SELECT c.id, p.platform, c.text FROM comments c JOIN posts p ON p.id=c.post_id
                          WHERE c.data_source='real' ORDER BY c.id""").fetchall()
    texts = [r[2] for r in rows]
    if texts:
        res = svc.analyze(texts)
        out["real_comments"] = [{"comment_id": r[0], "platform": r[1], "text": p["text"], "label": p["label"],
                                 "language": p.get("language"), "confidence": p.get("confidence"),
                                 "uncertain": p.get("uncertain"), "probabilities": p.get("probabilities")}
                                for r, p in zip(rows, res["predictions"])]
        out["real_summary"] = {k: res.get(k) for k in ("total", "analyzed", "uncertain", "distribution",
                                                       "language_distribution")}
    sample = (texts or ["This product is great", "الخدمة بطيئة جدا"]) * 4
    lat = []
    for t in sample[:32]:
        t0 = time.perf_counter(); svc.analyze([t]); lat.append((time.perf_counter() - t0) * 1000)
    t0 = time.perf_counter(); svc.analyze(sample[:32]); batch_ms = (time.perf_counter() - t0) * 1000
    out["warm_latency_ms_single"] = {"n": len(lat), "median": round(statistics.median(lat), 1),
                                     "p95": round(sorted(lat)[int(0.95 * (len(lat) - 1))], 1), "max": round(max(lat), 1)}
    out["warm_batch_32_ms_total"] = round(batch_ms, 1)
    out["rss_mb_after_inference"] = rss_mb()
    dest = ROOT / "reports" / f"sentiment_bench_{datetime.now():%Y%m%d}.json"
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: out[k] for k in ("first_call_seconds_incl_load", "warm_latency_ms_single", "status",
                                          "rss_mb_after_inference")}, indent=2))
    print("written:", dest)


if __name__ == "__main__":
    main()
