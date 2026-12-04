"""C11–C18: канарейки механизма (M1–M6) и честных чисел.

Каждая — свой инвариант; мутации scripts/mutate.py (волна 8) обязаны их ронять.
"""

from __future__ import annotations

import pytest
from contracts.calc import ScenarioKind
from radar.mechanism.biomarkers import biomarker_positive, midpoint_population
from radar.issue.novelty import program_novelty
from radar.mechanism.crowding import crowding, program_phases
from radar.mechanism.snapshot import SnapshotError, _validate_prevalence
from radar.orchestrator.graph import invalidation_set

from tests.conftest import make_provenance
from tests.e2e.test_mechanism_positive import _decide, _deps


def test_c11_no_targets_caps_watch() -> None:
    decision = _decide(_deps(mechanism_status="no_targets"))
    assert decision["action"] == "watch"
    assert "R-mechanism-unavailable" in decision["triggered_rule_ids"]


def test_c12_unverified_rule_caps_watch() -> None:
    decision = _decide(_deps(verified=False))
    assert decision["action"] == "watch"
    assert "R-mechanism-unverified" in decision["triggered_rule_ids"]


def test_c13_prevalence_requires_citation() -> None:
    known = {
        "cancer_type": "PRAD",
        "biomarker_token": "hrr",
        "status": "known",
        "value_low": 20,
        "value_high": 30,
        "source": {"citation": "example 2025"},
    }
    assert midpoint_population(1000, known) == 250
    with pytest.raises(SnapshotError, match="C13"):
        _validate_prevalence({"prevalence": [{**known, "source": {}}]})


def test_c14_duplicate_records_do_not_grow_crowding() -> None:
    resolve = {"program_key": {"r1": "p1", "r1-dup": "p1", "r2": "p2"}}
    normalized = {
        "r1": {"fields": {"phase": "phase2"}},
        "r1-dup": {"fields": {"phase": "phase2"}},
        "r2": {"fields": {"phase": "phase3"}},
    }
    phases = program_phases(resolve, normalized)
    out = crowding(
        {"p1": ["AR"], "p2": ["AR"]},
        phases,
        {"high_gt": 2, "medium_gt": 0, "source": "canary", "as_of": "2026-12-04"},
    )
    assert phases == {"p1": {"phase2"}, "p2": {"phase3"}}
    assert out["p1"]["count"] == 1 and out["p2"]["count"] == 1


def test_c15_negative_biomarker_does_not_unlock_leaf() -> None:
    from contracts.base import Field, FieldStatus
    from contracts.enums import BiomarkerStatus

    negative = {
        "hrr": Field(status=FieldStatus.KNOWN, value=BiomarkerStatus.REQUIRED_NEGATIVE, provenance=[make_provenance()])
    }
    assert biomarker_positive(negative, "hrr") is False
    assert biomarker_positive({}, "hrr") is False


def test_c16_snapshot_change_invalidates_mechanism() -> None:
    invalidated = invalidation_set("oncocore_snapshot")
    assert {"mechanism", "cohort", "decide"} <= invalidated


def test_c17_missing_cohort_size_is_not_defined() -> None:
    """C17: no source → not_defined, не учебный eligible."""
    from radar.calc.engine import compute
    from radar.calc.inputs import load_assumptions, load_calc_config

    values = load_assumptions("config/calc_defaults.yml")
    config = load_calc_config("config/calc_defaults.yml")
    result = compute(values, ScenarioKind.BASE, config=config, cohort_size_missing=True)
    assert result.result.not_defined is True
    assert result.result.eligible == 0
    assert result.derived["eligible_source"] == "missing"


def test_c18_target_join_uses_molecule_targets() -> None:
    from radar.resolve.molecules import MoleculeIndex

    index = MoleculeIndex.load("data/fixtures/reference")
    assert index.targets_of("mol-zx1043") == ["ATM"]
    assert index.targets_of("mol-zx1042") == ["AR"]


def test_c19_novelty_flags_new_target_and_class() -> None:
    """M7: мишень вне портфеля A → new_targets; no_rules → new_class."""
    out = program_novelty(
        {
            "p-new": {"status": "ok", "genes": ["BRCA1"], "rules": [{}]},
            "p-class": {"status": "no_rules", "genes": ["AR"], "rules": []},
        },
        {"AR"},
    )
    assert out["programs"]["p-new"]["new_targets"] == ["BRCA1"]
    assert out["programs"]["p-class"]["new_class"] is True
    assert out["new_target_programs"] == ["p-new"]
