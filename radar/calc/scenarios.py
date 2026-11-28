"""Сценарии по ИСХОДУ (F3.1, ADR-0008): pessimistic/base/optimistic.

Сценарий = согласованный набор колонок допущений; для up-допущений pessimistic
берёт low, для down-допущений high (и наоборот). Монотонность по последствию
проверяется hypothesis-тестом: revenue(pess) ≤ revenue(base) ≤ revenue(opt).
Tornado показывает вклад каждого допущения отдельно (не «все максимумы сразу»).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from contracts.calc import Assumption, DemandViewKind, ScenarioKind

from radar.calc.engine import compute

SCENARIO_ORDER = (ScenarioKind.PESSIMISTIC, ScenarioKind.BASE, ScenarioKind.OPTIMISTIC)


def run_all_scenarios(
    values: dict[str, Assumption],
    view_key: DemandViewKind = DemandViewKind.COHORT,
    config: dict[str, object] | None = None,
) -> dict[str, Decimal]:
    """Выручка по трём сценариям исхода; монотонность — property-тест."""
    out: dict[str, Decimal] = {}
    for kind in SCENARIO_ORDER:
        res = compute(values, kind, view_key, config=config)
        out[kind.value] = res.result.revenue
    return out


@dataclass
class TornadoItem:
    key: str
    revenue_low: Decimal  # выручка при pess-вкладе допущения
    revenue_high: Decimal  # выручка при opt-вкладе допущения
    swing: Decimal | None  # high − low (по последствию, не по колонке)

    @property
    def swing_abs(self) -> Decimal:
        return abs(self.swing) if self.swing is not None else Decimal(0)


def tornado(
    values: dict[str, Assumption],
    view_key: DemandViewKind = DemandViewKind.COHORT,
    config: dict[str, object] | None = None,
    metric: str = "revenue",
) -> list[TornadoItem]:
    """Чувствительность: вклад каждого допущения при прочих base.

    metric: 'revenue' (текущая выручка) или 'revenue_horizon_total' (F3.3 —
    для launch_year, который на когортную текущую выручку не влияет).
    Вклад по ПОСЛЕДСТВИЮ: меньшее значение — pessimistic-вклад, большее —
    optimistic (не «low=плохо»: для down-допущений наоборот).
    """
    items: list[TornadoItem] = []

    def metric_value(vals: dict[str, Assumption]) -> Decimal:
        res = compute(vals, ScenarioKind.BASE, view_key, config=config)
        raw = res.derived.get(metric)
        return raw if isinstance(raw, Decimal) else res.result.revenue

    for key in sorted(values):
        a = values[key]
        low_values = dict(values)
        high_values = dict(values)
        low_values[key] = a.model_copy(update={"base": a.low})
        high_values[key] = a.model_copy(update={"base": a.high})
        v_low = metric_value(low_values)
        v_high = metric_value(high_values)
        if v_low <= v_high:
            v_pess, v_opt = v_low, v_high
        else:
            v_pess, v_opt = v_high, v_low
        items.append(TornadoItem(key=key, revenue_low=v_pess, revenue_high=v_opt, swing=v_opt - v_pess))
    return sorted(items, key=lambda it: it.swing_abs, reverse=True)


def scenario_consistency(values: dict[str, Assumption]) -> bool:
    """Инвариант диапазона: low ≤ base ≤ high (контракт). По-сценарные КОЛОНКИ
    для down-допущений инвертированы по смыслу (pess берёт high) — сравнивать их
    как «pess ≤ opt» нельзя; монотонность по последствию — property теста выручки."""
    return all(a.low <= a.base <= a.high for a in values.values())
