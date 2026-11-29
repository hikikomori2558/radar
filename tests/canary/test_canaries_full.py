"""Канарейки C1–C5 и C7 (МП §12): обязаны срабатывать КАЖДЫЙ прогон CI (маркер canary).

Каждая канарейка — тонкая обёртка НАД машиной фаз с уникальным сценарием;
проверка мутацией — RED-TEAM (docs/ML_LESSONS.md чек-лист): сломать машину →
канарейка краснеет (для каждой мутация выполнена один раз, результат в issue #10–#16).
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest
from contracts.calc import DemandResult, DemandViewKind, ScenarioKind
from contracts.entities import RightsStatus
from contracts.enums import Comparable, RecommendationAction
from radar.calc.engine import compute
from radar.calc.inputs import load_assumptions
from radar.decide.engine import CompanyProfile, DecisionInput, decide, load_rules_config
from radar.ingest.diff import SnapshotDiff
from radar.ingest.loader import write_snapshot
from radar.issue.builder import build_issue, priority_lowered
from radar.issue.selection import load_selection
from radar.orchestrator.dag import invalidation_set
from radar.provenance.chain import HashChain

RULES = load_rules_config("config/decide_rules.yml")


def _demand(treated: int = 120, revenue: str = "28800000") -> DemandResult:
    return DemandResult(
        cohort_key="c1",
        scenario=ScenarioKind.BASE,
        view=DemandViewKind.COHORT,
        eligible=1000,
        access_share=Decimal("0.6"),
        prescribing_share=Decimal("0.2"),
        treated=treated,
        patient_months=Decimal("720"),
        packs=Decimal("720"),
        net_price_per_pack=Decimal("40000"),
        revenue=Decimal(revenue),
        assumption_keys=["price_per_pack"],
        launch_year=2028,
        horizon_start=2028,
        horizon_end=2030,
        revenue_by_year={2028: Decimal(revenue), 2029: Decimal(revenue), 2030: Decimal(revenue)},
        revenue_horizon_total=Decimal(revenue) * 3,
        view_note="",
    )


def _diff_with_duplicate() -> SnapshotDiff:
    """C1: копия исследования в другом реестре — ОБЕ записи меняются в срезе B
    (старт набора), но это одна программа → один сигнал."""
    diff = SnapshotDiff(from_snapshot="2026-09-30", to_snapshot="2026-10-31")
    diff.changed = [
        type(
            "C",
            (),
            {
                "record_id": "T1a",
                "source_id": "ctgov",
                "kind": "trial",
                "changed_fields": {"status": {"a": "planned", "b": "recruiting"}},
            },
        )(),
        type(
            "C",
            (),
            {
                "record_id": "T1b",
                "source_id": "jrct",
                "kind": "trial",
                "changed_fields": {"status": {"a": "planned", "b": "recruiting"}},
            },
        )(),
    ]
    return diff


PROGRAM_OF_RECORD = {"T1a": "p-1", "T1b": "p-1"}


CALC_CONFIG = {
    "horizon_start": 2028,
    "horizon_end": 2030,
    "view_year": 2028,
    "ramp_months": 6,
    "survival_kind": "fixed",
}


@pytest.mark.canary
def test_c1_duplicate_does_not_inflate_signals(tmp_path: Path) -> None:
    """C1/F2.4: дубль того же исследования в двух реестрах — ОДИН сигнал (П6)."""
    from radar.ingest.fixtures import snapshot_a, snapshot_b
    from radar.pipeline import run_pipeline as _run

    write_snapshot(tmp_path / "A", *snapshot_a())
    write_snapshot(tmp_path / "B", *snapshot_b())
    res = _run(
        tmp_path / "A",
        tmp_path / "B",
        out_dir=tmp_path / "run",
        chain=HashChain(tmp_path / "c.jsonl"),
        run_id="c1",
    )
    issue_payload = res.step_outputs["issue"]["issue"]
    signals = [s for sec in issue_payload["sections"].values() for s in sec]
    # T1a (ctgov) и T1b (jrct) — одно исследование: одна программа (совмещённая фаза
    # даёт тот же сигнал в обоих разделах — по F2.1 это не «дубль»)
    t1_programs = {s["program_key"] for s in signals if any(e["record_id"] in ("T1a", "T1b") for e in s["events"])}
    assert len(t1_programs) == 1
    assert "unknown-program" not in {s["program_key"] for s in signals}


@pytest.mark.canary
def test_c2_nested_cohort_no_growth() -> None:
    """C2: вложенная когорта не растит итог; дубль подгруппы — ошибка, не удвоение (F6.5)."""
    from radar.cohort.algebra import CohortNode, SubgroupDecl, disjoint_leaves

    parent = CohortNode(name="mCRPC", features=frozenset({"mcrpc"}), population=1000)
    sub = CohortNode(name="BRCA+", features=frozenset({"mcrpc", "brca"}), population=200)
    decl = SubgroupDecl(node=sub, relation="mutually_exclusive_with")
    res = disjoint_leaves(parent, [sub], [decl])
    assert res.leaves_total is not None
    assert res.leaves_total <= 1000
    with pytest.raises(ValueError, match="дублируется"):
        disjoint_leaves(parent, [sub, sub], [decl, decl])


@pytest.mark.canary
def test_c3_future_ingest_filtered() -> None:
    """C3: запись с ingest_date > as_of не влияет на результат (утечка = FAIL)."""
    from datetime import date

    from contracts.snapshot import SnapshotManifest, SourceRecord
    from radar.ingest.loader import filter_as_of

    leaked = SourceRecord(
        record_id="FUTURE-1",
        source_id="ctgov",
        kind="trial",
        payload={"X": 1},
        provenance={
            "source_id": "ctgov",
            "record_locator": "NCT-FUTURE",
            "ingest_date": "2026-10-05",
            "raw_sha256": "a" * 64,
            "snapshot_id": "2026-09-30",
        },
    )
    accepted, leaked_out = filter_as_of([leaked], date(2026, 9, 30))
    assert accepted == [] and len(leaked_out) == 1  # не влияет на срез A
    _ = SnapshotManifest  # контракт проверяет snapshot_id == as_of (ADR-0005)


@pytest.mark.canary
def test_c4_negative_outcome_lowers_priority() -> None:
    """C4: терминация/отзыв строго понижают приоритет с записью причины."""
    dem = _demand()
    revs = {"pessimistic": dem.revenue / 2, "base": dem.revenue, "optimistic": dem.revenue * 2}
    good = decide(
        DecisionInput(
            program_key="p-1",
            cohort_key="c1",
            demand=dem,
            evidence_comparable=Comparable.YES,
            evidence_grade="A",
            rights_status=RightsStatus.KNOWN,
            scenario_revenues=revs,
            modality="small_molecule",
            company_profile=CompanyProfile(
                known=True, modalities_develop=("small_molecule",), modalities_manufacture=("small_molecule",)
            ),
        ),
        RULES,
    )
    bad = decide(
        DecisionInput(
            program_key="p-1",
            cohort_key="c1",
            demand=_demand(),
            evidence_comparable=Comparable.YES,
            evidence_grade="A",
            rights_status=RightsStatus.KNOWN,
            scenario_revenues=revs,
            modality="small_molecule",
            company_profile=CompanyProfile(
                known=True, modalities_develop=("small_molecule",), modalities_manufacture=("small_molecule",)
            ),
            reg_event_negative="terminated",
        ),
        RULES,
    )
    assert priority_lowered(good.action, bad.action)
    assert "terminated" in bad.primary_basis
    assert good.action is RecommendationAction.DEVELOP and bad.action is RecommendationAction.DEPRIORITIZE


@pytest.mark.canary
def test_c5_unavailable_source_visible(tmp_path: Path) -> None:
    """C5: недоступный CN отражён в выпуске и досье, расчёт не «молчит»."""
    diff = SnapshotDiff(from_snapshot="2026-09-30", to_snapshot="2026-10-31")
    diff.unavailable_sources = ["nmpa"]
    issue = build_issue(
        diff.to_payload(),
        {},
        {"program_key": {}, "mol_id": {}, "mol_id_reg": {}, "mol_labels": {}},
        {},
        previous_log_path=None,
        log_path=str(tmp_path / "cands-c5.jsonl"),
        selection=load_selection(),
    )
    assert "nmpa" in issue.unavailable_sources
    from pathlib import Path

    from radar.evidence.competitors import build_competitor_map

    res = build_competitor_map(frozenset({"mcrpc"}), [], reference_dir=Path("data/reference-missing"))
    assert res.rf_data_available is False  # «нет данных по РФ» видно отдельно


@pytest.mark.canary
def test_c7_price_change_invalidates_only_calc_branch() -> None:
    """C7 (полная, Ф6): смена цены инвалидирует только calc→decide→issue→dossier."""
    assert invalidation_set("assumptions") == {"calc", "decide", "issue", "dossier"}
    # и выручка меняется при смене цены, а ER-ветка не зависит
    values = load_assumptions("config/calc_defaults.yml")
    values2 = dict(values)
    values2["price_per_pack"] = values["price_per_pack"].model_copy(update={"base": Decimal("80000")})
    rev1 = compute(values, ScenarioKind.BASE, config=CALC_CONFIG).result.revenue
    rev2 = compute(values2, ScenarioKind.BASE, config=CALC_CONFIG).result.revenue
    assert rev1 == Decimal("28800000")
    assert rev2 == Decimal("57600000")
