"""recalc (КС слайд 13): пересчёт при смене исходных условий + diff + пороги.

Возвращает новый результат, diff по допущениям и СКАЧОК порогов из config
(какое правило пересекли — готовит почву для decide/ Ф5, но сам механизм generic).
Объяснение diff собирается ИЗ ДАННЫХ, детерминированно, не LLM (МП §13).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from contracts.calc import Assumption, DemandViewKind, Override, ScenarioKind

from radar.calc.engine import CalcResult, compute
from radar.calc.inputs import apply_overrides, changed_keys, value_for


@dataclass
class RecalcOutput:
    before: CalcResult
    after: CalcResult
    changed_assumptions: list[str]
    crossed_thresholds: list[dict[str, Any]] = field(default_factory=list)
    explanation: str = ""


def _crossed(before_v: Decimal | None, after_v: Decimal | None, op: str, threshold: Decimal) -> bool:
    """Порог пересечён, если результат сравнения «метрики с порогом» изменился."""
    if before_v is None or after_v is None:
        return False
    cmp_result_before = _cmp(before_v, op, threshold)
    cmp_result_after = _cmp(after_v, op, threshold)
    return cmp_result_before != cmp_result_after


def _cmp(value: Decimal, op: str, threshold: Decimal) -> bool:
    if op == ">=":
        return value >= threshold
    if op == ">":
        return value > threshold
    if op == "<=":
        return value <= threshold
    if op == "<":
        return value < threshold
    raise ValueError(f"неизвестная операция порога: {op}")


def recalc(  # noqa: PLR0917 — параметры пересчёта читаются как форма расчёта
    values_before: dict[str, Assumption],
    overrides: list[Override],
    scenario: ScenarioKind,
    view_before: DemandViewKind,
    view_after: DemandViewKind,
    thresholds: dict[str, dict[str, Any]],
    config: dict[str, Any] | None = None,
    cohort_key: str = "cohort",
) -> RecalcOutput:
    """Чистая функция пересчёта: baseline → overrides → новый расчёт."""
    values_after = apply_overrides(values_before, overrides, scenario)
    before = compute(values_before, scenario, view_before, cohort_key=cohort_key, config=config)
    after = compute(values_after, scenario, view_after, cohort_key=cohort_key, config=config)
    changed = changed_keys(values_before, values_after)

    crossed: list[dict[str, Any]] = []
    for name in sorted(thresholds):
        rule = thresholds[name]
        metric = str(rule["metric"])
        op = str(rule["op"])
        value = Decimal(str(rule["value"]))
        b = before.derived.get(metric)
        a = after.derived.get(metric)
        if _crossed(b, a, op, value):
            crossed.append(
                {
                    "rule": name,
                    "metric": metric,
                    "op": op,
                    "threshold": value,
                    "before": b,
                    "after": a,
                    "note": rule.get("note", ""),
                }
            )

    if changed:
        lines = [
            f"{key}: {value_for(values_before[key], scenario)} → {value_for(values_after[key], scenario)}"
            for key in changed
        ]
    else:
        lines = ["допущения не изменились"]
    explanation = "; ".join(lines)
    if crossed:
        explanation += " | пересечённые пороги: " + ", ".join(c["rule"] for c in crossed)
    return RecalcOutput(
        before=before,
        after=after,
        changed_assumptions=changed,
        crossed_thresholds=crossed,
        explanation=explanation,
    )
