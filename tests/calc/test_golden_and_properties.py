"""Расчёт (МП §S7): золотой тест 28 800 000 ₽, два представления, property-тесты, recalc."""

from __future__ import annotations

from decimal import Decimal

import pytest
from contracts.calc import Assumption, AssumptionKind, DemandViewKind, Override, ScenarioKind
from radar.calc.engine import compute, funnel, revenue, round_packs_up_for_patient, survival_curve
from radar.calc.inputs import apply_overrides, changed_keys, load_assumptions, load_thresholds, value_for
from radar.calc.recalc import recalc
from radar.calc.scenarios import run_all_scenarios, scenario_consistency, tornado


@pytest.fixture
def values() -> dict[str, Assumption]:
    return load_assumptions("config/calc_defaults.yml")


def test_golden_28_800_000(values: dict[str, Assumption]) -> None:
    """ЗОЛОТОЙ ТЕСТ кейса (МП §S7, КС слайд 8): 1000×60%×20%=120; ×6×1=720; ×40 000=28 800 000 ₽.

    Точное совпадение Decimal. Представление — когортное (пациенты, начавшие в году,
    полный курс) — совпадает с примером кейса.
    """
    res = compute(values, ScenarioKind.BASE, DemandViewKind.COHORT, cohort_key="golden")
    assert res.result.treated == 120
    assert res.result.packs == Decimal("720")
    assert res.result.revenue == Decimal("28800000")
    assert res.derived["revenue"] == Decimal("28800000")


def test_funnel_exact(values: dict[str, Assumption]) -> None:
    eligible, access, prescribing, treated = funnel(values, ScenarioKind.BASE)
    assert (eligible, access, prescribing, treated) == (1000, Decimal("0.6"), Decimal("0.2"), 120)


def test_not_defined_when_missing() -> None:
    """Нет входов → «не определено» + перечень, НЕ ноль (МП §S4)."""
    res = compute({}, ScenarioKind.BASE)
    assert res.result.not_defined
    assert set(res.result.missing_inputs) >= {"eligible", "price_per_pack"}
    assert res.result.revenue == Decimal("0")


def test_two_views_distinct_and_consistent(values: dict[str, Assumption]) -> None:
    """Когортное vs календарное: раздельны; согласованность — календарное ≤ когортного
    (часть курса уходит за пределы года) при неполном году наблюдения."""
    cohort = compute(values, ScenarioKind.BASE, DemandViewKind.COHORT).result.packs
    calendar = compute(values, ScenarioKind.BASE, DemandViewKind.CALENDAR).result.packs
    assert cohort == Decimal("720")
    assert 0 < calendar < cohort  # 6-месячный курс при запуске внутри года не съедается целиком
    # различие документировано в docstring engine.py и в METHODOLOGY.md


def test_revenue_vat_and_share(values: dict[str, Assumption]) -> None:
    """Достижимая выручка: НДС/скидка/доля поставок применяются в явном порядке."""
    packs = Decimal("720")
    base = revenue(packs, values, ScenarioKind.BASE)
    assert base == Decimal("28800000")  # базовые НДС=скидке=0, доля=1 (учебный кейс)
    vat_values = dict(values)
    vat_values["vat_rate"] = values["vat_rate"].model_copy(update={"base": Decimal("0.2")})
    assert revenue(packs, vat_values, ScenarioKind.BASE) == Decimal("24000000")  # 28.8 млн / 1.2


def test_monotonicity(values: dict[str, Assumption]) -> None:
    """Property: монотонный рост по цене и доле назначений."""
    up_price = dict(values)
    up_price["price_per_pack"] = values["price_per_pack"].model_copy(update={"base": Decimal("80000")})
    up_share = dict(values)
    up_share["prescribing_share"] = values["prescribing_share"].model_copy(update={"base": Decimal("0.4")})
    base_rev = compute(values, ScenarioKind.BASE).result.revenue
    assert compute(up_price, ScenarioKind.BASE).result.revenue > base_rev
    assert compute(up_share, ScenarioKind.BASE).result.revenue > base_rev


def test_zero_share_zero_revenue(values: dict[str, Assumption]) -> None:
    zero = dict(values)
    zero["prescribing_share"] = values["prescribing_share"].model_copy(update={"base": Decimal("0")})
    res = compute(zero, ScenarioKind.BASE)
    assert res.result.treated == 0
    assert res.result.revenue == Decimal("0")


