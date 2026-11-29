"""Входы расчёта: AssumptionSet из конфига + переопределения (чистые функции).

v2 (ADR-0007, FIX F3): каждое допущение несёт favorable (направление
благоприятности); сценарии — по ИСХОДУ (pessimistic/base/optimistic);
override заменяет диапазон (scenario=None) или колонку сценария; note не
мутируется — история в override_log. Валидатор FACT (source+as_of) в
контракте отклоняет фиктивные FACT-записи.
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


def load_assumptions(path: str | Path) -> dict[str, Assumption]:
    """Допущения из конфига; favorable обязателен, дефолт neutral (осознанно:
    новые конфиги прописывают favorable явно — проверяется guard-тестом)."""
    doc: dict[str, Any] = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    raw = doc.get("assumptions", {})
    out: dict[str, Assumption] = {}
    for key, item in raw.items():
        favorable = str(item.get("favorable", "neutral"))
        if favorable not in ("up", "down", "neutral"):
            raise AssumptionError(f"{key}: favorable обязан быть up|down|neutral, получено {favorable!r}")
        out[key] = Assumption(
            key=key,
            unit=str(item.get("unit", "")),
            kind=AssumptionKind(str(item.get("kind", "ASSUMPTION")).lower()),
            low=Decimal(str(item["low"])),
            base=Decimal(str(item["base"])),
            high=Decimal(str(item["high"])),
            favorable=favorable,  # type: ignore[arg-type]
            source=item.get("source"),
            as_of=item.get("as_of"),
            note=str(item.get("note", "")),
            override_log=[],
        )
    return out


def load_thresholds(path: str | Path) -> dict[str, dict[str, Any]]:
    doc: dict[str, Any] = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    return dict(doc.get("thresholds", {}))


def value_for(assumption: Assumption, scenario: ScenarioKind) -> Decimal:
    """Значение допущения по СЦЕНАРИЮ ИСХОДА (F3.1):
    pessimistic берёт для up-допущений low, для down-допущений high;
    optimistic — наоборот; base — всегда base."""
    if scenario is ScenarioKind.BASE:
        return assumption.base
    if scenario is ScenarioKind.PESSIMISTIC:
        return assumption.low if assumption.favorable == "up" else assumption.high
    return assumption.high if assumption.favorable == "up" else assumption.low


def scenario_values(path: str | Path, scenario: ScenarioKind) -> dict[str, Decimal]:
    """values-словарь входов модели (build_model_xlsx): значение каждого допущения сцены."""
    return {key: value_for(assumption, scenario) for key, assumption in load_assumptions(path).items()}


def _scenario_column(scenario: ScenarioKind, favorable: str) -> str:
    """Какая колонка диапазона соответствует сценарию исхода для данного допущения."""
    if scenario is ScenarioKind.BASE:
        return "base"
    if scenario is ScenarioKind.PESSIMISTIC:
        return "low" if favorable == "up" else "high"
    return "high" if favorable == "up" else "low"


def apply_overrides(
    assumptions: dict[str, Assumption], overrides: list[Override], scenario: ScenarioKind
) -> dict[str, Assumption]:
    """Переопределения v2 (F3.2, чистая функция):
    - scenario=None → заменяет low=base=high=value (действует во ВСЕХ сценариях);
    - scenario=X → заменяет только значение колонки X (колонка по favorable);
    - note НЕ мутируется: запись в override_log."""
    out = dict(assumptions)
    for ov in overrides:
        if ov.key not in out:
            raise AssumptionError(f"переопределение неизвестного допущения: {ov.key}")
        a = out[ov.key]
        value = ov.value
        log_entry = f"{a.key}: base={a.base} → {value} ({scenario.value})"
        if ov.scenario is None or ov.scenario is ScenarioKind.BASE:
            new = a.model_copy(
                update={"low": value, "base": value, "high": value, "override_log": [*a.override_log, log_entry]}
            )
        elif ov.scenario is scenario:
            col = _scenario_column(scenario, a.favorable)
            if col == "base":
                new = a.model_copy(update={"base": value, "override_log": [*a.override_log, log_entry]})
            elif col == "low":
                new = a.model_copy(update={"low": value, "override_log": [*a.override_log, log_entry]})
            else:
                new = a.model_copy(update={"high": value, "override_log": [*a.override_log, log_entry]})
        else:
            continue  # override другого сценария — не наш
        out[ov.key] = new
    return out


def changed_keys(before: dict[str, Assumption], after: dict[str, Assumption]) -> list[str]:
    """Ключи допущений, изменившиеся между прогонами (для diff recalc)."""
    return [
        key
        for key in sorted(set(before) & set(after))
        if (before[key].low, before[key].base, before[key].high) != (after[key].low, after[key].base, after[key].high)
    ]


def load_calc_config(path: str | Path) -> dict[str, Any]:
    """Горизонт/модель из конфига расчёта (F3.6): обязательные ключи — FIX §0.3."""
    doc: dict[str, Any] = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    keys = ("horizon_start", "horizon_end", "view_year", "ramp_months", "survival_kind")
    missing = [k for k in keys if k not in doc]
    if missing:
        raise AssumptionError(f"config расчёта: отсутствуют ключи {missing} (FIX §0.3)")
    return {k: doc[k] for k in keys}
