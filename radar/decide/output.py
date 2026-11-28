"""Сборка обоснования и журнала решения (F5-C): тексты по стратегии действия."""

from __future__ import annotations

from typing import Any

from contracts.decision import ActionJustification, Decision
from contracts.enums import ChainRecordType, RecommendationAction

from radar.provenance.atomic import atomic_write_json
from radar.provenance.chain import HashChain


def build_justification(action: RecommendationAction, molecule_label: str) -> ActionJustification:
    """Обоснование по стратегии действия (КС слайд 9); детали — Волна 3+ (права/площадки)."""
    return ActionJustification(
        develop=(
            f"продукт {molecule_label}: исследования/права/технологии — по профилю компании"
            if action is RecommendationAction.DEVELOP
            else None
        ),
        license=(
            "права у третьей стороны: кто распоряжается, территория, условия переговоров — Волна 3 (RightsRecord)"
            if action is RecommendationAction.LICENSE
            else None
        ),
        manufacture=(
            "субстанция/ГЛФ, заказчик, перенос технологии, площадка — Волна 3 (RightsRecord)"
            if action is RecommendationAction.MANUFACTURE
            else None
        ),
        source_ids=[],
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
