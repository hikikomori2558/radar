"""Входы расчёта: AssumptionSet из конфига + переопределения (чистые функции).

Каждое значение — Assumption (FACT/DERIVED/ASSUMPTION, МП §6.2). Переопределения
(recalc КС слайд 13) применяются к выбранному сценарию; валидатор FACT
(source+as_of) в контракте отклонит фиктивные FACT-записи.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml
from contracts.calc import Assumption, Override, ScenarioKind
from contracts.enums import AssumptionKind


class AssumptionError(ValueError):
    """Конфиг расчёта не валиден (нет ключа, неверный тип)."""


def load_assumptions(path: str | Path = "config/calc_defaults.yml") -> dict[str, Assumption]:
    doc: dict[str, Any] = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    raw = doc.get("assumptions", {})
    out: dict[str, Assumption] = {}
    for key, item in raw.items():
        out[key] = Assumption(
            key=key,
            unit=str(item.get("unit", "")),
            kind=AssumptionKind(str(item.get("kind", "ASSUMPTION")).lower()),
            low=Decimal(str(item["low"])),
            base=Decimal(str(item["base"])),
            high=Decimal(str(item["high"])),
            source=item.get("source"),
            as_of=item.get("as_of"),
            note=str(item.get("note", "")),
        )
    return out


def load_thresholds(path: str | Path = "config/calc_defaults.yml") -> dict[str, dict[str, Any]]:
    doc: dict[str, Any] = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    return dict(doc.get("thresholds", {}))


def value_for(assumption: Assumption, scenario: ScenarioKind) -> Decimal:
    """Значение допущения по сценарию (low/base/high)."""
    if scenario is ScenarioKind.LOW:
        return assumption.low
    if scenario is ScenarioKind.HIGH:
        return assumption.high
    return assumption.base


def apply_overrides(
    assumptions: dict[str, Assumption], overrides: list[Override], scenario: ScenarioKind
) -> dict[str, Assumption]:
    """Переопределения: key → новое значение для данного сценария (или во все).

    Чистая функция: исходный словарь не мутируется. Диапазон low/high расширяется,
    чтобы инвариант low ≤ base ≤ high не нарушался.
    """
    out = dict(assumptions)
    for ov in overrides:
        if ov.scenario is not None and ov.scenario is not scenario:
            continue
        if ov.key not in out:
            raise AssumptionError(f"переопределение неизвестного допущения: {ov.key}")
        a = out[ov.key]
        value = ov.value
        lo, hi = min(a.low, value), max(a.high, value)
        base = value
        out[ov.key] = Assumption(
            key=a.key,
            unit=a.unit,
            kind=a.kind,
            low=lo,
            base=base,
            high=hi,
            source=a.source,
            as_of=a.as_of,
            note=a.note + f" | override={value} ({scenario.value})",
        )
    return out


def changed_keys(before: dict[str, Assumption], after: dict[str, Assumption]) -> list[str]:
    """Ключи допущений, изменившиеся между прогонами (для diff recalc)."""
    return [
        key
        for key in sorted(set(before) & set(after))
        if (before[key].low, before[key].base, before[key].high) != (after[key].low, after[key].base, after[key].high)
    ]
