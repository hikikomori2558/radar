"""S9/S10 выпуск и досье: сигналы по программам, честное число кандидатов, grounding."""

from __future__ import annotations

import json
import json as _json
from decimal import Decimal
from pathlib import Path

import pytest
from contracts.base import Field
from contracts.calc import DemandResult, DemandViewKind, ScenarioKind
from contracts.cohort import Cohort
from contracts.decision import ActionJustification, Decision, DecisionFacts
from contracts.dossier import EvidenceBlock, Gap
from contracts.enums import RecommendationAction
from radar.ingest.diff import SnapshotDiff
from radar.issue.builder import build_issue
from radar.issue.dossier import render_markdown, write_dossier
from radar.issue.grounding import assert_grounded, ground_numbers


def _diff() -> SnapshotDiff:
    d = SnapshotDiff(from_snapshot="2026-09-30", to_snapshot="2026-10-31")
    d.changed.append(
        type(
            "C",
            (),
            {
                "record_id": "T1a",
                "source_id": "ctgov",
                "kind": "trial",
                "changed_fields": {"status": {"a": "recruiting", "b": "active"}},
            },
        )()
    )
    d.results_appeared.append("T2a")
    d.reg_events.append({"record_id": "R-4", "source_id": "fda", "kind": "reg_event"})
    d.unavailable_sources = ["nmpa"]
    return d


def _decision(program_key: str, action: RecommendationAction) -> Decision:
    return Decision(
        program_key=program_key,
        cohort_key="c1",
        action=action,
        primary_basis="учебное основание; год запуска: 2028",
        primary_risk="учебный риск",
        revisit_condition="пересмотр при новых данных",
        triggered_rule_ids=["R-revenue-watch-floor"],
        justification=ActionJustification(),
        includes_launch_year=True,
        includes_clinical_uncertainty=True,
        includes_rights_limits=False,
        facts=DecisionFacts(
            launch_year=2028,
            revenue_pessimistic=Decimal("1500000"),
            revenue_base=Decimal("28800000"),
            revenue_optimistic=Decimal("217728000"),
            thresholds={"revenue_watch": Decimal("10000000")},
            evidence_grade="A",
            comparable="yes",
        ),
    )


PROGRAM_OF_RECORD = {"T1a": "p-1", "T2a": "p-1", "R-4": "p-2"}


def test_one_signal_one_program() -> None:
    """C1: записи одной программы из двух реестров — ОДИН сигнал (П6)."""
    issue = build_issue(_diff(), {"p-1": _decision("p-1", RecommendationAction.DEVELOP)}, PROGRAM_OF_RECORD)
    section_signals = [s for sec in issue.sections.values() for s in sec]
    p1_signals = [s for s in section_signals if s.program_key == "p-1"]
    assert len(p1_signals) == 1  # T1a и T2a — одна программа


def test_priority_change_was_now() -> None:
    issue = build_issue(_diff(), {"p-1": _decision("p-1", RecommendationAction.DEVELOP)}, PROGRAM_OF_RECORD)
    signals = [s for sec in issue.sections.values() for s in sec if s.program_key == "p-1"]
    assert signals[0].priority_change is not None
    assert signals[0].priority_change["now"] == "develop"
    assert signals[0].priority_change["reason"]


def test_unavailable_visible_in_issue() -> None:
    """C5: недоступный источник отражён в выпуске, не молча."""
    issue = build_issue(_diff(), {}, PROGRAM_OF_RECORD)
    assert "nmpa" in issue.unavailable_sources


def test_honest_shortage_when_few_candidates() -> None:
    """3–5 кандидатов если достаточно; ИНАЧЕ честно «меньше» (КС слайд 12)."""
    issue = build_issue(_diff(), {}, PROGRAM_OF_RECORD)
    assert issue.candidates_count == 2
    assert issue.honest_shortage  # 2 < 3 — помечено


def test_candidates_log_all_programs(tmp_path: object) -> None:
    log_path = str(Path(str(tmp_path)) / "cands.jsonl")
    build_issue(_diff(), {}, PROGRAM_OF_RECORD, candidates_log_path=log_path)
    lines = [json.loads(line) for line in Path(log_path).read_text(encoding="utf-8").splitlines()]
    assert {item["program_key"] for item in lines} == {"p-1", "p-2"}  # ВСЕ кандидаты, независимо от решения


