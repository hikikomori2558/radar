"""Контракт решения (МП §S8, КС слайд 9). v2.1 — FIX F5.15/F5.17 (ADR-0011)."""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, ConfigDict, model_validator

from contracts.base import Provenance
from contracts.enums import Comparable, RecommendationAction


class ActionJustification(BaseModel):
    """Состав обоснования по стратегии (КС слайд 9: что требуется обосновать)."""

    model_config = ConfigDict(extra="forbid")

    develop: str | None = None  # какой продукт создать/улучшить, какие исследования, права, технологии
    license: str | None = None  # кто распоряжается правами, территория, что выяснить на переговорах
    manufacture: str | None = None  # субстанция или ГЛФ, заказчик, перенос технологии, площадка, права
    source_ids: list[str] = []


class DecisionFacts(BaseModel):
    """Структурные факты решения (F5.15/F5.16): числа, на которых построено основание.

    includes_* вычисляются из ЭТИХ полей, а не из подстрок текста; break_even_* —
    из детерминированного решателя точек пересмотра.
    """

    model_config = ConfigDict(extra="forbid")

    launch_year: int | None  # None = год запуска неизвестен (не 0-сентинел, ADR-0011)
    revenue_pessimistic: Decimal
    revenue_base: Decimal
    revenue_optimistic: Decimal
    revenue_horizon_total: Decimal | None = None
    thresholds: dict[str, Decimal]  # какие пороги применялись и с какими значениями
    break_even_price: Decimal | None = None  # цена, при которой выручка = порогу
    break_even_share: Decimal | None = None
    break_even_launch_year: int | None = None
    competitor_count: int | None = None
    evidence_grade: str | None = None
    comparable: Comparable | None = None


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
    facts: DecisionFacts  # v2 (F5.15): структурные числа основания
    provenance: list[Provenance] = []

    @model_validator(mode="after")
    def _year_in_basis(self) -> Decision:
        """F5.15: флаг года обязан означать, что ЧИСЛО года реально в основании."""
        if self.includes_launch_year:
            year = self.facts.launch_year
            if year is None:
                raise ValueError("includes_launch_year=True при неизвестном годе запуска запрещено")
            if str(year) not in self.primary_basis:
                raise ValueError(f"includes_launch_year=True, но числа {year} нет в primary_basis")
        return self
