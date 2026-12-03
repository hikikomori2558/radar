"""Гейт деплоя и реестр моделей (МП §14, П5): NOT_EVALUABLE без эталона, лимиты, safetensors."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from contracts.enums import GateVerdict, MetricStatus
from contracts.metrics import MetricRecord
from nets.gate import deploy_gate
from nets.registry import ModelRecord, register_model, served_model, validate_record
from nets.scorer_stub import CandidateScorer
from radar.provenance.chain import HashChain


def _metric(status: MetricStatus, n: int | None, value: float | None) -> MetricRecord:
    return MetricRecord(
        metric_id="m", name="m", status=status, n=n, value=value, measured_at=date(2026, 11, 28), phase="Ф2"
    )


def test_gate_not_evaluable_without_metrics() -> None:
    res = deploy_gate(None, None)
    assert res.verdict is GateVerdict.NOT_EVALUABLE
    assert "rule-only" in res.fail_path or "остаёмся" in res.fail_path


def test_gate_not_evaluable_small_n() -> None:
    cand = _metric(MetricStatus.EVIDENCE, 20, 0.9)
    serv = _metric(MetricStatus.EVIDENCE, 200, 0.8)
    res = deploy_gate(cand, serv, paired_scores=[(0.9, 0.8)] * 150)
    assert res.verdict is GateVerdict.NOT_EVALUABLE  # n=20 < 150 (МП П5)


def test_gate_pass_on_bootstrap() -> None:
    cand = _metric(MetricStatus.EVIDENCE, 200, 0.9)
    serv = _metric(MetricStatus.EVIDENCE, 200, 0.8)
    paired = [(0.95, 0.70)] * 200
    res = deploy_gate(cand, serv, paired_scores=paired)
    assert res.verdict is GateVerdict.PASS


def test_gate_fail_when_delta_small() -> None:
    cand = _metric(MetricStatus.EVIDENCE, 200, 0.81)
    serv = _metric(MetricStatus.EVIDENCE, 200, 0.80)
    paired = [(0.81, 0.80)] * 200  # Δ=0.01 < 0.05
    res = deploy_gate(cand, serv, paired_scores=paired)
    assert res.verdict is GateVerdict.FAIL


def test_gate_agreement_status_not_allowed() -> None:
    """AGREEMENT не проходит деплой-гейт (МЗ §27)."""
    cand = _metric(MetricStatus.AGREEMENT, 200, 0.9)
    serv = _metric(MetricStatus.EVIDENCE, 200, 0.8)
    res = deploy_gate(cand, serv, paired_scores=[(0.9, 0.8)] * 200)
    assert res.verdict is GateVerdict.NOT_EVALUABLE


def test_gate_writes_verdict_to_chain(tmp_path: Path) -> None:
    chain = HashChain(tmp_path / "c.jsonl")
    res = deploy_gate(None, None, chain=chain)
    assert res.verdict is GateVerdict.NOT_EVALUABLE
    ok, n, _ = chain.verify()
    assert ok and n == 1


def test_registry_limits_and_safetensors(tmp_path: Path) -> None:
    """Энкодер ≤ 50M, MLP ≤ 1M; pickle запрещён (МП §14)."""
    ok_enc = ModelRecord(
        name="bge-small-ft",
        version="v1",
        kind="encoder",
        params=33_000_000,
        weights_sha256="a" * 64,
        weights_format="safetensors",
        target_machine="apple-m2",
        metrics=[_metric(MetricStatus.EVIDENCE, 150, 0.9)],
        train_data_hash="b" * 64,
        trained_at="2026-11-28",
        code_version="dev",
        gate_id="P5-test",
        gate_verdict="pass",
    )
    validate_record(ok_enc)
    with pytest.raises(ValueError, match="лимита"):
        validate_record(
            ModelRecord(
                name="big",
                version="v1",
                kind="encoder",
                params=60_000_000,
                weights_sha256="a" * 64,
                weights_format="safetensors",
                target_machine="x",
                metrics=[],
                train_data_hash="b" * 64,
                trained_at="2026-11-28",
                code_version="dev",
            )
        )
    with pytest.raises(ValueError, match="safetensors"):
        validate_record(
            ModelRecord(
                name="pkl",
                version="v1",
                kind="mlp_scorer",
                params=500_000,
                weights_sha256="a" * 64,
                weights_format="pickle",
                target_machine="x",
                metrics=[],
                train_data_hash="b" * 64,
                trained_at="2026-11-28",
                code_version="dev",
            )
        )
    register_model(ok_enc, registry_path=tmp_path / "registry.json")
    served = served_model("bge-small-ft", registry_path=tmp_path / "registry.json")
    assert served is not None and served.version == "v1"


def test_served_model_none_without_gate(tmp_path: Path) -> None:
    rec = ModelRecord(
        name="m",
        version="v1",
        kind="mlp_scorer",
        params=100_000,
        weights_sha256="a" * 64,
        weights_format="safetensors",
        target_machine="x",
        metrics=[_metric(MetricStatus.AGREEMENT, 20, 0.9)],  # не прошла гейт
        train_data_hash="b" * 64,
        trained_at="2026-11-28",
        code_version="dev",
    )
    register_model(rec, registry_path=tmp_path / "registry.json")
    assert served_model("m", registry_path=tmp_path / "registry.json") is None


def test_scorer_stub_returns_no_candidates() -> None:
    """Rule-only деградация: скорер-заглушка не предлагает кандидатов."""
    scorer = CandidateScorer()
    assert scorer.candidates({}) == []
    assert not scorer.model_available
