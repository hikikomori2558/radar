"""Контракт решения (МП §S8, КС слайд 9)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from contracts.base import Provenance
from contracts.enums import RecommendationAction


class ActionJustification(BaseModel):
    """Состав обоснования по стратегии (КС слайд 9: что требуется обосновать)."""

    model_config = ConfigDict(extra="forbid")

    develop: str | None = (
        None  # какой продукт создать/улучшить, какие исследования, права, технологии
    )
    license: str | None = None  # кто распоряжается правами, территория, что выяснить на переговорах
    manufacture: str | None = (
        None  # субстанция или ГЛФ, заказчик, перенос технологии, площадка, права
    )
    source_ids: list[str] = []


class Decision(BaseModel):
    """Выход S8. Все четыре поля ОБЯЗАТЕЛЬНЫ; WATCH и DEPRIORITIZE —
    полноценные результаты (МП §S8, КС слайд 9)."""

    model_config = ConfigDict(extra="forbid")

    program_key: str
    cohort_key: str
    action: RecommendationAction
    primary_basis: str  # главное основание
    primary_risk: str  # основной риск
    revisit_condition: str  # условие пересмотра (при какой цене/доле/дате меняется)
    triggered_rule_ids: list[str]  # какие правила сработали (П-вывод: ссылка на правило)
    justification: ActionJustification
    includes_launch_year: bool  # год запуска отражён в основании (КС проверяемость)
    includes_clinical_uncertainty: bool
    includes_rights_limits: bool
    limited_by_unknown_profile: bool = False  # профиль компании TODO_HUMAN → пометка
    provenance: list[Provenance] = []
