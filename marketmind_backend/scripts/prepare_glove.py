"""Download GloVe-100 once and save it as a memory-mappable KeyedVectors file.

The sentiment service then loads it in about a second instead of re-parsing the
128 MB download on every start. Needs internet the first time.

Usage (from marketmind_backend/):  python scripts/prepare_glove.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core.config import get_settings  # noqa: E402


def main() -> None:
    import gensim.downloader as api

    settings = get_settings()
    target = Path(settings.glove_kv_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    vectors = api.load(settings.glove_gensim_name)
    vectors.save(str(target))
    print(f"Saved {len(vectors.key_to_index)} vectors to {target}")


if __name__ == "__main__":
    main()
