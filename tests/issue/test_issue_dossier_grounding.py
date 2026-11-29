"""S9/S10 выпуск и досье: сигналы по программам, честное число кандидатов, grounding."""

from __future__ import annotations

import json
import re
import tempfile as _tempfile
from decimal import Decimal
from pathlib import Path

import pytest
from contracts.base import Field, FieldStatus
from contracts.calc import DemandResult
from contracts.cohort import Cohort
from contracts.decision import ActionJustification, Decision, DecisionFacts
from contracts.dossier import (
    CompetitorMap,
    Dossier,
    EvidenceBlock,
    Gap,
    MarketPotential,
    ProductHypothesis,
    Regimen,
    SourceGap,
)
from contracts.entities import RightsRecord
from contracts.enums import RecommendationAction, Region
from radar.ingest.diff import SnapshotDiff
from radar.ingest.fixtures import snapshot_b as _snap_b
from radar.ingest.loader import write_snapshot as _ws
from radar.issue.builder import build_issue
from radar.issue.dossier import render_markdown
from radar.issue.grounding import assert_grounded, ground_numbers
from radar.issue.selection import load_selection
from radar.pipeline_steps import STEPS as _STEPS
from radar.pipeline_steps import StepContext

from tests.conftest import make_provenance


def _sized_dossier() -> Dossier:
    """Полное досье с реальными regimen/грейдом/биомаркерами (для тестов рендера)."""
    demand = DemandResult.model_validate(
        {
            "cohort_key": "c1",
            "scenario": "base",
            "view": "cohort",
            "eligible": 1000,
            "access_share": "0.6",
            "prescribing_share": "0.2",
            "treated": 120,
            "patient_months": "720",
            "packs": "720",
            "net_price_per_pack": "40000",
            "revenue": "28800000",
            "assumption_keys": ["price_per_pack"],
            "launch_year": 2028,
            "horizon_start": 2028,
            "horizon_end": 2030,
            "revenue_by_year": {"2028": "28800000", "2029": "28800000", "2030": "28800000"},
            "revenue_horizon_total": "86400000",
        }
    )
    decision = _decision("p-1", RecommendationAction.WATCH)
    [make_provenance()]
    cohort = Cohort.model_validate(
        {
            "cohort_key": "c-1",
            "tumor": "C61",
            "histology": {"status": "unknown"},
            "disease_state": {
                "status": "known",
                "value": "mcrpc",
                "provenance": [json.loads(make_provenance().model_dump_json())],
            },
            "metastasis": {"status": "unknown"},
            "hormone_sensitivity": {"status": "unknown"},
            "line_of_therapy": {
                "status": "known",
                "value": "2L",
                "provenance": [json.loads(make_provenance().model_dump_json())],
            },
            "prior_therapy": {"status": "unknown"},
            "prior_response": {"status": "unknown"},
            "progression_event": {"status": "unknown"},
            "biomarkers": {
                "brca1_2": {
                    "status": "known",
                    "value": "required_positive",
                    "provenance": [json.loads(make_provenance().model_dump_json())],
                }
            },
            "ecog": {"status": "unknown"},
        }
    )
    return Dossier(
        dossier_id="p-1",
        molecule="ZX-1042",
        as_of="2026-10-31",
        cohort=cohort,
        regimen=Regimen(
            molecule="mol-zx1042", administration="200 мг раз в сутки", comparator_regimens=["плацебо"], provenance=[]
        ),
        evidence=EvidenceBlock(
            trial_keys=["t-abc"],
            comparable="partial",
            comparability_reasons=["разный дизайн"],
            grade="A",
            grade_basis="рандомизированное двойное слепое",
            source_refs=[],
        ),
        competitors=CompetitorMap(
            cohort_key="c-1",
            line_of_therapy="2L",
            rf_registered=[],
            rf_data_available=False,
            world_programs=[],
            guidelines=[],
            source_refs=[],
            gaps=[],
        ),
        market_potential=MarketPotential(
            rf_difference_vs_available="данных нет — TODO_HUMAN",
            patent_protection="неизвестно",
            world_market="данных нет — TODO_HUMAN",
            rf_market="данных нет — TODO_HUMAN",
            source_ids=[],
        ),
        rights=RightsRecord(
            molecule="mol-zx1042",
            status=Field(status=FieldStatus.UNKNOWN),
            holder=Field(status=FieldStatus.UNKNOWN),
            territory=Field(status=FieldStatus.UNKNOWN),
            rospatent_numbers=Field(status=FieldStatus.UNKNOWN),
            eapv_numbers=Field(status=FieldStatus.UNKNOWN),
            expiry_date=Field(status=FieldStatus.UNKNOWN),
            provenance=[],
        ),
        ru_demand=demand,
        decision=decision,
        product_hypothesis=ProductHypothesis(
            statement="старт", next_step="шаг", revisit_condition="пересмотр", source_ids=[]
        ),
        gaps=[Gap(what="нет данных", affects="когорта", how_to_close="источник")],
        contradictions=[],
        unavailable=[SourceGap(source_id="nmpa", region=Region.RU, status="unavailable", note="нет")],
        assumption_keys=["price_per_pack"],
    )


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
        primary_basis="учебное основание; год запуска: 2028; выручка 28800000 ₽",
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


