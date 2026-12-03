"""B4-2: scorer предлагает кандидатов, resolve сохраняет score/version и не дублирует."""

from __future__ import annotations

import hashlib
from datetime import date
from pathlib import Path

import pytest
from contracts.enums import GateVerdict
from nets.registry import ModelRecord
from radar.normalize.engine import NormalizedRecord
from radar.resolve.engine import ResolutionEdge, resolve


def _rec(
    rid: str, *, phase: str = "phase1", secondary: str | None = None, title: str | None = None
) -> NormalizedRecord:
    return NormalizedRecord(
        record_id=rid,
        source_id="ctgov",
        kind="trial",
        fields={
            "registry_code": f"NCT-{rid}",
            "secondary_id": secondary,
            "phase": phase,
            "title": title or f"trial {rid}",
            "title_norm": title or f"trial {rid}",
            "sponsor_norm": "same sponsor",
            "conditions": ["mCRPC"],
            "enrollment": None,
        },
        field_statuses={},
        rule_log=None,  # type: ignore[arg-type]
        provenance={},
    )


def test_net_candidate_preserves_score_and_model_version() -> None:
    records = {"A1": _rec("A1"), "A2": _rec("A2")}
    cand = ResolutionEdge(a="A1", b="A2", basis="net_score", score=0.91, model_version="v7")
    res = resolve(records, net_candidates=[cand])
    assert len(res.clusters) == 1
    edge = next(e for e in res.edges if e.basis == "net_score")
    assert edge.score == 0.91 and edge.model_version == "v7" and edge.rule_id == "NET(v7)"


def test_net_candidate_veto_keeps_score_in_review() -> None:
    records = {"A1": _rec("A1", phase="phase1"), "A2": _rec("A2", phase="phase2")}
    cand = ResolutionEdge(a="A1", b="A2", basis="net_score", score=0.88, model_version="v7")
    res = resolve(records, net_candidates=[cand])
    assert len(res.clusters) == 2
    assert res.veto_pairs and res.veto_pairs[0][:2] == ("A1", "A2")
    assert res.review_queue[0].score == 0.88 and res.review_queue[0].model_version == "v7"


def test_candidate_of_already_merged_pair_is_not_duplicated() -> None:
    records = {"A1": _rec("A1", secondary="NCT-A2"), "A2": _rec("A2")}
    cand = ResolutionEdge(a="A1", b="A2", basis="net_score", score=0.99, model_version="v7")
    res = resolve(records, net_candidates=[cand])
    assert [e.basis for e in res.edges] == ["rule_id"]  # ID-правило уже слило — дубля нет


def _model(tmp_path: Path, *, score_threshold: float = 0.5) -> ModelRecord:
    weights = tmp_path / "head.safetensors"
    weights.write_bytes(b"fake-weights")
    return ModelRecord(
        name="er-head",
        version="v7",
        kind="mlp_scorer",
        params=100_000,
        weights_sha256=hashlib.sha256(weights.read_bytes()).hexdigest(),
        weights_format="safetensors",
        target_machine="cpu",
        metrics=[],
        train_data_hash="b" * 64,
        trained_at=str(date(2026, 12, 3)),
        code_version="dev",
        base_encoder={"name": "intfloat/multilingual-e5-small", "dim": 2},
        weights_path=str(weights),
        score_threshold=score_threshold,
        gate_verdict=GateVerdict.PASS.value,
    )


class _Encoder:
    def __init__(self, vectors: dict[str, list[float]]) -> None:
        self.vectors = vectors

    def encode(self, texts: list[str], *, seed: int = 13) -> list[list[float]]:
        del seed
        return [self.vectors[text] for text in texts]


class _Head:
    def __call__(self, tensor):  # type: ignore[no-untyped-def]
        return tensor


def test_scorer_candidates_above_threshold(tmp_path: Path) -> None:
    torch = pytest.importorskip("torch")
    from nets.scorer import ServedScorer
    from nets.text import record_text

    records = {"A1": _rec("A1", title="alpha"), "A2": _rec("A2", title="beta"), "A3": _rec("A3", title="gamma")}
    vectors = {
        record_text(records["A1"].fields): [1.0, 0.0],
        record_text(records["A2"].fields): [0.9, 0.1],
        record_text(records["A3"].fields): [0.0, 1.0],
    }
    del torch
    scorer = ServedScorer(_model(tmp_path), encoder=_Encoder(vectors), head=_Head())
    edges = scorer.candidates(records, top_k=1)
    assert [(e.a, e.b) for e in edges] == [("A1", "A2")]
    assert edges[0].basis == "net_score" and edges[0].model_version == "v7"


def test_scorer_rejects_tampered_weights(tmp_path: Path) -> None:
    from nets.scorer import ServedScorer

    model = _model(tmp_path)
    Path(model.weights_path or "").write_bytes(b"tampered")
    with pytest.raises(ValueError, match="sha256"):
        ServedScorer(model)


def test_scorer_for_registry_without_model_is_rule_only(tmp_path: Path) -> None:
    from nets.scorer import scorer_for_registry

    assert scorer_for_registry(tmp_path / "registry.json") == (None, "rule_only")
