"""Approved base models for the Arabic/English sentiment classifier.

Every entry is pinned to an exact Hugging Face commit and lists the SHA-256 of every file we use,
verified on 2026-12-03 from the Hugging Face API (LFS files) or by hashing the file at that commit
(small files). Only safetensors weights are allowed: pickle-based pytorch_model.bin files are never
downloaded or loaded.

Switching the trained model never changes the sentiment service API: the service only reads a
standard Hugging Face sequence-classification checkpoint + calibration.json from
SENTIMENT_V2_MODEL_DIR.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

CANDIDATES: dict[str, dict] = {
    "xlm-roberta-base": {
        "approved": True,
        "role": "primary (GPU / Colab)",
        "repo": "FacebookAI/xlm-roberta-base",
        "revision": "e73636d4f797dec63c3081bb6ed5c7b0bb3f2089",
        "license": "MIT (model card metadata 'license: mit' and HF tag license:mit at the pinned revision)",
        "weights": "model.safetensors",
        "files": {
            "config.json": (615, "d66ed8cd4f2a93b358c245e50736fa389ed4f35c0bae7aad0b32abb20c62b579"),
            "sentencepiece.bpe.model": (5069051, "cfc8146abe2a0488e9e2a0c56de7952f7c11ab059eca145a0a727afce0db2865"),
            "tokenizer.json": (9096718, "a898ea75433890f6610f4e470b8ebeb0c21dce5c8dd61f892eb09eb5919d2e2c"),
            "tokenizer_config.json": (25, "994f46754c5bf4014f1aa92d34b1374319c3a6b3f702105cd5b742beaecd18ce"),
            "model.safetensors": (1115567652, "6fd4797bc397c3b8b55d6bb5740366b57e6a3ce91c04c77f22aafc0c128e6feb"),
        },
        # 2 CPU cores / 7 GB RAM: full fine-tuning runs out of memory; frozen word embeddings fit (4.8 GB peak)
        "defaults": {"freeze_embeddings": True, "max_len": 128, "lr": 3e-5, "batch": 32},
        "measured_cpu": {"train_step_s_batch32x64": 5.38, "inference_ms_per_comment": 55.2, "peak_rss_gb": 4.82},
    },
    "multilingual-e5-small": {
        "approved": True,
        "role": "lightweight CPU candidate",
        "repo": "intfloat/multilingual-e5-small",
        "revision": "614241f622f53c4eeff9890bdc4f31cfecc418b3",
        "license": "MIT (model card metadata 'license: mit' and HF tag license:mit at the pinned revision)",
        "weights": "model.safetensors",
        "files": {
            "config.json": (655, "69137736cab8b8903a07fe8afaafdda25aac55415a12a55d1bffa9f581abf959"),
            "sentencepiece.bpe.model": (5069051, "cfc8146abe2a0488e9e2a0c56de7952f7c11ab059eca145a0a727afce0db2865"),
            "tokenizer.json": (17082730, "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39"),
            "tokenizer_config.json": (443, "a1d6bc8734a6f635dc158508bef000f8e2e5a759c7d92f984b2c86e5ff53425b"),
            "special_tokens_map.json": (167, "d05497f1da52c5e09554c0cd874037a083e1dc1b9cfd48034d1c717f1afc07a7"),
            "model.safetensors": (470641600, "1a55775f53449dac10a2bcbc312469fac40b96d53198c407081a831f81c98477"),
        },
        "defaults": {"freeze_embeddings": True, "max_len": 128, "lr": 5e-5, "batch": 32},
        "measured_cpu": {"train_step_s_batch32x64": 1.87, "inference_ms_per_comment": 12.8, "peak_rss_gb": 2.58},
    },
    "twitter-xlm-roberta-base": {
        "approved": False,
        "role": "optional, NOT approved",
        "repo": "cardiffnlp/twitter-xlm-roberta-base",
        "revision": "4c365f1490cb329b52150ad72f922ea467b5f4e6",
        "license": "NOT STATED: no license in card metadata, tags or README at the pinned revision",
        "weights": None,  # only pytorch_model.bin (pickle) and tf_model.h5 exist; no safetensors
        "files": {},
        "blocked_reason": "No explicit license for the continued-pretraining checkpoint, and no safetensors weights.",
    },
}


def get_candidate(name: str) -> dict:
    if name not in CANDIDATES:
        raise ValueError(f"Unknown base model '{name}'. Choose one of: {', '.join(CANDIDATES)}")
    cand = CANDIDATES[name]
    if not cand["approved"]:
        raise PermissionError(f"Base model '{name}' is not approved: {cand.get('blocked_reason')}")
    return cand


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


def verify_base_dir(name: str, base_dir: Path) -> dict[str, str]:
    """Checks size + SHA-256 of every required file; refuses pickle weights in the directory."""
    cand = get_candidate(name)
    for forbidden in ("pytorch_model.bin", "tf_model.h5", "flax_model.msgpack"):
        if (base_dir / forbidden).exists():
            raise PermissionError(f"{forbidden} found in {base_dir}: only safetensors weights are allowed")
    verified = {}
    for fname, (size, digest) in cand["files"].items():
        p = base_dir / fname
        if not p.exists():
            raise FileNotFoundError(f"Missing {p}")
        if p.stat().st_size != size:
            raise ValueError(f"{fname}: size {p.stat().st_size} != expected {size}")
        actual = sha256_file(p)
        if actual != digest:
            raise ValueError(f"{fname}: SHA-256 mismatch ({actual})")
        verified[fname] = actual
    return verified
