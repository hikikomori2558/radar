"""Шаг mechanism (W2/ADR-0015..0017): кэш-семантика, честные статусы, граница decide."""

from __future__ import annotations

import json
from pathlib import Path

from radar.orchestrator.graph import STEPS, invalidation_set
from radar.pipeline_steps import StepContext, step_mechanism

from tests.mechanism.test_snapshot_loader import _v2_fixture


def test_snapshot_change_invalidates_mechanism_only() -> None:
    """Смена снапшота v2 → пересчёт {mechanism, dossier}; decide НЕ трогается (W3)."""
    assert invalidation_set("oncocore_snapshot") == {
        "calc",
        "cohort",
        "competitors",
        "decide",
        "dossier",
        "evidence",
        "issue",
        "mechanism",
    }


def test_mechanism_is_decide_input_for_m6() -> None:
    """M6/ADR-0015: mechanism входит в decide; неverified правила ограничат WATCH."""
    assert "mechanism" in STEPS["decide"].deps


def _deps() -> dict:
    return {
        "resolve": {
            "program_key": {"T1": "p-1"},
            "mol_id": {"T1": "mol-test"},
            "mol_labels": {"mol-test": "BRCA Mol"},
        },
        "cohort": {"cohorts": {"p-1": {"cohort": {"tumor": "C61"}, "trial_keys": ["t-1"]}}},
    }


def test_missing_snapshot_is_no_snapshot(tmp_path: Path, monkeypatch) -> None:
    """Нет снапшота — честный no_snapshot, не исключение (rule-only деградация)."""
    monkeypatch.setenv("ONCOCORE_SNAPSHOT_PATH", str(tmp_path / "absent.json"))
    ctx = StepContext("", "", "", str(tmp_path), {})
    payload = json.loads(step_mechanism(_deps(), ctx))
    assert payload["snapshot"]["status"] == "missing"
    assert payload["programs"]["p-1"]["status"] == "no_snapshot"


def test_v2_rules_reach_program(tmp_path: Path, monkeypatch) -> None:
    """v2 + мишень + опухоль C61 → PRAD-HRD в программе (match сохранён эмиттером)."""
    snapshot = _v2_fixture(tmp_path)
    monkeypatch.setenv("ONCOCORE_SNAPSHOT_PATH", str(snapshot))
    (tmp_path / "molecules.csv").write_text("name,kind,mol_id,targets\nbrca-mol,inn,mol-test,BRCA1\n", encoding="utf-8")
    ctx = StepContext("", "", "", str(tmp_path), {})
    payload = json.loads(step_mechanism(_deps(), ctx))
    program = payload["programs"]["p-1"]
    assert payload["snapshot"]["status"] == "ok"
    assert program["status"] == "ok"
    assert program["cancer_type"] == "PRAD"
    assert [rule["rule_id"] for rule in program["rules"]] == ["AG-HRD", "PRAD-HRD"]
    assert program["rules"][1]["alteration_class"] == "lof"
    assert program["rules"][1]["verified_by"] is None


def test_unknown_cancer_type_is_not_guessed(tmp_path: Path, monkeypatch) -> None:
    """Опухоль без маппинга icd10→OncoTree — unknown_cancer_type, не угадываем."""
    snapshot = _v2_fixture(tmp_path)
    monkeypatch.setenv("ONCOCORE_SNAPSHOT_PATH", str(snapshot))
    (tmp_path / "molecules.csv").write_text("name,kind,mol_id,targets\nbrca-mol,inn,mol-test,BRCA1\n", encoding="utf-8")
    deps = _deps()
    deps["cohort"]["cohorts"]["p-1"]["cohort"]["tumor"] = "C99"
    ctx = StepContext("", "", "", str(tmp_path), {})
    payload = json.loads(step_mechanism(deps, ctx))
    assert payload["programs"]["p-1"]["status"] == "unknown_cancer_type"


def test_verified_by_dict_normalized_for_contract(tmp_path: Path, monkeypatch) -> None:
    """M6: verified_by {reviewer,date} → строка контракта досье (не падает pydantic)."""
    snapshot = _v2_fixture(tmp_path)
    payload = json.loads(snapshot.read_text(encoding="utf-8"))
    for rule in payload["rule_index"]:
        if rule["rule_id"] == "PRAD-HRD":
            rule["verified_by"] = {"reviewer": "Иванов И.И.", "date": "2026-12-01"}
    snapshot.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setenv("ONCOCORE_SNAPSHOT_PATH", str(snapshot))
    (tmp_path / "molecules.csv").write_text("name,kind,mol_id,targets\nbrca-mol,inn,mol-test,BRCA1\n", encoding="utf-8")
    ctx = StepContext("", "", "", str(tmp_path), {})
    result = json.loads(step_mechanism(_deps(), ctx))
    rules = {rule["rule_id"]: rule for rule in result["programs"]["p-1"]["rules"]}
    assert rules["PRAD-HRD"]["verified_by"] == "Иванов И.И. (2026-12-01)"
    assert rules["AG-HRD"]["verified_by"] is None
