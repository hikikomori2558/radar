"""B4: net-кандидат не сливает разные болезни/фазы; ID-якорь это по-прежнему может."""

from __future__ import annotations

from radar.normalize.engine import NormalizedRecord
from radar.resolve.engine import ResolutionEdge, resolve


def _rec(rid: str, *, conditions: list[str], phase: str = "phase1_2", secondary: str | None = None) -> NormalizedRecord:
    return NormalizedRecord(
        record_id=rid,
        source_id="ctgov",
        kind="trial",
        fields={
            "registry_code": f"NCT-{rid}",
            "secondary_id": secondary,
            "phase": phase,
            "title": f"trial {rid}",
            "title_norm": f"trial {rid}",
            "sponsor_norm": "same sponsor",
            "conditions": conditions,
            "enrollment": None,
        },
        field_statuses={},
        rule_log=None,  # type: ignore[arg-type]
        provenance={},
    )


def test_net_veto_disjoint_conditions() -> None:
    records = {
        "A1": _rec("A1", conditions=["Non-Small Cell Lung Cancer"]),
        "A2": _rec("A2", conditions=["Pancreatic Adenocarcinoma"]),
    }
    cand = ResolutionEdge(a="A1", b="A2", basis="net_score", score=0.99, model_version="v1")
    res = resolve(records, net_candidates=[cand])
    assert len(res.clusters) == 2
    assert "разные условия" in res.veto_pairs[0][2]
    assert res.review_queue[0].score == 0.99


def test_net_same_disease_different_wording_merges() -> None:
    records = {
        "A1": _rec("A1", conditions=["Non-Small Cell Lung Cancer"]),
        "A2": _rec("A2", conditions=["Carcinoma, Non-Small-Cell Lung"]),
    }
    cand = ResolutionEdge(a="A1", b="A2", basis="net_score", score=0.99, model_version="v1")
    res = resolve(records, net_candidates=[cand])
    assert len(res.clusters) == 1


def test_net_veto_different_combined_phases() -> None:
    records = {
        "A1": _rec("A1", conditions=["Prostate Cancer"], phase="phase1_2"),
        "A2": _rec("A2", conditions=["Prostate Cancer"], phase="phase2_3"),
    }
    cand = ResolutionEdge(a="A1", b="A2", basis="net_score", score=0.99, model_version="v1")
    res = resolve(records, net_candidates=[cand])
    assert len(res.clusters) == 2
    assert "разные фазы" in res.veto_pairs[0][2]


def test_objective_id_still_overrides_phase_veto() -> None:
    records = {
        "A1": _rec("A1", conditions=["Prostate Cancer"], phase="phase1", secondary="NCT-A2"),
        "A2": _rec("A2", conditions=["Pancreatic Cancer"], phase="phase2"),
    }
    res = resolve(records)
    assert len(res.clusters) == 1  # объективный ID сильнее слабых признаков


def test_net_veto_sclc_vs_nsclc() -> None:
    records = {
        "A1": _rec("A1", conditions=["Small Cell Lung Cancer"]),
        "A2": _rec("A2", conditions=["Non-small Cell Lung Cancer (NSCLC)"]),
    }
    cand = ResolutionEdge(a="A1", b="A2", basis="net_score", score=0.99, model_version="v1")
    res = resolve(records, net_candidates=[cand])
    assert len(res.clusters) == 2  # разные гистологии, несмотря на «lung cancer»
