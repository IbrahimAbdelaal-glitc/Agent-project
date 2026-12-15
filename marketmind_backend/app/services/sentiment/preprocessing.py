"""Text preprocessing, copied from the team's sentiment notebook (nlp_project.ipynb).

The original cell was:

    stop_words = set(stopwords.words('english'))

    def clean_text(text):
        text = text.lower()
        text = re.sub(r'<.*?>', '', text)
        text = re.sub(r'[^a-zA-Z\\s]', '', text)
        words = text.split()
        words = [word for word in words if word not in stop_words]
        return " ".join(words)

The NLTK English stop-word list is bundled in stopwords_en.txt (198 words,
exported from nltk.corpus.stopwords) so inference does not need an NLTK
download at runtime. The cleaning steps are unchanged.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

_STOPWORDS_FILE = Path(__file__).with_name("stopwords_en.txt")
_HTML_TAG = re.compile(r"<.*?>")
_NON_LETTERS = re.compile(r"[^a-zA-Z\s]")


@lru_cache(maxsize=1)
def get_stop_words() -> frozenset[str]:
    words = _STOPWORDS_FILE.read_text(encoding="utf-8").split()
    return frozenset(words)


def clean_text(text: str) -> str:
    """Identical behaviour to the notebook's clean_text()."""
    stop_words = get_stop_words()
    text = text.lower()
    text = _HTML_TAG.sub("", text)
    text = _NON_LETTERS.sub("", text)
    words = text.split()
    words = [word for word in words if word not in stop_words]
    return " ".join(words)