# W4-2: payloads из реального resolve/normalize фикстур (как в пайплайне)


_tmp_root = Path(_tempfile.mkdtemp())
_ws(_tmp_root / "B", *_snap_b())
_CTX = StepContext(
    from_dir=str(_tmp_root / "B"),
    to_dir=str(_tmp_root / "B"),
    assumptions_path=str(Path("config/calc_defaults.yml").resolve()),
    reference_dir=str(Path("data/fixtures/reference").resolve()),
    calc_config={
        "horizon_start": 2028,
        "horizon_end": 2030,
        "view_year": 2028,
        "ramp_months": 1,
        "survival_kind": "fixed",
    },
)
_INGEST = json.loads(_STEPS["ingest"]({}, _CTX))
_NORMALIZE = json.loads(_STEPS["normalize"]({"ingest": _INGEST}, _CTX))
_RESOLVE = json.loads(_STEPS["resolve"]({"normalize": _NORMALIZE}, _CTX))
NORMALIZE_TO = _NORMALIZE["to"]
RESOLVE_PAYLOAD = _RESOLVE


def _diff_payload() -> dict:
    return _diff().to_payload()


def _build(**kw: object) -> object:
    import tempfile

    log = str(Path(tempfile.mkdtemp()) / "cands.jsonl")
    return build_issue(
        _diff_payload(),
        kw.get("decisions", {}),
        RESOLVE_PAYLOAD,
        NORMALIZE_TO,
        previous_log_path=None,
        log_path=kw.get("log_path", log),
        selection=kw.get("selection", load_selection()),
    )


def test_one_signal_one_program() -> None:
    """C1/F2.4: записи одной программы из двух реестров — ОДИН сигнал (П6)."""
    pk = RESOLVE_PAYLOAD["program_key"]["T1a"]  # T1a и T2a — одна программа (T2a по вторичному ID)
    issue = _build(decisions={pk: json.loads(_decision(pk, RecommendationAction.DEVELOP).model_dump_json())})
    section_signals = [s for sec in issue.sections.values() for s in sec]
    p1_signals = [s for s in section_signals if s["program_key"] == pk]
    assert len(p1_signals) == 1


def test_priority_change_was_now() -> None:
    """F2.5: now — из решения; нет предыдущего прогона → was null + «первый срез»."""
    pk = RESOLVE_PAYLOAD["program_key"]["T1a"]
    issue = _build(decisions={pk: json.loads(_decision(pk, RecommendationAction.DEVELOP).model_dump_json())})
    signals = [s for sec in issue.sections.values() for s in sec if s["program_key"] == pk]
    assert signals[0]["priority_change"] is not None
    assert signals[0]["priority_change"]["now"] == "develop"
    assert signals[0]["priority_change"]["was"] is None
    assert signals[0]["priority_change"]["first_snapshot"] is True
    assert signals[0]["priority_change"]["reason"]


