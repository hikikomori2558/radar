"""B4: смена served-модели инвалидирует resolve и потомков; plumbing — нет."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from contracts.metrics import MetricRecord
from radar.ingest.fixtures import SNAPSHOT_A, SNAPSHOT_B, snapshot_a, snapshot_b
from radar.ingest.loader import write_snapshot
from radar.pipeline import run_pipeline

REFERENCE = "data/fixtures/reference"


def _metric() -> MetricRecord:
    return MetricRecord(
        metric_id="m", name="m", status="evidence", n=200, value=0.9, measured_at=date(2026, 12, 3), phase="B4"
    )


def _registry(path: Path, threshold: float, *, plumbing: bool = False, version: str = "v1") -> Path:
    entry = {
        "name": "er-head",
        "version": version,
        "kind": "mlp_scorer",
        "params": 1000,
        "weights_sha256": "a" * 64,
        "weights_format": "safetensors",
        "target_machine": "cpu",
        "metrics": [] if plumbing else [_metric().model_dump(mode="json")],
        "train_data_hash": "b" * 64,
        "trained_at": "2026-12-03",
        "code_version": "dev",
        "plumbing_only": plumbing,
        "score_threshold": threshold,
        "gate_id": "P5-test",
        "gate_verdict": "pass",
    }
    path.write_text(json.dumps({"er-head": [entry]}), encoding="utf-8")
    return path


class _FakeScorer:
    version = "v1"

    def __init__(self, threshold: float) -> None:
        self.threshold = threshold

    def candidates(self, records):  # type: ignore[no-untyped-def]
        del records
        return []


def test_served_model_swap_invalidates_resolve_branch(tmp_path: Path, monkeypatch) -> None:
    import nets.scorer as scorer_mod

    def _fake(path):  # type: ignore[no-untyped-def]
        threshold = float(json.loads(Path(path).read_text())["er-head"][0]["score_threshold"])
        return _FakeScorer(threshold), "served"

    monkeypatch.setattr(scorer_mod, "scorer_for_registry", _fake)
    snaps = tmp_path / "snaps"
    write_snapshot(snaps / SNAPSHOT_A, *snapshot_a())
    write_snapshot(snaps / SNAPSHOT_B, *snapshot_b())
    reg_a = _registry(tmp_path / "a.json", 0.99)
    reg_b = _registry(tmp_path / "b.json", 0.995)
    run_a = run_pipeline(
        snaps / SNAPSHOT_A,
        snaps / SNAPSHOT_B,
        reference_dir=REFERENCE,
        out_dir=tmp_path / "a",
        run_id="a",
        models_registry=reg_a,
    )
    run_b = run_pipeline(
        snaps / SNAPSHOT_A,
        snaps / SNAPSHOT_B,
        reference_dir=REFERENCE,
        out_dir=tmp_path / "b",
        run_id="b",
        models_registry=reg_b,
    )
    assert run_a.artifacts["resolve"] != run_b.artifacts["resolve"]
    assert "resolve" in run_b.recomputed


def test_plumbing_append_does_not_change_pipeline(tmp_path: Path, monkeypatch) -> None:
    import nets.scorer as scorer_mod

    monkeypatch.setattr(scorer_mod, "scorer_for_registry", lambda _path: (None, "rule_only"))
    snaps = tmp_path / "snaps"
    write_snapshot(snaps / SNAPSHOT_A, *snapshot_a())
    write_snapshot(snaps / SNAPSHOT_B, *snapshot_b())
    reg = _registry(tmp_path / "base.json", 0.99)
    reg_plumbing = _registry(tmp_path / "plumbing.json", 0.99, plumbing=True, version="cand")
    # plumbing-запись не должна попасть в digest: копируем served + plumbing
    served_entry = json.loads(reg.read_text())["er-head"][0]
    plumbing_entry = json.loads(reg_plumbing.read_text())["er-head"][0]
    reg_plumbing.write_text(json.dumps({"er-head": [served_entry, plumbing_entry]}), encoding="utf-8")
    base = run_pipeline(
        snaps / SNAPSHOT_A,
        snaps / SNAPSHOT_B,
        reference_dir=REFERENCE,
        out_dir=tmp_path / "base",
        run_id="base",
        models_registry=reg,
    )
    with_plumbing = run_pipeline(
        snaps / SNAPSHOT_A,
        snaps / SNAPSHOT_B,
        reference_dir=REFERENCE,
        out_dir=tmp_path / "plumbing-run",
        run_id="plumbing",
        models_registry=reg_plumbing,
    )
    assert base.artifacts == with_plumbing.artifacts
