"""Recurring-term extraction for Arabic and English comments (engine-independent)."""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from .preprocessing import get_stop_words

# Small Arabic stop-word list (MSA + common Egyptian/Gulf function words).
ARABIC_STOP = set("""
في من على الى إلى عن مع هذا هذه ذلك تلك التي الذي اللي هو هي هم انا أنا انت أنت احنا نحن كان كانت يكون
ما لا لم لن قد كل بعض او أو ثم بس لكن لان لأن عشان علشان جدا جدًا اوي أوي كمان برضه يا و ف ب ل ال
مش مو ليس هل ده دي دا ايه إيه فيه فيها عند عندي عنده بعد قبل حتى اذا إذا لو كده كدا
""".split())
_TOKEN = re.compile(r"[A-Za-z]{3,}|[ء-ي]{3,}")


def keywords(texts: list[str], top_n: int = 8) -> list[dict[str, Any]]:
    stop = get_stop_words() | ARABIC_STOP
    counter: Counter[str] = Counter()
    for t in texts:
        words = {w.lower() for w in _TOKEN.findall(t or "")}
        counter.update(w for w in words if w not in stop and w != "user" and w != "http")
    return [{"term": w, "comments": c} for w, c in counter.most_common(top_n) if c > 1]