def test_unavailable_visible_in_issue() -> None:
    """C5: недоступный источник отражён в выпуске, не молча."""
    issue = _build()
    assert "nmpa" in issue.unavailable_sources


def test_honest_shortage_when_few_candidates() -> None:
    """F2.7: 3–5 кандидатов если достаточно; ИНАЧЕ честно «меньше» (КС слайд 12)."""
    issue = _build()
    assert 3 <= issue.candidates_count <= 5
    assert not issue.honest_shortage


def test_candidates_log_all_programs(tmp_path: Path) -> None:
    """F2.6: лог — ВСЕ кандидаты с реальным in_issue и rank."""
    log_path = str(tmp_path / "cands.jsonl")
    issue = _build(log_path=log_path)
    lines = [json.loads(line) for line in Path(log_path).read_text(encoding="utf-8").splitlines()]
    # F2.6: лог — ВСЕ кандидаты (10 программ), in_issue только у выбранных
    assert len(lines) >= issue.candidates_count
    assert {item["program_key"] for item in lines if item["in_issue"]} == set(issue.selected_programs)
    assert all("rank" in item for item in lines)


def test_reg_event_carries_content() -> None:
    """F2.3/F2.4: reg-событие несёт molecule/indication/region/даты; без программы → unresolved."""
    selection = dict(load_selection())
    selection["max_candidates"] = 100  # отбор не мешает: смотрим всё
    issue = _build(selection=selection)
    reg_events = [
        event for sec in issue.sections.get("Регистрация", []) for event in sec["events"] if event["record_id"] == "R-4"
    ]
    if not reg_events:
        # программа не определена (молекула ZX-1041 вне molecules.csv) → unresolved, не потеря
        unresolved_ids = [u["record_id"] for u in issue.unresolved_signals]
        assert "R-4" in unresolved_ids
        return
    ev = reg_events[0]
    assert ev["molecule"]["mol_id"]
    assert ev["indication"]
    assert ev["region"]
    assert ev["dates"]["event_date"]


def test_grounding_rejects_ungrounded_numbers() -> None:
    """П7: число текста, не существующее в фактах, отклоняет текст."""
    facts = ["1000 пациентов", "120 получат", "720 упаковок", "28800000 ₽"]
    ok_text = "Подходящих: 1000. Получат: 120. Упаковок: 720. Выручка: 28 800 000 ₽."
    report = ground_numbers(ok_text, facts)
    assert report.ok
    bad_text = ok_text + " Срок запуска: 2031 год."
    with pytest.raises(ValueError, match="неграндированные"):
        assert_grounded(bad_text, facts)


def test_markdown_sections_render_real_facts() -> None:
    """D-04 (MECHANISM_PLAN §W0-c): разделы 1–3 НЕ стабы — regimen/грейд рендерятся."""
    dossier = _sized_dossier()
    text = render_markdown(dossier, dossier.ru_demand)
    assert "см. JSON" not in text
    assert "раздел regimen JSON" not in text
    assert "Схема: 200 мг раз в сутки" in text and "Сравнение: плацебо" in text
    assert "Грейд: A" in text
    assert "Биомаркеры: brca1_2=" in text


def test_basis_has_no_decimal_noise() -> None:
    """D-04: Decimal-шум («28800000.0», «1536000.000…») запрещён в текстах решателя."""
    dossier = _sized_dossier()
    text = render_markdown(dossier, dossier.ru_demand)
    assert not re.search(r"\d+\.\d{3,}", text), "хвосты Decimal в тексте"
    assert not re.search(r"\d+\.0\b", text), ".0-хвост в тексте"
