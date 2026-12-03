"""S8 решающие правила (F5-C): таблица 5 действий, приоритетный блок, факты, includes_*."""

from __future__ import annotations

from decimal import Decimal

import pytest
from contracts.calc import DemandResult, DemandViewKind, ScenarioKind
from contracts.entities import RightsStatus
from contracts.enums import Comparable, RecommendationAction
from radar.decide.engine import CompanyProfile, DecisionInput, decide, load_rules_config

RULES = load_rules_config()

PROFILE_SMALL_MOLECULE = CompanyProfile(
    known=True, modalities_develop=("small_molecule",), modalities_manufacture=("small_molecule",), tech_transfer=True
)
PROFILE_CELL_ONLY = CompanyProfile(
    known=True, modalities_develop=("cell_therapy",), modalities_manufacture=("cell_therapy",), tech_transfer=True
)


def demand(treated: int = 120, revenue: str = "28800000") -> DemandResult:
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


def inp(**kw: object) -> DecisionInput:
    d = kw.pop("demand_obj", None) or demand()
    base: dict[str, object] = {
        "program_key": "p-1",
        "cohort_key": "c1",
        "demand": d,
        "evidence_comparable": Comparable.YES,
        "evidence_grade": "A",
        "rights_status": RightsStatus.KNOWN,
        "scenario_revenues": {"pessimistic": d.revenue / 2, "base": d.revenue, "optimistic": d.revenue * 2},
        "modality": "small_molecule",
        "company_profile": PROFILE_SMALL_MOLECULE,
        "competitor_count": 0,
        "price_per_pack_base": Decimal("40000"),
        "prescribing_share_base": Decimal("0.2"),
        "rules_verified": True,
        "mechanism_status": "ok",
    }
    base.update(kw)
    return DecisionInput(**base)  # type: ignore[arg-type]


FIVE_ACTIONS = [
    ("develop", {}, RecommendationAction.DEVELOP),
    ("license", {"modality": "gene_therapy", "rights_owner_available": True}, RecommendationAction.LICENSE),
    (
        "manufacture",
        {"company_profile": CompanyProfile(known=True, modalities_manufacture=("small_molecule",), tech_transfer=True)},
        RecommendationAction.MANUFACTURE,
    ),
    ("watch-unknown-rights", {"rights_status": RightsStatus.UNKNOWN}, RecommendationAction.WATCH),
    ("deprioritize-negative", {"reg_event_negative": "terminated"}, RecommendationAction.DEPRIORITIZE),
]


@pytest.mark.parametrize(
    ("label", "overrides", "expected"),
    FIVE_ACTIONS,
    ids=[label for label, _o, _e in FIVE_ACTIONS],
)
def test_five_actions_reachable(label: str, overrides: dict[str, object], expected: RecommendationAction) -> None:
    """F5-C приёмка: каждое из 5 действий выбирается при заданных входах (таблица в тесте)."""
    d = decide(inp(**overrides), RULES)
    assert d.action is expected, f"{label}: получено {d.action.value}; факты: {d.facts}"
    assert d.primary_basis and d.primary_risk and d.revisit_condition  # 4 поля всегда
    assert d.triggered_rule_ids


def test_blocked_never_gives_high_actions() -> None:
    """F5.13/F5.14: BLOCKED без обхода → DEPRIORITIZE (приоритет-блок); с обходом → WATCH."""
    no_bypass = decide(inp(rights_status=RightsStatus.BLOCKED, rights_owner_available=False), RULES)
    assert no_bypass.action is RecommendationAction.DEPRIORITIZE
    assert "R-rights-blocked" in no_bypass.triggered_rule_ids
    with_bypass = decide(inp(rights_status=RightsStatus.BLOCKED, rights_owner_available=True), RULES)
    assert with_bypass.action is RecommendationAction.WATCH  # переговоры возможны — не ниже WATCH
    assert with_bypass.includes_rights_limits


def test_develop_with_strong_evidence() -> None:
    d = decide(inp(), RULES)
    assert d.action is RecommendationAction.DEVELOP
    assert d.triggered_rule_ids
    assert not d.includes_clinical_uncertainty  # сильные доказательства — флаг из полей False
    assert d.includes_launch_year
    # F5.15: числа в основании; F5.16: revisit с числами решателя
    assert "2028" in d.primary_basis
    for revenue in ("14 400 000", "28 800 000", "57 600 000"):  # pess/base/opt (формат денег W0-c)
        assert revenue in d.primary_basis
    assert d.facts.break_even_price is not None and "пересмотр" in d.revisit_condition


def test_watch_with_weak_evidence() -> None:
    d = decide(inp(evidence_grade="D", evidence_comparable=Comparable.PARTIAL), RULES)
    assert d.action is RecommendationAction.WATCH
    assert "слабые" in d.primary_basis
    assert d.includes_clinical_uncertainty


