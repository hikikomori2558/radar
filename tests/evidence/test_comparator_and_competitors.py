"""Comparator (МП §S5) и конкуренты (МП §S6): сопоставимость, грейд, «нет данных по РФ»."""

from __future__ import annotations

from pathlib import Path

import pytest
from radar.evidence.comparator import IncomparableError, TrialEvidence, compare
from radar.evidence.competitors import (
    ReferenceUnavailableError,
    build_competitor_map,
    load_meta,
    per_program_pressure,
    write_stub_references,
)

CONFIG = {"observation_gap_days": 365, "grade_a_min_n": 300, "n_gap_flag": 300}


def _ev(key: str, **kw: object) -> TrialEvidence:
    base: dict = {
        "trial_key": key,
        "randomized": True,
        "control": "placebo",
        "endpoint_type": "rpfs",
        "primary_completion": "2026-06-01",
        "n": 600,
        "single_arm": False,
        "biomarkers": {"brca"},
        "prior_therapy": {"arpi"},
        "line": "2L",
    }
    base.update(kw)
    return TrialEvidence(**base)  # type: ignore[arg-type]


def test_comparable_same_design() -> None:
    res = compare(_ev("A"), _ev("B"), CONFIG)
    assert res.comparable in ("yes", "partial")
    assert res.grade in ("A", "B")


def test_block_single_arm_vs_randomized() -> None:
    """Однорукавное нельзя ставить рядом с рандомизированным (МП §S5) — блок."""
    single = _ev("S", single_arm=True, randomized=False, control="none")
    rand = _ev("R")
    res = compare(single, rand, CONFIG)
    assert res.blocked
    assert res.comparable == "no"
    assert "однорукавное" in res.reasons[0]
    with pytest.raises(IncomparableError):
        if res.blocked:
            raise IncomparableError("ранжирование запрещено")


def test_endpoint_types_incomparable() -> None:
    """OS vs rPFS — типы конечных точек несопоставимы (КС слайд 8)."""
    res = compare(_ev("A", endpoint_type="os"), _ev("B", endpoint_type="rpfs"), CONFIG)
    assert res.comparable == "no"
    assert any("ТИПЫ конечных точек" in r for r in res.reasons)


def test_unknown_biomarkers_marked_unknown() -> None:
    """Нет извлечённых биомаркеров → сопоставимость популяции unknown (не подгонка)."""
    res = compare(_ev("A", biomarkers=set()), _ev("B", biomarkers=set()), CONFIG)
    assert any("не извлечены" in r for r in res.reasons)


def test_different_lines_incomparable() -> None:
    res = compare(_ev("A", line="1L"), _ev("B", line="2L"), CONFIG)
    assert res.comparable == "no"
    assert any("линии терапии" in r for r in res.reasons)


def test_grade_by_design_rules() -> None:
    """Грейд по ПРАВИЛАМ ДИЗАЙНА: A — рандомизированное+контроль+n≥порог."""
    big = _ev("A", n=600)
    small = _ev("B", n=120)
    assert compare(big, _ev("C", n=800), CONFIG).grade == "A"
    assert compare(small, _ev("D", n=150), CONFIG).grade == "B"
    single = _ev("S", single_arm=True, randomized=False)
    assert compare(single, _ev("S2", single_arm=True, randomized=False), CONFIG).grade == "D"


# ---------- конкуренты ----------


def test_stub_references_and_meta(tmp_path: Path) -> None:
    """Синтетические справочники с .meta.yml (source+as_of обязательны)."""
    write_stub_references(tmp_path)
    meta = load_meta(tmp_path / "grls.csv.meta.yml")
    assert "source" in meta and "as_of" in meta
    with pytest.raises(ReferenceUnavailableError):
        load_meta(tmp_path / "nope.meta.yml")


