"""Контракты расчёта: Assumption, Scenario, DemandResult (МП §6.2, §S7)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, model_validator

from contracts.base import Provenance
from contracts.enums import AssumptionKind


class Assumption(BaseModel):
    """Ключевая сущность проверяемости расчёта.

    ИНВАРИАНТЫ:
    - kind=FACT без source+as_of — невалидно;
    - low <= base <= high.
    """

    model_config = ConfigDict(extra="forbid")

    key: str
    unit: str
    kind: AssumptionKind
    low: Decimal
    base: Decimal
    high: Decimal
    source: str | None = None
    as_of: date | None = None
    note: str
    provenance: list[Provenance] = []

    @model_validator(mode="after")
    def _invariants(self) -> Assumption:
        if self.kind is AssumptionKind.FACT and (self.source is None or self.as_of is None):
            raise ValueError("kind=FACT требует source и as_of (МП §6.2)")
        if self.kind is AssumptionKind.FACT and self.source is not None and not self.source.strip():
            raise ValueError("kind=FACT требует непустой source (ADR-0005)")
        if not (self.low <= self.base <= self.high):
            raise ValueError("требуется low <= base <= high")
        return self


class ScenarioKind(StrEnum):
    LOW = "low"
    BASE = "base"
    HIGH = "high"


class Override(BaseModel):
    """Одна правка исходных условий для пересчёта (КС слайд 13: сменить цену/долю/год)."""

    model_config = ConfigDict(extra="forbid")

    key: str  # Assumption.key
    value: Decimal
    scenario: ScenarioKind | None = None  # None = во все сценарии


class Scenario(BaseModel):
    """Сценарий low/base/high по цене, доле назначений, доступу, длительности, году выхода."""

    model_config = ConfigDict(extra="forbid")

    kind: ScenarioKind
    launch_year: int
    overrides: list[Override] = []


class DemandViewKind(StrEnum):
    """ДВА ПРЕДСТАВЛЕНИЯ, чётко разделённых (МП §S7) — иначе будут спорить о 720."""

    COHORT = "cohort"  # когортное: все упаковки пациентов, начавших в году
    CALENDAR = "calendar"  # календарное: потреблено внутри года


class DemandResult(BaseModel):
    """Итог расчёта по когорте: воронка → упаковки → выручка (достижимая)."""

    model_config = ConfigDict(extra="forbid")

    cohort_key: str
    scenario: ScenarioKind
    view: DemandViewKind
    eligible: int
    access_share: Decimal
    prescribing_share: Decimal
    treated: int
    patient_months: Decimal
    packs: Decimal
    net_price_per_pack: Decimal
    revenue: Decimal  # достижимая выручка компании (после НДС/наценок/доли поставок)
    assumption_keys: list[str]  # все входы прослеживаются до Assumption.key
    not_defined: bool = False  # True = «не определено» + missing_inputs (МП §S4)
    missing_inputs: list[str] = []