def test_below_floors_deprioritize() -> None:
    """F5.13: «ниже минимума» → DEPRIORITIZE (семантика FIX)."""
    d = decide(inp(demand_obj=demand(treated=50, revenue="3000000")), RULES)
    assert d.action is RecommendationAction.DEPRIORITIZE and "R-below-floors" in d.triggered_rule_ids


def test_high_pressure_watches() -> None:
    """Много конкурентов → WATCH (давление high по порогам конфига)."""
    d = decide(inp(competitor_count=5), RULES)
    assert d.action is RecommendationAction.WATCH
    assert "высокое" in d.primary_basis or "high" in d.primary_basis


def test_negative_outcome_strictly_lower_with_reason() -> None:
    for event in ("terminated", "withdrawal", "refused"):
        d = decide(inp(reg_event_negative=event), RULES)
        assert d.action is RecommendationAction.DEPRIORITIZE
        assert event in d.primary_basis
        assert "R-negative-outcome" in d.triggered_rule_ids


def test_rights_unknown_caps_action_at_watch() -> None:
    """Права UNKNOWN → максимум WATCH, но пороги/выручка/год В ОСНОВАНИИ (дефект 3)."""
    d = decide(inp(rights_status=RightsStatus.UNKNOWN), RULES)
    assert d.action is RecommendationAction.WATCH
    assert "R-rights-unknown" in d.triggered_rule_ids
    assert "2028" in d.primary_basis  # год не потерян
    assert "28 800 000" in d.primary_basis  # выручка не потеряна (формат денег W0-c)
    assert d.includes_rights_limits


def test_unknown_company_profile_marked() -> None:
    """Профиль неизвестен → максимум WATCH + limited_by_unknown_profile."""
    d = decide(inp(company_profile=CompanyProfile(known=False)), RULES)
    assert d.action is RecommendationAction.WATCH
    assert d.limited_by_unknown_profile


def test_not_defined_demand_handled() -> None:
    payload = demand().model_copy(update={"not_defined": True, "revenue": Decimal("0")})
    d = decide(inp(demand_obj=payload), RULES)
    assert d.action in (RecommendationAction.WATCH, RecommendationAction.DEPRIORITIZE)
    assert "не определены" in d.primary_basis or "not_defined" in d.primary_basis


def test_identical_inputs_byte_identical_decision() -> None:
    """Приёмка F5-C: одинаковые входы → побайтно одинаковое решение."""
    d1 = decide(inp(), RULES)
    d2 = decide(inp(), RULES)
    assert d1.model_dump_json() == d2.model_dump_json()


def test_unverified_mechanism_caps_watch() -> None:
    """M6: непроверенные правила КР не дают высокого действия (ADR-0015)."""
    d = decide(inp(rules_verified=False), RULES)
    assert d.action is RecommendationAction.WATCH
    assert "R-mechanism-unverified" in d.triggered_rule_ids


def test_verified_mechanism_allows_develop() -> None:
    """M8: verified GUIDELINE-факты совместимы с DEVELOP на полной цепочке."""
    d = decide(inp(rules_verified=True), RULES)
    assert d.action is RecommendationAction.DEVELOP


def test_mechanism_unavailable_caps_watch() -> None:
    """C11: no_targets/no_snapshot/no_rules — выше WATCH нельзя, даже при сильных данных."""
    for status in ("no_targets", "no_snapshot", "unknown_cancer_type", "no_rules"):
        d = decide(inp(mechanism_status=status), RULES)
        assert d.action is RecommendationAction.WATCH
        assert "R-mechanism-unavailable" in d.triggered_rule_ids


def test_target_crowding_high_watches() -> None:
    """M6: высокое crowding по мишени — WATCH до появления дифференциатора."""
    d = decide(inp(target_crowding="high"), RULES)
    assert d.action is RecommendationAction.WATCH
    assert "R-target-crowding-high" in d.triggered_rule_ids


def test_resistance_tristate() -> None:
    """M5/M6: резистентность true → WATCH; None (нет покрытия) — не блокирует."""
    known = decide(inp(resistance_flag=True), RULES)
    assert known.action is RecommendationAction.WATCH and "R-resistance-known" in known.triggered_rule_ids
    unknown = decide(inp(resistance_flag=None), RULES)
    assert unknown.action is RecommendationAction.DEVELOP


def test_new_predicates_are_matchable_in_table() -> None:
    """M6: guideline_alternatives_count/biomarker_share_known реально матчатся таблицей."""
    import copy

    rules = copy.deepcopy(RULES)
    rules["action_table"].insert(
        0,
        {"rule_id": "R-test-predicates", "when": {"guideline_alternatives_count": "zero"}, "action": "watch"},
    )
    assert decide(inp(guideline_alternatives_count=0), rules).action is RecommendationAction.WATCH
    assert decide(inp(guideline_alternatives_count=1), rules).action is RecommendationAction.DEVELOP
    rules["action_table"][0]["when"] = {"biomarker_share_known": "true"}
    assert decide(inp(biomarker_share_known=True), rules).action is RecommendationAction.WATCH
    assert decide(inp(biomarker_share_known=False), rules).action is RecommendationAction.DEVELOP
