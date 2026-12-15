"""Model definition and sentence vectors, copied from the team's notebook.

Architecture (unchanged): mean GloVe-100 sentence vector -> Linear(100, 64)
-> ReLU -> Linear(64, 1) -> Sigmoid. Binary output: 1 = positive, 0 = negative.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable

import numpy as np
import torch
import torch.nn as nn

EMBEDDING_DIM = 100


class SentimentNN(nn.Module):
    def __init__(self) -> None:
        super().__init__()
        self.fc1 = nn.Linear(EMBEDDING_DIM, 64)
        self.relu = nn.ReLU()
        self.fc2 = nn.Linear(64, 1)
        self.sigmoid = nn.Sigmoid()

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        x = self.fc1(x)
        x = self.relu(x)
        x = self.fc2(x)
        return self.sigmoid(x)


def sentence_vector(sentence: str, word_vectors: Any) -> tuple[np.ndarray, int]:
    """Notebook's get_sentence_vector(), also returning how many words were found.

    The count lets the service reject texts with no known English words
    (e.g. Arabic), which the original code would silently score as a zero vector.
    """
    vectors = [word_vectors[w] for w in sentence.split() if w in word_vectors]
    if not vectors:
        return np.zeros(word_vectors.vector_size, dtype=np.float32), 0
    return np.mean(vectors, axis=0).astype(np.float32), len(vectors)


def sentence_matrix(sentences: Iterable[str], word_vectors: Any) -> np.ndarray:
    return np.array([sentence_vector(s, word_vectors)[0] for s in sentences], dtype=np.float32)


def load_glove(kv_path: str | None, gensim_name: str, allow_download: bool) -> Any:
    """Load GloVe vectors: a local KeyedVectors file (memory-mapped, fast) first,
    else gensim's downloader (slow first run, needs internet)."""
    from gensim.models import KeyedVectors

    if kv_path and Path(kv_path).exists():
        return KeyedVectors.load(kv_path, mmap="r")
    if not allow_download:
        raise FileNotFoundError(
            f"GloVe vectors not found at '{kv_path}'. Run scripts/prepare_glove.py "
            "or set SENTIMENT_ALLOW_DOWNLOAD=true."
        )
    import gensim.downloader as api

    return api.load(gensim_name)
