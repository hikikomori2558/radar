"""S8 решающие правила (МП §S8): 4 обязательных поля, негативные события, права, пороги."""

from __future__ import annotations

from decimal import Decimal

from contracts.calc import DemandResult, DemandViewKind, ScenarioKind
from contracts.decision import Decision
from contracts.entities import RightsStatus
from contracts.enums import Comparable, RecommendationAction
from radar.decide.engine import DecisionInput, decide, load_rules_config
from radar.issue.builder import action_rank, priority_lowered

RULES = load_rules_config("config/decide_rules.yml")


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
    d = demand()
    base: dict[str, object] = {
        "program_key": "p-1",
        "cohort_key": "c1",
        "demand": d,
        "evidence_comparable": Comparable.YES,
        "evidence_grade": "A",
        "rights_status": RightsStatus.KNOWN,
        "scenario_revenues": {
            "pessimistic": d.revenue / 2,
            "base": d.revenue,
            "optimistic": d.revenue * 2,
        },
    }
    base.update(kw)
    return DecisionInput(**base)  # type: ignore[arg-type]


def test_develop_with_strong_evidence() -> None:
    d = decide(inp(), RULES)
    assert d.action is RecommendationAction.DEVELOP
    assert d.primary_basis and d.primary_risk and d.revisit_condition
    assert d.triggered_rule_ids
    assert d.includes_clinical_uncertainty
    assert d.includes_launch_year


def test_watch_with_weak_evidence() -> None:
    d = decide(inp(evidence_grade="D", evidence_comparable=Comparable.PARTIAL), RULES)
    assert d.action is RecommendationAction.WATCH
    assert "слабые" in d.primary_basis


def test_below_floors_watch() -> None:
    d = decide(inp(demand=demand(treated=50, revenue="3000000")), RULES)
    assert d.action is RecommendationAction.WATCH
    assert "ниже порогов" in d.primary_basis


def test_negative_outcome_strictly_lower_with_reason() -> None:
    """C4: терминация → строго ниже с записью события-причины (правило в коде)."""
    good = decide(inp(), RULES)
    bad = decide(inp(reg_event_negative="terminated"), RULES)
    assert bad.action is RecommendationAction.DEPRIORITIZE
    assert priority_lowered(good.action, bad.action)
    assert "terminated" in bad.primary_basis
    assert "R-negative-outcome" in bad.triggered_rule_ids


def test_withdrawn_and_refusal_lower() -> None:
    for event in ("withdrawal", "refusal"):
        d = decide(inp(reg_event_negative=event), RULES)
        assert d.action is RecommendationAction.DEPRIORITIZE


def test_rights_unknown_caps_action_at_watch() -> None:
    """Права unknown → LICENSE/MANUFACTURE не выше WATCH (МП §S8)."""
    d = decide(inp(rights_status=RightsStatus.UNKNOWN), RULES)
    assert d.action is RecommendationAction.WATCH
    assert d.includes_rights_limits
    assert "R-rights-unknown" in d.triggered_rule_ids
    rank = action_rank(d.action)
    assert rank <= action_rank(RecommendationAction.WATCH)


def test_unknown_company_profile_marked() -> None:
    """Профиль компании TODO_HUMAN → пометка «ограничено неизвестным профилем»."""
    d = decide(inp(), RULES)
    assert d.limited_by_unknown_profile
    good = decide(inp(company_profile_known=True), RULES)
    assert not good.limited_by_unknown_profile


def test_four_fields_always_present() -> None:
    """КС слайд 9: действие, основание, риск, условие пересмотра — всегда."""
    for variant in (
        inp(),
        inp(reg_event_negative="withdrawal"),
        inp(rights_status=RightsStatus.UNKNOWN),
        inp(demand=demand(treated=1, revenue="1")),
    ):
        d = decide(variant, RULES)
        assert d.primary_basis and d.primary_risk and d.revisit_condition and d.action
        assert isinstance(d, Decision)


def test_not_defined_demand_handled() -> None:
    """«Не определено» → WATCH с рыночным риском, не ноль-рекомендация."""
    empty = demand(treated=0, revenue="0")
    d = decide(inp(demand=empty), RULES)
    assert d.action is RecommendationAction.WATCH
    assert "ниже порогов" in d.primary_basis


def test_year_number_must_be_in_basis_when_flag() -> None:
    """F5.15: includes_launch_year=True требует ЧИСЛО года в primary_basis (валидатор)."""
    import pytest as _pytest
    from pydantic import ValidationError

    d = decide(inp(), RULES)
    assert d.includes_launch_year
    assert str(d.facts.launch_year) in d.primary_basis

    broken = d.model_dump()
    broken["primary_basis"] = "основание без числа года"
    with _pytest.raises(ValidationError, match="числа"):
        Decision.model_validate(broken)


def test_launch_year_none_forbids_flag() -> None:
    """launch_year неизвестен → includes_launch_year обязан быть False."""
    import pytest as _pytest
    from pydantic import ValidationError

    d = decide(inp(), RULES)
    payload = d.model_dump()
    payload["facts"]["launch_year"] = None
    payload["includes_launch_year"] = True
    with _pytest.raises(ValidationError, match="неизвестном годе"):
        Decision.model_validate(payload)
