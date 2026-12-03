"""B4: происхождение замороженного энкодера (revision + sha256 файла весов)."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from scripts.train_head import _encoder_provenance


def test_encoder_provenance_reads_refs_and_hashes_weights(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("HF_HOME", str(tmp_path))
    hub = tmp_path / "hub" / "models--intfloat--multilingual-e5-small"
    (hub / "refs").mkdir(parents=True)
    (hub / "refs" / "main").write_text("rev123\n", encoding="utf-8")
    snap = hub / "snapshots" / "rev123"
    snap.mkdir(parents=True)
    weights = b"fake-e5-weights"
    (snap / "model.safetensors").write_bytes(weights)
    meta = _encoder_provenance("intfloat/multilingual-e5-small")
    assert meta["revision"] == "rev123"
    assert meta["weights_sha256"] == hashlib.sha256(weights).hexdigest()


def test_encoder_provenance_missing_cache_is_honest(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("HF_HOME", str(tmp_path))
    assert _encoder_provenance("intfloat/multilingual-e5-small") == {"revision": None, "weights_sha256": None}


def test_margin_pairs_use_continuous_margin() -> None:
    from scripts.eval_er_head import _margin_pairs

    pairs = _margin_pairs([0.9, 0.2], [0.1, 0.8], [0.6, 0.4], [0.2, 0.1])
    assert pairs[0][0] == pytest.approx(0.8)
    assert pairs[0][1] == pytest.approx(0.4)
    assert pairs[1][0] == pytest.approx(-0.6)
    assert pairs[1][1] == pytest.approx(0.3)
