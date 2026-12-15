"""Re-create the sentiment model weights from the team's notebook pipeline.

Why this exists: the notebook trained the model in memory and never saved it,
so no weights file was delivered. This script repeats the same pipeline and
saves weights + metrics for two profiles:
  * original: the notebook's exact schedule -> sentiment_nn_original.pt / metrics_original.json
  * extended: same model/features/data/split, mini-batch training with early
    stopping on a validation split -> sentiment_nn.pt / metrics.json (default)

Usage (from marketmind_backend/):
    python scripts/train_sentiment.py --dataset path/to/IMDB_Dataset.csv
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core.config import get_settings  # noqa: E402
from app.services.sentiment.model import load_glove  # noqa: E402
from app.services.sentiment.training import train_and_evaluate  # noqa: E402


def main() -> None:
    settings = get_settings()
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", default=settings.sentiment_dataset_path)
    parser.add_argument("--out", default=str(Path(settings.sentiment_model_path).parent))
    parser.add_argument("--profile", choices=["original", "extended", "both"], default="both",
                        help="original = exact notebook schedule (saved as *_original); "
                             "extended = same model, mini-batch + early stopping (default deployed weights)")
    args = parser.parse_args()

    vectors = load_glove(settings.glove_kv_path, settings.glove_gensim_name, allow_download=True)
    profiles = ["original", "extended"] if args.profile == "both" else [args.profile]
    for profile in profiles:
        report = train_and_evaluate(args.dataset, vectors, args.out, profile)
        print(json.dumps({"profile": profile, "test": report["test_metrics"]["accuracy"],
                          "test_without_duplicates": report["test_metrics_without_cross_split_duplicates"]["accuracy"],
                          "selection": report["model_selection"]}, indent=2))


if __name__ == "__main__":
    main()