def test_grounding_rejects_ungrounded_numbers() -> None:
    """П7: число текста, не существующее в фактах, отклоняет текст."""
    facts = ["1000 пациентов", "120 получат", "720 упаковок", "28800000 ₽"]
    ok_text = "Подходящих: 1000. Получат: 120. Упаковок: 720. Выручка: 28 800 000 ₽."
    report = ground_numbers(ok_text, facts)
    assert report.ok
    bad_text = ok_text + " Срок запуска: 2031 год."
    with pytest.raises(ValueError, match="неграндированные"):
        assert_grounded(bad_text, facts)


def _dossier() -> tuple[object, DemandResult]:
    cohort = Cohort(
        cohort_key="c1",
        tumor="C61",
        histology=Field(status="unknown"),
        disease_state=Field(
            status="known",
            value="mcrpc",
            provenance=[
                {
                    "source_id": "ctgov",
                    "record_locator": "NCT-1",
                    "ingest_date": "2026-09-30",
                    "raw_sha256": "a" * 64,
                    "snapshot_id": "2026-09-30",
                }
            ],
        ),
        metastasis=Field(status="unknown"),
        hormone_sensitivity=Field(status="unknown"),
        line_of_therapy=Field(status="unknown"),
        prior_therapy=Field(status="unknown"),
        prior_response=Field(status="unknown"),
        progression_event=Field(status="unknown"),
        biomarkers={},
        ecog=Field(status="unknown"),
    )
    demand = DemandResult(
        cohort_key="c1",
        scenario=ScenarioKind.BASE,
        view=DemandViewKind.COHORT,
        eligible=1000,
        access_share=Decimal("0.6"),
        prescribing_share=Decimal("0.2"),
        treated=120,
        patient_months=Decimal("720"),
        packs=Decimal("720"),
        net_price_per_pack=Decimal("40000"),
        revenue=Decimal("28800000"),
        assumption_keys=["price_per_pack", "eligible"],
        launch_year=2028,
        horizon_start=2028,
        horizon_end=2030,
        revenue_by_year={2028: Decimal("28800000"), 2029: Decimal("28800000"), 2030: Decimal("28800000")},
        revenue_horizon_total=Decimal("86400000"),
        view_note="",
    )
    decision = _decision("p-1", RecommendationAction.DEVELOP)
    dossier = type(
        "D",
        (),
        {
            "dossier_id": "d-1",
            "molecule": "ZX-1042",
            "as_of": "2026-10-31",
            "cohort": cohort,
            "decision": decision,
            "evidence": EvidenceBlock(
                trial_keys=["t-1"],
                comparable="yes",
                comparability_reasons=["рандомизированное сравнение"],
                grade="A",
                grade_basis="дизайн",
                source_refs=[],
            ),
            "gaps": [Gap(what="численность mCRPC по стадиям", affects="расчёт", how_to_close="онкорегистры")],
            "contradictions": [],
            "unavailable": [
                type("S", (), {"source_id": "nmpa", "region": None, "status": "unavailable", "note": ""})()
            ],
            "assumption_keys": ["price_per_pack", "eligible"],
        },
    )()
    dossier.model_dump_json = lambda indent=2: _json.dumps(  # type: ignore[method-assign]
        {"dossier_id": dossier.dossier_id, "molecule": dossier.molecule, "as_of": dossier.as_of},
        ensure_ascii=False,
        indent=indent,
    )
    return dossier, demand


def test_dossier_markdown_rendered_and_grounded(tmp_path: object) -> None:
    dossier, demand = _dossier()
    text = render_markdown(dossier, demand)  # type: ignore[arg-type]
    assert "28 800 000" in text and "720" in text
    assert "недоступно: nmpa" in text
    paths = write_dossier(dossier, demand, str(tmp_path))  # type: ignore[arg-type]
    assert Path(paths["json"]).exists() and Path(paths["md"]).exists()
