"""B4: строгий реестр (веса/PASS/digest) и дыры гейта (served-метрика, NaN, per-class)."""

from __future__ import annotations

import hashlib
import json
from datetime import date
from pathlib import Path

import pytest
from contracts.enums import GateVerdict, MetricStatus
from contracts.metrics import MetricRecord
from nets.gate import GateResult, deploy_gate
from nets.registry import (
    ModelRecord,
    default_registry_path,
    models_digest,
    promote_model,
    register_model,
    served_model,
    validate_record,
)
from radar.provenance.chain import HashChain


def _metric(status: MetricStatus = MetricStatus.EVIDENCE, n: int = 200, value: float = 0.9) -> MetricRecord:
    return MetricRecord(
        metric_id="m", name="m", status=status, n=n, value=value, measured_at=date(2026, 12, 3), phase="B4"
    )


def _record(tmp_path: Path, *, version: str = "v1", weights: bytes = b"weights", **over: object) -> ModelRecord:
    path = tmp_path / f"{version}.safetensors"
    path.write_bytes(weights)
    fields: dict[str, object] = {
        "name": "er-head",
        "version": version,
        "kind": "mlp_scorer",
        "params": 100_000,
        "weights_sha256": hashlib.sha256(weights).hexdigest(),
        "weights_format": "safetensors",
        "target_machine": "cpu",
        "metrics": [],
        "train_data_hash": "b" * 64,
        "trained_at": "2026-12-03",
        "code_version": "dev",
        "weights_path": str(path),
        "plumbing_only": True,
    }
    fields.update(over)
    return ModelRecord(**fields)


def _gate(verdict: GateVerdict = GateVerdict.PASS, metric: MetricRecord | None = None) -> GateResult:
    return GateResult("P5-test", verdict, "test", [metric or _metric()], "остаёмся rule-only")


def test_weights_bytes_must_match_record(tmp_path: Path) -> None:
    rec = _record(tmp_path, weights_sha256="a" * 64)
    with pytest.raises(ValueError, match="не совпадает"):
        validate_record(rec)


def test_gate_verdict_value_is_validated(tmp_path: Path) -> None:
    rec = _record(tmp_path, gate_verdict="approved")
    with pytest.raises(ValueError, match="gate_verdict"):
        validate_record(rec)


def test_duplicate_version_rejected(tmp_path: Path) -> None:
    registry = tmp_path / "registry.json"
    register_model(_record(tmp_path, version="v1"), registry_path=registry)
    with pytest.raises(ValueError, match="уже зарегистрирована"):
        register_model(_record(tmp_path, version="v1", weights=b"other"), registry_path=registry)


def test_promote_requires_pass_and_serves(tmp_path: Path) -> None:
    registry = tmp_path / "registry.json"
    register_model(_record(tmp_path), registry_path=registry)
    with pytest.raises(ValueError, match="только при PASS"):
        promote_model("er-head", "v1", _gate(GateVerdict.FAIL), registry_path=registry)
    assert served_model("er-head", registry_path=registry) is None
    promoted = promote_model("er-head", "v1", _gate(), registry_path=registry, score_threshold=0.5)
    assert promoted.plumbing_only is False and promoted.gate_verdict == "pass"
    served = served_model("er-head", registry_path=registry)
    assert served is not None and served.version == "v1" and served.score_threshold == 0.5


def test_digest_ignores_plumbing_but_changes_on_swap(tmp_path: Path) -> None:
    registry = tmp_path / "registry.json"
    register_model(_record(tmp_path, version="v1"), registry_path=registry)
    before = models_digest(registry_path=registry)
    register_model(_record(tmp_path, version="v2", weights=b"other"), registry_path=registry)
    assert models_digest(registry_path=registry) == before  # plumbing не инвалидирует
    promote_model("er-head", "v1", _gate(), registry_path=registry)
    served_digest = models_digest(registry_path=registry)
    assert served_digest != before
    promote_model("er-head", "v2", _gate(), registry_path=registry)
    assert models_digest(registry_path=registry) != served_digest  # смена сервисной


def test_default_registry_path_honors_radar_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "radar").mkdir()
    monkeypatch.setenv("RADAR_HOME", str(tmp_path))
    assert default_registry_path() == tmp_path / "models" / "registry.json"


def test_gate_served_metric_must_be_evidence(tmp_path: Path) -> None:
    cand = _metric()
    serv = _metric(MetricStatus.AGREEMENT)
    paired = [(1.0, 0.0)] * 200
    assert deploy_gate(cand, serv, paired_scores=paired).verdict is GateVerdict.NOT_EVALUABLE
    res = deploy_gate(cand, serv, paired_scores=paired, baseline_is_rule_only=True)
    assert res.verdict is GateVerdict.PASS


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        ({"paired_scores": [(float("nan"), 0.8)] * 200}, "NaN"),
        ({"paired_scores": [(1.0, 0.0)] * 200, "per_class_n": {"EUCTR": 10}}, "per-class"),
        ({"paired_scores": [(1.0, 0.0)] * 200, "worst_class_f1": 0.1}, "worst-class"),
    ],
)
def test_gate_rejects_invalid_evidence(kwargs: dict[str, object], match: str) -> None:
    res = deploy_gate(_metric(), _metric(), **kwargs)  # type: ignore[arg-type]
    assert res.verdict is GateVerdict.NOT_EVALUABLE and match in res.reason


def test_gate_verdict_in_chain_has_string_floats(tmp_path: Path) -> None:
    chain = HashChain(tmp_path / "chain.jsonl")
    res = deploy_gate(_metric(), _metric(), paired_scores=[(1.0, 0.0)] * 200, chain=chain)
    assert res.verdict is GateVerdict.PASS
    record = json.loads((tmp_path / "chain.jsonl").read_text().splitlines()[0])
    assert record["data"]["metrics"][0]["value"] == "0.9"
    assert chain.verify()[0]
