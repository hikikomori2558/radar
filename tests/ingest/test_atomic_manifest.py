"""Атомарная запись, numpy-безопасный JSON, run manifest (МЗ урок 3.1, МП §11)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from contracts.enums import ChainRecordType

from radar.provenance.atomic import atomic_write_json, atomic_write_text, dumps_json
from radar.provenance.chain import HashChain, sha256_hex
from radar.provenance.manifest import RunRecorder, config_hash_for, count_manual_edits


def test_atomic_write_no_tmp_left(tmp_path: Path) -> None:
    target = tmp_path / "out" / "file.json"
    atomic_write_text(target, '{"x": 1}')
    assert target.read_text(encoding="utf-8") == '{"x": 1}'
    leftovers = list(target.parent.glob(".tmp-*"))
    assert leftovers == []


def test_atomic_write_overwrite_atomic(tmp_path: Path) -> None:
    target = tmp_path / "f.txt"
    atomic_write_text(target, "v1")
    atomic_write_text(target, "v2")
    assert target.read_text(encoding="utf-8") == "v2"


def test_dumps_json_numpy_safe() -> None:
    np = pytest.importorskip("numpy")
    data = {"a": np.int64(5), "b": np.float64(0.5), "c": np.array([1, 2]), "d": np.bool_(True)}
    parsed = json.loads(dumps_json(data))
    assert parsed == {"a": 5, "b": 0.5, "c": [1, 2], "d": True}


def test_dumps_json_dates_and_decimal() -> None:
    from datetime import date
    from decimal import Decimal

    parsed = json.loads(dumps_json({"d": date(2026, 9, 30), "m": Decimal("28800000")}))
    assert parsed == {"d": "2026-09-30", "m": "28800000"}


def test_run_manifest_written(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)  # артефакты в tmp_path, не /tmp (П11)
    # фейковая копия спецификации в «корне» — document_hashes подхватит
    (tmp_path / "RADAR_SWARM_MASTER_PROMPT.md").write_text("# spec\n", encoding="utf-8")
    rec = RunRecorder(config_hash="a" * 64, snapshot_ids=["2026-09-30", "2026-10-31"], repo_root=Path("."))
    rec.record_step("s0", lambda: len([1, 2, 3]))
    rec.add_input("snapshot_a", "payload-a")
    out_sha = rec.add_output("diff", "{}")
    chain = HashChain(tmp_path / "chain.jsonl")
    chain.append(ChainRecordType.MANUAL_REVIEW, {"who": "e"})
    manifest = rec.finish(chain=chain, run_id="run-test")
    path = tmp_path / "data/artifacts/run-test.manifest.json"
    assert path.exists()
    m = json.loads(path.read_text(encoding="utf-8"))
    assert m["run_id"] == "run-test"
    assert m["config_hash"] == "a" * 64
    assert m["step_timings"]["s0"] >= 0
    assert m["input_hashes"]["snapshot_a"] == sha256_hex("payload-a")
    assert m["output_hashes"]["diff"] == out_sha
    assert m["manual_edits"] == 1  # из цепи
    assert "master_prompt" in m["doc_hashes"]
    # git вне репозитория → "unknown", не падаем
    assert m["git_sha"] in ("unknown",) or len(m["git_sha"]) == 40


def test_config_hash_stable() -> None:
    h1 = config_hash_for({"a.yml": "k: v\n", "b.yml": "j: w\n"})
    h2 = config_hash_for({"b.yml": "j: w\n", "a.yml": "k: v\n"})
    assert h1 == h2  # порядок ключей не влияет
    assert h1 != config_hash_for({"a.yml": "k: v2\n"})


def test_count_manual_edits_empty(tmp_path: Path) -> None:
    assert count_manual_edits(HashChain(tmp_path / "no.jsonl")) == 0
