"""Контракты расчёта: Assumption, Scenario, DemandResult (МП §6.2, §S7).

v2 (ADR-0007, FIX F0.7/F3): допущение несёт НАПРАВЛЕНИЕ благоприятности
(favorable) — сценарии определяются по исходу (pessimistic/base/optimistic);
история переопределений — override_log (note не мутируется); цена — с явным
основанием (incl_vat|excl_vat); DemandResult несёт временную ось горизонта
и годовую таблицу выручки.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator

from contracts.base import Provenance
from contracts.enums import AssumptionKind

Favorable = Literal["up", "down", "neutral"]
PriceBasis = Literal["incl_vat", "excl_vat"]


class Assumption(BaseModel):
    """Ключевая сущность проверяемости расчёта.

    ИНВАРИАНТЫ:
    - kind=FACT без source+as_of — невалидно;
    - low <= base <= high;
    - favorable обязателен (v2): сценарии строятся по исходу.
    """

    model_config = ConfigDict(extra="forbid")

    key: str
    unit: str
    kind: AssumptionKind
    low: Decimal
    base: Decimal
    high: Decimal
    favorable: Favorable
    source: str | None = None
    as_of: date | None = None
    note: str
    override_log: list[str] = []  # история переопределений; note не мутируется (F3.6)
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


class PriceAssumption(Assumption):
    """Допущение цены с явным основанием относительно НДС (F3.5)."""

    price_basis: PriceBasis


class ScenarioKind(StrEnum):
    """Имена сценариев v2 — по ИСХОДУ (F3.1). Ключи low/high в конфиге остаются
    диапазоном значений, не исходом."""

    PESSIMISTIC = "pessimistic"
    BASE = "base"
    OPTIMISTIC = "optimistic"


class Override(BaseModel):
    """Одна правка исходных условий (КС слайд 13).

    Семантика v2 (F3.2): scenario=None → заменяет low=base=high (действует во
    всех сценариях); scenario=X → заменяет только значение колонки X.
    """

    model_config = ConfigDict(extra="forbid")

    key: str  # Assumption.key
    value: Decimal
    scenario: ScenarioKind | None = None


class Scenario(BaseModel):
    """Сценарий: согласованный набор колонок допущений (F3.1)."""

    model_config = ConfigDict(extra="forbid")

    kind: ScenarioKind
    launch_year: int
    overrides: list[Override] = []


class DemandViewKind(StrEnum):
    """ДВА ПРЕДСТАВЛЕНИЯ, чётко разделённых (МП §S7) — иначе будут спорить о 720."""

    COHORT = "cohort"  # когортное: все упаковки пациентов, начавших в году
    CALENDAR = "calendar"  # календарное: потреблено внутри года


class DemandResult(BaseModel):
    """Итог расчёта по когорте: воронка → упаковки → выручка (достижимая).

    v2 (F3.3): несёт временную ось — launch_year, горизонт, годовую таблицу
    выручки и накопленный итог; view_note объясняет расхождение представлений
    данными (не молчаливой разницей).
    """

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
    # --- v2 (F3.3) ---
    launch_year: int
    horizon_start: int
    horizon_end: int
    revenue_by_year: dict[int, Decimal]
    revenue_horizon_total: Decimal
    view_note: str = ""

    @model_validator(mode="after")
    def _horizon_consistent(self) -> DemandResult:
        if self.horizon_start > self.horizon_end:
            raise ValueError("horizon_start ≤ horizon_end обязателен")
        if self.revenue_by_year:
            expected = sum(self.revenue_by_year.values(), Decimal(0))
            if self.revenue_horizon_total != expected:
                raise ValueError("revenue_horizon_total обязан равняться сумме revenue_by_year")
            years = set(self.revenue_by_year)
            if years != set(range(self.horizon_start, self.horizon_end + 1)):
                raise ValueError("revenue_by_year обязан покрывать горизонт [horizon_start..horizon_end]")
        return self
