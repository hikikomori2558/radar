"""Решатель break-even (F5.16): подстановка через compute() возвращает ровно порог.

Приёмка FIX: тест корректности решателя подстановкой — при найденной цене/доле
выручка ≥ порога (для точных входов — равна), на шаг меньше — уже ниже.
"""

from __future__ import annotations

from decimal import Decimal

from contracts.calc import Assumption, DemandViewKind, Override, ScenarioKind
from radar.calc.engine import compute
from radar.calc.inputs import apply_overrides
from radar.decide.solver import (
    SHARE_STEP,
    break_even_launch_year,
    break_even_price,
    break_even_share,
)

TEST_CONFIG = {
    "horizon_start": 2028,
    "horizon_end": 2030,
    "view_year": 2028,
    "ramp_months": 1,  # uptake сразу 1: линейность по доле точная
    "survival_kind": "fixed",
}

THRESHOLD = Decimal("10000000")  # revenue_watch_floor из кейса


def _values(price: str = "40000", prescribing: str = "0.2") -> dict[str, Assumption]:
    from radar.calc.inputs import load_assumptions

    values = load_assumptions("config/calc_defaults.yml")
    return apply_overrides(
        values,
        [
            Override(key="price_per_pack", value=Decimal(price), scenario=None),
            Override(key="prescribing_share", value=Decimal(prescribing), scenario=None),
            Override(key="vat_rate", value=Decimal("0"), scenario=None),
            Override(key="discount_rate", value=Decimal("0"), scenario=None),
            Override(key="company_supply_share", value=Decimal("1"), scenario=None),
        ],
        ScenarioKind.BASE,
    )


def _revenue(values: dict[str, Assumption]) -> Decimal:
    return compute(values, ScenarioKind.BASE, DemandViewKind.COHORT, config=TEST_CONFIG).result.revenue


def _demand(values: dict[str, Assumption]):
    return compute(values, ScenarioKind.BASE, DemandViewKind.COHORT, config=TEST_CONFIG).result


def test_break_even_price_substitution_crosses_threshold() -> None:
    """Цена*: подстановка → выручка ≥ порога; на копейку меньше — ниже."""
    values = _values()
    base_revenue = _revenue(values)
    assert base_revenue == Decimal("28800000")  # золотая база кейса

    price_star = break_even_price(Decimal("40000"), base_revenue, THRESHOLD)
    assert price_star is not None
    assert _revenue(_values(price=str(price_star))) >= THRESHOLD
    below = _revenue(_values(price=str(price_star - Decimal("0.01"))))
    assert below < THRESHOLD


def test_break_even_price_exact_when_divisible() -> None:
    """Когда решение делится нацело — подстановка даёт РОВНО порог (приёмка FIX)."""
    threshold = Decimal("11520000")  # 40 000 × 11.52/28.8 = 16 000 — точное деление
    star = break_even_price(Decimal("40000"), Decimal("28800000"), threshold)
    assert star == Decimal("16000")
    assert _revenue(_values(price=str(star))) == threshold


def test_break_even_share_substitution_crosses_threshold() -> None:
    """Доля*: подстановка → выручка ≥ порога; на шаг меньше — ниже (пол воронки учтён)."""
    values = _values()
    demand = _demand(values)
    share_star = break_even_share(
        eligible=demand.eligible,
        access_share=demand.access_share,
        prescribing_base=demand.prescribing_share,
        revenue_base=demand.revenue,
        threshold=THRESHOLD,
    )
    assert share_star is not None
    up = _demand(_values(prescribing=str(share_star)))
    assert up.revenue >= THRESHOLD
    down = _demand(_values(prescribing=str(share_star - SHARE_STEP)))
    assert down.revenue < THRESHOLD


def test_break_even_launch_year_bounds() -> None:
    """Год*: total(Y*) ≥ порога, total(Y*+1) < порога; недостижимый порог → None."""
    annual = Decimal("28800000")
    # порог = 2 года выручки → последний допустимый запуск 2029 (2029+2030)
    star = break_even_launch_year(2028, 2030, annual, Decimal("57600000"))
    assert star == 2029
    assert annual * 2 >= Decimal("57600000") and annual * 1 < Decimal("57600000")
    assert break_even_launch_year(2028, 2030, annual, Decimal("86400000")) == 2028
    assert break_even_launch_year(2028, 2030, annual, Decimal("86400001")) is None


def test_zero_inputs_give_none() -> None:
    """Нулевая база → точки пересмотра нет (не выдумываем)."""
    assert break_even_price(Decimal("40000"), Decimal("0"), THRESHOLD) is None
    assert break_even_share(1000, Decimal("0.6"), Decimal("0.2"), Decimal("0"), THRESHOLD) is None
    assert break_even_launch_year(2028, 2030, Decimal("0"), THRESHOLD) is None
