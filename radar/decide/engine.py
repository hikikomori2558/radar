"""S8 Decision Rules (МП §S8, КС слайд 9): решающие правила, не промпты.

Выход: action + primary_basis + primary_risk + revisit_condition + triggered_rule_ids —
ВСЕ четыре поля обязательны (контракт Decision). WATCH и DEPRIORITIZE — полноценные
результаты. Отрицательный результат/остановка/отказ/отзыв → строго ниже с записью
события-причины (правило в КОДЕ). Права unknown → LICENSE/MANUFACTURE не выше WATCH.
Год запуска, клиническая неопределённость и ограничения прав ОБЯЗАТЕЛЬНО в основании.
Пороги — из конфига (Assumption-пороги), реальные значения — TODO_HUMAN §20 п.2.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml
from contracts.calc import DemandResult
from contracts.decision import ActionJustification, Decision, DecisionFacts
from contracts.entities import RightsStatus
from contracts.enums import ChainRecordType, Comparable, RecommendationAction

from radar.provenance.atomic import atomic_write_json
from radar.provenance.chain import HashChain


class DecisionRulesError(ValueError):
    """Конфиг правил не валиден."""


@dataclass
class _Basis:
    """Буферы основания: сработавшие правила, основание, риски, условия пересмотра."""

    triggered: list[str] = field(default_factory=list)
    basis: list[str] = field(default_factory=list)
    risk: list[str] = field(default_factory=list)
    revisit: list[str] = field(default_factory=list)


@dataclass
class DecisionInput:
    program_key: str
    cohort_key: str
    demand: DemandResult
    evidence_comparable: Comparable  # F5.17: enum из S5, не свободная строка
    evidence_grade: str | None  # A–D
    rights_status: RightsStatus
    # v2 (F5.16): выручка всех трёх сценариев ОБЯЗАТЕЛЬНО (facts не подменяются base-числом)
    scenario_revenues: dict[str, Decimal]  # pessimistic | base | optimistic
    competitor_count: int | None = None  # из карты конкурентов F5-B (None = не считали)
    reg_event_negative: str | None = None  # refused | withdrawal | terminated | None
    molecule_label: str = ""  # человеческое имя молекулы для текста
    company_profile_known: bool = False


SIGNED_SCENARIOS = ("pessimistic", "base", "optimistic")


def load_rules_config(path: str | Path | None = None) -> dict[str, Any]:
    """Правила из config/decide_rules.yml от корня проекта (F0.3: не от cwd)."""
    from radar.paths import config_dir

    target = Path(path) if path else config_dir() / "decide_rules.yml"
    data: dict[str, Any] = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
    if "rules" not in data:
        raise DecisionRulesError(f"нет секции rules: {target}")
    return data


def decide(inp: DecisionInput, rules: dict[str, Any]) -> Decision:
    """Порядок правил: негативные события → права → пороги → доказательства."""
    triggered: list[str] = []
    basis_parts: list[str] = []
    risk_parts: list[str] = []
    revisit_parts: list[str] = []
    buf = _Basis(triggered, basis_parts, risk_parts, revisit_parts)
    limited = not inp.company_profile_known
    demand = inp.demand
    rev = demand.revenue if not demand.not_defined else Decimal("0")
    treated = demand.treated if not demand.not_defined else 0

    revenue_floor = Decimal(str(rules["rules"]["revenue_watch_floor"]["value"]))
    treated_floor = int(rules["rules"]["treated_watch_floor"]["value"])

    action: RecommendationAction

    # 1) Негативные события — строго ниже с событием-причиной (правило в коде, МП §S8)
    if inp.reg_event_negative:
        triggered.append("R-negative-outcome")
        action = RecommendationAction.DEPRIORITIZE
        basis_parts.append(f"отрицательное событие: {inp.reg_event_negative}")
        risk_parts.append("риск остановки программы подтверждён источником")
        revisit_parts.append(f"пересмотр при возобновлении/опровержении события «{inp.reg_event_negative}»")

    # 2) Права unknown → LICENSE/MANUFACTURE не выше WATCH (правило в коде)
    rights_block = inp.rights_status is RightsStatus.UNKNOWN
    if rights_block and inp.reg_event_negative is None:
        triggered.append("R-rights-unknown")
        action = RecommendationAction.WATCH
        basis_parts.append("права на продукт не подтверждены (unknown) — действие не выше WATCH")
        risk_parts.append("риск блокировки прав до выяснения владельца/территории")
        revisit_parts.append("пересмотр после подтверждения прав (Роспатент/ЕАПВ/лицензиар)")

    # 3) Пороги из конфига + доказательства
    if inp.reg_event_negative is None and not rights_block:
        action = _thresholds_and_evidence(inp, demand, rev, treated, revenue_floor, treated_floor, buf)

    justification = _build_justification(action, inp.molecule_label)

    joined_basis = "; ".join(basis_parts)
    joined_risk = "; ".join(risk_parts)
    missing = [s for s in SIGNED_SCENARIOS if s not in inp.scenario_revenues]
    if missing:
        raise DecisionRulesError(f"scenario_revenues без сценариев: {missing} (facts не подменяются)")
    # v2 (F5.15/F5.16): структурные факты — числа, из которых построено основание
    facts = _build_facts(inp, demand, revenue_floor, treated_floor)
    return Decision(
        program_key=inp.program_key,
        cohort_key=inp.cohort_key,
        action=action,
        primary_basis=joined_basis or "нет оснований",
        primary_risk=joined_risk or "неопределённость",
        revisit_condition="; ".join(revisit_parts) or "пересмотр при новых данных",
        triggered_rule_ids=triggered,
        justification=justification,
        includes_launch_year="запуск" in joined_basis or "запуск" in joined_risk or "launch_year" in joined_risk,
        includes_clinical_uncertainty="неопределённост" in joined_basis + joined_risk,
        includes_rights_limits=rights_block,
        limited_by_unknown_profile=limited,
        facts=facts,
    )


def _thresholds_and_evidence(  # noqa: PLR0917 — сигнатура правила: вход, спрос, пороги, буфер
    inp: DecisionInput,
    demand: DemandResult,
    rev: Decimal,
    treated: int,
    revenue_floor: Decimal,
    treated_floor: int,
    buf: _Basis,
) -> RecommendationAction:
    """Пороги + доказательства → действие (МП §S8; F5-C перенесёт в таблицу конфига)."""
    if rev >= revenue_floor and treated >= treated_floor:
        buf.triggered.extend(["R-revenue-watch-floor", "R-treated-watch-floor"])
        buf.basis.append(f"пороги пройдены: выручка {rev} ≥ {revenue_floor}, когорта {treated} ≥ {treated_floor}")
        strong = inp.evidence_comparable in (Comparable.YES, Comparable.PARTIAL) and inp.evidence_grade in ("A", "B")
        if strong:
            buf.basis.append(f"доказательства grade {inp.evidence_grade}, сопоставимость {inp.evidence_comparable}")
        else:
            buf.basis.append(
                f"доказательства слабые: grade {inp.evidence_grade or 'нет'}, сопоставимость {inp.evidence_comparable}"
            )
        buf.risk.append("клиническая неопределённость II фазы")
        if demand.launch_year:
            buf.basis.append(f"год запуска: {demand.launch_year} (Assumption launch_year)")
        buf.revisit.append("пересмотр при смене цены/доли назначений или появлении конкурента в линии")
        return RecommendationAction.DEVELOP if strong else RecommendationAction.WATCH
    buf.triggered.append("R-below-floors")
    buf.basis.append(f"ниже порогов: выручка {rev} < {revenue_floor} или когорта {treated} < {treated_floor}")
    buf.risk.append("риск рыночной незначительности")
    buf.revisit.append("пересмотр при росте когорты или цены (recalc)")
    return RecommendationAction.WATCH


def _build_justification(action: RecommendationAction, molecule_label: str) -> ActionJustification:
    """Обоснование по стратегии действия (КС слайд 9); точные данные — Волна 3+."""
    return ActionJustification(
        develop=(
            f"продукт {molecule_label}: исследования/права/технологии — по профилю компании (TODO_HUMAN §20 п.2)"
            if action is RecommendationAction.DEVELOP
            else None
        ),
        license=None
        if action is not RecommendationAction.LICENSE
        else "кто распоряжается правами, территория — TODO_HUMAN",
        manufacture=None
        if action is not RecommendationAction.MANUFACTURE
        else "субстанция/ГЛФ, площадка, права — TODO_HUMAN",
        source_ids=[],
    )


def _build_facts(inp: DecisionInput, demand: DemandResult, revenue_floor: Decimal, treated_floor: int) -> DecisionFacts:
    """Структурные факты из входов (числа основания); без подмен base-значениями."""
    return DecisionFacts(
        launch_year=int(demand.launch_year) if demand.launch_year else None,
        revenue_pessimistic=inp.scenario_revenues["pessimistic"],
        revenue_base=inp.scenario_revenues["base"],
        revenue_optimistic=inp.scenario_revenues["optimistic"],
        revenue_horizon_total=demand.revenue_horizon_total,
        thresholds={"revenue_watch": revenue_floor, "treated_watch": Decimal(treated_floor)},
        competitor_count=inp.competitor_count,
        evidence_grade=inp.evidence_grade,
        comparable=inp.evidence_comparable,
    )


def write_decision_log(decision: Decision, chain: Any, out_dir: str) -> None:
    """Решение пишется в цепь (ChainRecordType.DECISION) и в файл артефакта."""
    if isinstance(chain, HashChain):
        chain.append(
            ChainRecordType.DECISION,
            {
                "program_key": decision.program_key,
                "action": decision.action.value,
                "basis": decision.primary_basis,
                "rules": decision.triggered_rule_ids,
            },
        )
    atomic_write_json(f"{out_dir}/decision-{decision.program_key}.json", decision.model_dump(mode="json"))