def test_duplicate_cohort_no_effect(values: dict[str, Assumption]) -> None:
    """Дубль когорты (двойной расчёт тех же входов) не меняет итог (C1-инвариант)."""
    r1 = compute(values, ScenarioKind.BASE, cohort_key="a").result.revenue
    r2 = compute(values, ScenarioKind.BASE, cohort_key="a").result.revenue
    r3 = compute(values, ScenarioKind.BASE, cohort_key="a-duplicate-entry").result.revenue
    assert r1 == r2 == r3 == Decimal("28800000")


def test_scenarios_ordered_low_base_high(values: dict[str, Assumption]) -> None:
    """Property: low ≤ base ≤ high по выручке и по каждому допущению."""
    revs = run_all_scenarios(values, DemandViewKind.COHORT)
    assert revs["low"] <= revs["base"] <= revs["high"]
    assert scenario_consistency(values)


def test_tornado_sensitivity(values: dict[str, Assumption]) -> None:
    """Tornado: цена даёт наибольший swing среди пропорциональных допущений."""
    items = tornado(values, DemandViewKind.COHORT)
    # packs_per_month (1→2) и prescribing_share (0.1→0.3) дают одинаковый swing 28.8 млн
    assert items[0].swing_abs == Decimal("28800000")
    assert "prescribing_share" in {items[0].key, items[1].key}


def test_recalc_diff_and_threshold_crossing(values: dict[str, Assumption]) -> None:
    """recalc: diff допущений + пересечённый порог + детерминированное объяснение (без LLM)."""
    thresholds = load_thresholds("config/calc_defaults.yml")
    out = recalc(
        values_before=values,
        overrides=[Override(key="prescribing_share", value=Decimal("0.5"), scenario=None)],
        scenario=ScenarioKind.BASE,
        view_before=DemandViewKind.COHORT,
        view_after=DemandViewKind.COHORT,
        thresholds=thresholds,
    )
    assert "prescribing_share" in out.changed_assumptions
    assert out.after.result.treated == 300  # 1000×0.6×0.5
    assert out.after.result.revenue == Decimal("72000000")
    # порог revenue_watch (10 млн) был и до, и после — не пересечён; treated_watch (100):
    # до = 120 (>= 100), после = 500 (>= 100) — не пересечён
    assert out.crossed_thresholds == []
    # теперь пересекаем ВНИЗ через treated_watch
    out2 = recalc(
        values_before=values,
        overrides=[Override(key="prescribing_share", value=Decimal("0.05"), scenario=None)],
        scenario=ScenarioKind.BASE,
        view_before=DemandViewKind.COHORT,
        view_after=DemandViewKind.COHORT,
        thresholds=thresholds,
    )
    assert any(t["rule"] == "treated_watch" for t in out2.crossed_thresholds)
    assert "prescribing_share: 0.2 → 0.05" in out2.explanation
    assert "пересечённые пороги: revenue_watch, treated_watch" in out2.explanation  # упало ниже обоих порогов


def test_override_unknown_key_raises(values: dict[str, Assumption]) -> None:
    with pytest.raises(ValueError, match="неизвестного допущения"):
        apply_overrides(values, [Override(key="nope", value=Decimal("1"), scenario=None)], ScenarioKind.BASE)


def test_changed_keys_stable(values: dict[str, Assumption]) -> None:
    after = apply_overrides(
        values, [Override(key="price_per_pack", value=Decimal("50000"), scenario=None)], ScenarioKind.BASE
    )
    assert changed_keys(values, after) == ["price_per_pack"]


def test_value_for_scenario(value_a: Assumption) -> None:
    assert value_for(value_a, ScenarioKind.LOW) == Decimal("1")
    assert value_for(value_a, ScenarioKind.BASE) == Decimal("2")
    assert value_for(value_a, ScenarioKind.HIGH) == Decimal("3")


@pytest.fixture
def value_a() -> Assumption:
    return Assumption(
        key="k",
        unit="x",
        kind=AssumptionKind.ASSUMPTION,
        low=Decimal(1),
        base=Decimal(2),
        high=Decimal(3),
        note="test",
    )


def test_survival_curve_shape() -> None:
    assert survival_curve(0, Decimal(6)) == Decimal(1)
    assert survival_curve(6, Decimal(6)) == Decimal("0.5")
    assert survival_curve(12, Decimal(6)) == Decimal("0.25")


def test_packs_from_dosage_ceil() -> None:
    """Упаковки из дозировки: ceil(доза × дней / единиц в упаковке)."""
    assert round_packs_up_for_patient(Decimal("2"), 30, 30) == 2
    assert round_packs_up_for_patient(Decimal("1"), 30, 30) == 1
    assert round_packs_up_for_patient(Decimal("2.5"), 30, 30) == 3  # 75/30 → 2.5 → 3 упаковки
