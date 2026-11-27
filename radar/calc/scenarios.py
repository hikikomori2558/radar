"""Сценарии low/base/high (МП §S7): цена, доля назначений, доступ, длительность, год выхода.

Сценарий = выбор колонки Assumption (low/base/high) для всех ключей сразу.
Tornado: вклад каждого допущения в разброс выручки (low↔high при прочих base).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from contracts.calc import Assumption, DemandViewKind, ScenarioKind

from radar.calc.engine import compute
from radar.calc.inputs import value_for


def run_all_scenarios(
    values: dict[str, Assumption], view_key: object, config: dict[str, object] | None = None
) -> dict[str, Decimal]:
    """Выручка по трём сценариям; property low ≤ base ≤ high проверяется тестом."""
    out: dict[str, Decimal] = {}
    for kind in (ScenarioKind.LOW, ScenarioKind.BASE, ScenarioKind.HIGH):
        res = compute(values, kind, view_key)  # type: ignore[arg-type]
        out[kind.value] = res.result.revenue
    return out


@dataclass
class TornadoItem:
    key: str
    revenue_low: Decimal
    revenue_high: Decimal
    swing: Decimal  # |high − low| при прочих base

    @property
    def swing_abs(self) -> Decimal:
        return abs(self.swing)


def tornado(
    values: dict[str, Assumption], view_key: object, config: dict[str, object] | None = None
) -> list[TornadoItem]:
    """Чувствительность: для каждого допущения low/high при остальных base."""
    view = view_key if isinstance(view_key, DemandViewKind) else DemandViewKind.COHORT
    items: list[TornadoItem] = []
    for key in sorted(values):
        a = values[key]
        low_values = dict(values)
        high_values = dict(values)
        low_values[key] = a.model_copy(update={"base": a.low})
        high_values[key] = a.model_copy(update={"base": a.high})
        rev_low = compute(low_values, ScenarioKind.BASE, view, config=config).result.revenue
        rev_high = compute(high_values, ScenarioKind.BASE, view, config=config).result.revenue
        items.append(
            TornadoItem(
                key=key,
                revenue_low=rev_low,
                revenue_high=rev_high,
                swing=rev_high - rev_low,
            )
        )
    return sorted(items, key=lambda it: it.swing_abs, reverse=True)


def scenario_consistency(values: dict[str, Assumption]) -> bool:
    """low ≤ base ≤ high по каждому допущению — инвариант контракта повторно проверяется."""
    return all(
        value_for(a, ScenarioKind.LOW) <= value_for(a, ScenarioKind.BASE) <= value_for(a, ScenarioKind.HIGH)
        for a in values.values()
    )