def test_competitor_map_with_stubs(tmp_path: Path) -> None:
    write_stub_references(tmp_path)
    world = [
        {"program_key": "p-ZX1041", "phase": "phase3", "cohort_features": ["mcrpc"]},
        {"program_key": "p-ZX1041", "phase": "phase3", "cohort_features": ["mcrpc"]},  # дубль записи
        {"program_key": "p-ZX1043", "phase": "phase1", "cohort_features": ["mcrpc"]},
    ]
    res = build_competitor_map(frozenset({"mcrpc"}), world, reference_dir=tmp_path)
    assert res.rf_data_available
    assert len(res.rf_registered) == 2
    assert res.world_programs == ["p-ZX1041"]  # фаза1 исключена; дубли программ схлопнуты (П6)
    assert res.rf_cost_per_course and "Zexaromide" in res.rf_cost_per_course
    assert res.rf_financing and "ЖНВЛП" in res.rf_financing
    assert res.guidelines


def test_per_program_pressure_differs_and_dedupes() -> None:
    """D-03: давление по программам; дубли записей и чужая когорта не считаются."""
    cohorts = {
        "p1": {"cohort_features": ["mcrpc", "hrr"]},
        "p2": {"cohort_features": ["mcrpc", "hrr"]},
        "p3": {"cohort_features": ["mhspc"]},
        "p4": {"cohort_features": []},
    }
    world = [
        {"program_key": "p1", "phase": "phase2", "cohort_features": ["mcrpc", "hrr"]},
        {"program_key": "p2", "phase": "phase3", "cohort_features": ["mcrpc", "hrr"]},
        {"program_key": "p2", "phase": "phase3", "cohort_features": ["mcrpc", "hrr"]},  # дубль записи
        {"program_key": "p3", "phase": "phase2", "cohort_features": ["mhspc"]},
        {"program_key": "p5", "phase": "phase1", "cohort_features": ["mcrpc", "hrr"]},
    ]
    out = per_program_pressure(cohorts, world)
    assert out["p1"]["count"] == 1 and out["p1"]["world_programs"] == ["p2"]
    assert out["p2"]["count"] == 1 and out["p2"]["world_programs"] == ["p1"]
    assert out["p3"]["count"] == 0
    assert out["p4"] == {
        "cohort_features": [],
        "world_programs": [],
        "count": None,
        "status": "unknown",
        "reason": "признаки когорты не извлечены",
    }


def test_no_rf_data_is_not_no_alternatives(tmp_path: Path) -> None:
    """«Нет данных по РФ» ≠ «альтернатив нет» (МП §S6)."""
    res = build_competitor_map(frozenset({"mcrpc"}), [], reference_dir=tmp_path / "missing")
    assert not res.rf_data_available
    assert res.rf_registered == []
    assert res.world_programs == []
    # различие видно в структуре: rf_data_available=False отдельно от пустого списка


def test_rights_index_missing_and_known() -> None:
    """W3-5: справочника нет → все unknown + gap missing; есть → статус/владелец доходят."""
    from radar.evidence.rights import gaps, load_rights

    missing_idx = load_rights(Path("data/reference-missing"))
    assert missing_idx.missing and missing_idx.status_of("mol-x").value == "unknown"
    assert gaps(missing_idx) == [{"source": "patents.csv", "status": "missing", "as_of": ""}]

    idx = load_rights(Path("data/fixtures/reference"))
    assert idx.status_of("mol-zx1042").value == "known"
    # владелец фикстуры NovaParma — «наша» компания → переговоров нет; чужая → True
    assert idx.owner_available("mol-zx1042") is False
    assert idx.owner_available("mol-zx1043") is True
    assert idx.status_of("mol-zx1046").value == "blocked"
    assert gaps(idx)[0]["status"] == "ok"


def test_competitor_map_has_gaps(tmp_path: Path) -> None:
    """F5.10: gaps — по каждому справочнику ok/missing/stale."""
    from radar.evidence.competitors import build_competitor_map

    res = build_competitor_map(frozenset({"mcrpc"}), [], reference_dir=Path("data/reference-missing"))
    sources = {gap["source"]: gap["status"] for gap in res.gaps}
    assert sources.get("grls.csv") == "missing"
