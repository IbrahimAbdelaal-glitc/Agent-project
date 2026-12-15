import pytest

from ml.sentiment.candidates import CANDIDATES, get_candidate, verify_base_dir


def test_only_licensed_safetensors_candidates_are_approved():
    approved = {k for k, v in CANDIDATES.items() if v["approved"]}
    assert approved == {"xlm-roberta-base", "multilingual-e5-small"}
    for name in approved:
        c = CANDIDATES[name]
        assert "MIT" in c["license"] and len(c["revision"]) == 40
        assert c["weights"] == "model.safetensors" and "model.safetensors" in c["files"]
        assert not any(f.endswith(".bin") for f in c["files"])


def test_unlicensed_candidate_is_refused():
    with pytest.raises(PermissionError):
        get_candidate("twitter-xlm-roberta-base")


def test_verify_refuses_pickle_weights_and_bad_hashes(tmp_path):
    (tmp_path / "pytorch_model.bin").write_bytes(b"x")
    with pytest.raises(PermissionError):
        verify_base_dir("multilingual-e5-small", tmp_path)
    (tmp_path / "pytorch_model.bin").unlink()
    (tmp_path / "config.json").write_bytes(b"{}")
    with pytest.raises((FileNotFoundError, ValueError)):
        verify_base_dir("multilingual-e5-small", tmp_path)
