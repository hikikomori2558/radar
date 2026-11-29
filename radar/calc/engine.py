"""S7 Demand & Revenue Engine v2 (МП §S7, ADR-0008, FIX F3): чистые функции, Decimal.

ДВА ПРЕДСТАВЛЕНИЯ (чётко разделены — иначе спорят о 720, МП §S7):
- КОНГОРТНОЕ (COHORT): все упаковки пациентов, НАЧАВШИХ в году, за полный курс
  (совпадает с примером кейса: 120×6×1=720).
- КАЛЕНДАРНОЕ (CALENDAR): потреблено ВНУТРИ календарного года (месячная модель
  от launch_year: uptake-ramp + кривая сохранения).

Сценарии — по ИСХОДУ (F3.1): pessimistic/base/optimistic определяются через
favorable допущений. Горизонт (F3.3): horizon_start/end из конфига, год до
запуска даёт нулевую выручку; revenue_by_year + revenue_horizon_total.

Достижимая выручка: net = price/(1+VAT); company = packs × net × share × (1−discount).
НДС/скидки/доля — Assumption «проверить по регламенту ЖНВЛП/закупок» (F3.5).

Без побочных эффектов; missing-check ДО любого доступа (F3.7).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from typing import Any

from contracts.calc import Assumption, DemandResult, DemandViewKind, ScenarioKind
from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from radar.calc.consts import MONTHS_IN_YEAR
from radar.calc.inputs import value_for

ZERO = Decimal(0)
ONE = Decimal(1)


class MissingAssumptionError(KeyError):
    """Нет допущения для расчёта — «не определено» с перечнем входов, не 0 (МП §S4)."""


REQUIRED_KEYS = (
    "eligible",
    "access_share",
    "prescribing_share",
    "therapy_months",
    "packs_per_month",
    "price_per_pack",
    "vat_rate",
    "discount_rate",
    "company_supply_share",
    "launch_year",
)


def _dec(scenario: ScenarioKind, key: str, values: dict[str, Assumption]) -> Decimal:
    """F3.7: проверка наличия ДО любого доступа — KeyError невозможен."""
    if key not in values:
        raise MissingAssumptionError(key)
    return value_for(values[key], scenario)


def missing_assumptions(values: dict[str, Assumption]) -> list[str]:
    """Перечень недостающих входов (проверяется до любого доступа, F3.7)."""
    return [key for key in REQUIRED_KEYS if key not in values]


def funnel(values: dict[str, Assumption], scenario: ScenarioKind) -> tuple[int, Decimal, Decimal, int]:
    """Воронка КС слайда 8: eligible → access_share → prescribing_share → treated.

    1000 × 60% × 20% = 120 пациентов (точно, Decimal); treated — к полу.
    """
    eligible = int(_dec(scenario, "eligible", values))
    access = _dec(scenario, "access_share", values)
    prescribing = _dec(scenario, "prescribing_share", values)
    treated_exact = Decimal(eligible) * access * prescribing
    treated = int(treated_exact.to_integral_value(rounding=ROUND_FLOOR))
    return eligible, access, prescribing, treated


def packs_cohort_view(treated: int, values: dict[str, Assumption], scenario: ScenarioKind) -> Decimal:
    """КОНГОРТНОЕ представление: treated × months × packs_per_month (полный курс)."""
    months = _dec(scenario, "therapy_months", values)
    packs_per_month = _dec(scenario, "packs_per_month", values)
    return Decimal(treated) * months * packs_per_month


def survival_curve(month_index: int, months_on_therapy: Decimal, kind: str = "fixed") -> Decimal:
    """Кривая сохранения на терапии S(t) (F3.4):
    - fixed (дефолт, = кейс): пациент на терапии ровно therapy_months месяцев;
    - exponential: S(t) = 0.5 ** (t / therapy_months);
    - table: табличная кривая вертикали (TODO_HUMAN — не реализовано).
    """
    if month_index <= 0:
        return ONE
    if kind == "fixed":
        # ровно N месяцев приёма: индексы 0..N-1 (январь..июнь при старте 1 января)
        return ONE if month_index < months_on_therapy else ZERO
    if kind == "exponential":
        return Decimal("0.5") ** (Decimal(month_index) / months_on_therapy)
    raise ValueError(f"survival kind не поддерживается: {kind!r} (table — TODO_HUMAN)")


def monthly_packs(
    treated: int,
    values: dict[str, Assumption],
    scenario: ScenarioKind,
    *,
    months_in_year: int,
    ramp_months: int,
    months_since_launch_start: int,
    survival_kind: str,
) -> list[Decimal]:
    """Месячная модель (F3.3/F3.4): упаковки по месяцам года наблюдения.

    m-й месяц года: m_since_launch = months_since_launch_start + m − 1;
    uptake(m) = min((m_since_launch+1)/ramp_months, 1); inflow_m = treated/12 × uptake;
    active_m = Σ_{k=1..m} inflow_k × S(m−k); packs_m = active_m × packs_per_month.
    """
    months_on_therapy = _dec(scenario, "therapy_months", values)
    packs_per_month = _dec(scenario, "packs_per_month", values)
    out: list[Decimal] = []
    for m in range(1, months_in_year + 1):
        active = ZERO
        for k in range(1, m + 1):
            # F3.4: ramp_months <= 1 → ВСЕ пациенты стартуют в первом месяце (январе запуска):
            # тогда CALENDAR сходится к COHORT точно (тест-согласование); при ramp>1 —
            # равномерный приток treated/12 × uptake(k).
            if ramp_months <= 1:
                inflow_k = Decimal(treated) if k == 1 else ZERO
            else:
                uptake_k = min(Decimal(months_since_launch_start + k) / Decimal(ramp_months), ONE)
                inflow_k = (Decimal(treated) / Decimal(months_in_year)) * uptake_k
            active += inflow_k * survival_curve(m - k, months_on_therapy, survival_kind)
        out.append(active * packs_per_month)
    return out


def packs_calendar_view(
    treated: int,
    values: dict[str, Assumption],
    scenario: ScenarioKind,
    *,
    months_in_year: int,
    ramp_months: int,
    observation_year: int,
    survival_kind: str = "fixed",
) -> Decimal:
    """КАЛЕНДАРНОЕ представление: потребление внутри observation_year.

    Год до запуска → 0 (F3.3). Месячная модель — monthly_packs().
    """
    launch_year = int(_dec(scenario, "launch_year", values))
    if observation_year < launch_year:
        return ZERO
    months_since_launch_start = (observation_year - launch_year) * months_in_year
    return sum(
        monthly_packs(
            treated,
            values,
            scenario,
            months_in_year=months_in_year,
            ramp_months=ramp_months,
            months_since_launch_start=months_since_launch_start,
            survival_kind=survival_kind,
        ),
        ZERO,
    )


def revenue(packs: Decimal, values: dict[str, Assumption], scenario: ScenarioKind) -> Decimal:
    """Достижимая выручка компании (Decimal, F3.5).

    net_price = price / (1 + VAT); company = packs × net_price × share × (1 − discount).
    НДС/скидки/доля — Assumption «проверить по регламенту ЖНВЛП/закупок».
    """
    price = _dec(scenario, "price_per_pack", values)
    vat = _dec(scenario, "vat_rate", values)
    discount = _dec(scenario, "discount_rate", values)
    share = _dec(scenario, "company_supply_share", values)
    net_price = price / (ONE + vat)
    return packs * net_price * share * (ONE - discount)


@dataclass
class CalcResult:
    result: DemandResult
    derived: dict[str, Any]  # treated/packs/revenue/… + eligible_source (F3.8)


class Horizon(BaseModel):
    """Горизонт оценки из конфига (F3.3): год начала/конца, год оценки."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    start: int
    end: int
    view_year: int

    @model_validator(mode="after")
    def _consistent(self) -> Horizon:
        if self.start > self.end:
            raise ValueError(f"horizon: start {self.start} > end {self.end}")
        if not (self.start <= self.view_year <= self.end):
            raise ValueError(f"view_year {self.view_year} вне горизонта [{self.start}..{self.end}]")
        return self


class CalcConfig(BaseModel):
    """Схема конфига расчёта (F3.6): pydantic, обязательные ключи, без .get-default."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    horizon: Horizon
    ramp_months: int
    survival_kind: str

    @field_validator("ramp_months")
    @classmethod
    def _ramp_positive(cls, value: int) -> int:
        if value <= 0:
            raise ValueError(f"ramp_months обязан быть > 0, получено {value}")
        return value

    @field_validator("survival_kind")
    @classmethod
    def _survival_known(cls, value: str) -> str:
        if value not in ("fixed", "exponential", "table"):
            raise ValueError(f"survival_kind: fixed|exponential|table, получено {value!r}")
        if value == "table":
            raise ValueError("survival_kind=table — TODO_HUMAN (табличная кривая вертикали)")
        return value

    @classmethod
    def from_mapping(cls, config: dict[str, Any]) -> CalcConfig:
        try:
            horizon_payload = {
                "start": int(config["horizon_start"]),
                "end": int(config["horizon_end"]),
                "view_year": int(config["view_year"]),
            }
            ramp_months = int(config["ramp_months"])
            survival_kind = str(config["survival_kind"])
        except KeyError as e:
            raise ValueError(f"config расчёта: отсутствует обязательный ключ {e} (FIX §0.3)") from e
        return cls(horizon=Horizon(**horizon_payload), ramp_months=ramp_months, survival_kind=survival_kind)


def _view_note(  # noqa: PLR0917 — подпись из данных расчёта
    view: DemandViewKind, horizon: Horizon, launch_year: int, ramp_months: int, survival_kind: str, packs: Decimal
) -> str:
    """view_note из данных (F3.4): объясняет расхождение представлений."""
    if view is DemandViewKind.COHORT:
        return (
            f"когортное: полный курс начавших в году; горизонт {horizon.start}..{horizon.end}; "
            f"запуск {launch_year}; survival={survival_kind}"
        )
    return (
        f"календарное: потреблено внутри года оценки {horizon.view_year}; ramp {ramp_months} мес.; "
        f"запуск {launch_year}; survival={survival_kind}; packs в году оценки={packs}"
    )


def compute(  # noqa: PLR0917 — сигнатура расчёта: входы/сценарий/представление/конфиг/листья
    values: dict[str, Assumption],
    scenario: ScenarioKind,
    view: DemandViewKind = DemandViewKind.COHORT,
    cohort_key: str = "cohort",
    config: dict[str, Any] | None = None,
    eligible_override: int | None = None,
    eligible_is_upper_bound: bool = False,
    cohort_size_missing: bool = False,
) -> CalcResult:
    """Полный расчёт по одному сценарию и представлению. Чистая функция.

    Нет входов → not_defined=True + missing_inputs (МП §S4: «не определено», не 0).
    F3.8: eligible_override (из листьев алгебры когорт) приоритетнее Assumption;
    источник фиксируется в derived["eligible_source"] = leaves|leaves-upper|assumption.
    """
    cfg = CalcConfig.from_mapping(config or {})
    missing = missing_assumptions(values)
    if missing:
        res = DemandResult(
            cohort_key=cohort_key,
            scenario=scenario,
            view=view,
            eligible=0,
            access_share=ZERO,
            prescribing_share=ZERO,
            treated=0,
            patient_months=ZERO,
            packs=ZERO,
            net_price_per_pack=ZERO,
            revenue=ZERO,
            assumption_keys=sorted(values.keys()),
            not_defined=True,
            missing_inputs=missing,
            launch_year=0,
            horizon_start=0,
            horizon_end=0,
            revenue_by_year={},
            revenue_horizon_total=ZERO,
            view_note="",
        )
        return CalcResult(result=res, derived={})

    # ADR-0018 (D-01, МП §S4): численность когорты НЕИЗВЕСТНА (алгебра листьев
    # вернула missing) → «не определено», а НЕ учебный eligible из конфига.
    # Учебное значение легально только там, где вызывающий ОСОЗНАННО считает по
    # допущению (synthetic-прогон) и помечает eligible_source="assumption".
    if cohort_size_missing:
        launch_year_now = int(_dec(scenario, "launch_year", values))
        horizon_now = cfg.horizon
        res = DemandResult(
            cohort_key=cohort_key,
            scenario=scenario,
            view=view,
            eligible=0,
            access_share=value_for(values["access_share"], scenario),
            prescribing_share=value_for(values["prescribing_share"], scenario),
            treated=0,
            patient_months=ZERO,
            packs=ZERO,
            net_price_per_pack=ZERO,
            revenue=ZERO,
            assumption_keys=sorted(values.keys()),
            not_defined=True,
            missing_inputs=["eligible"],
            launch_year=launch_year_now,
            horizon_start=horizon_now.start,
            horizon_end=horizon_now.end,
            revenue_by_year={},
            revenue_horizon_total=ZERO,
            view_note="нет численности когорты (источник отсутствует) — расчёт не определён (ADR-0018)",
        )
        return CalcResult(result=res, derived={"eligible_source": "missing"})

    eligible, access, prescribing, treated = funnel(values, scenario)
    eligible_source = "assumption"
    if eligible_override is not None and eligible_override >= 0:
        eligible = eligible_override
        treated = int((Decimal(eligible_override) * access * prescribing).to_integral_value(rounding=ROUND_FLOOR))
        eligible_source = "leaves-upper" if eligible_is_upper_bound else "leaves"
    months = _dec(scenario, "therapy_months", values)
    launch_year = int(_dec(scenario, "launch_year", values))
    horizon = cfg.horizon
    revenue_by_year: dict[int, Decimal] = {}
    for year in range(horizon.start, horizon.end + 1):
        # W0-f (D-10, модель F3.3): горизонт — ПОТРЕБЛЕНИЕ по годам (календарное
        # представление) — ramp и кривая сохранения видимы; когортное «полный
        # курс начавших в году» остаётся для ТЕКУЩЕЙ выручки (ниже), там годы
        # плоские по определению представления
        packs_year = packs_calendar_view(
            treated,
            values,
            scenario,
            months_in_year=MONTHS_IN_YEAR,
            ramp_months=cfg.ramp_months,
            observation_year=year,
            survival_kind=cfg.survival_kind,
        )
        revenue_by_year[year] = revenue(packs_year, values, scenario)
    revenue_horizon_total = sum(revenue_by_year.values(), ZERO)

    # «текущая» выручка для порогов: когортная за год запуска (кейс) либо календарная года оценки.
    # Когортная НЕ гейтится горизонтом: выручка за курс начавших в launch_year — легальная
    # величина вне зависимости от окна оценки (в horizon она не входит, но решение — по ней).
    if view is DemandViewKind.COHORT:
        packs = packs_cohort_view(treated, values, scenario)
        revenue_current = revenue(packs, values, scenario)
    else:
        packs = packs_calendar_view(
            treated,
            values,
            scenario,
            months_in_year=MONTHS_IN_YEAR,
            ramp_months=cfg.ramp_months,
            observation_year=horizon.view_year,
            survival_kind=cfg.survival_kind,
        )
        revenue_current = revenue(packs, values, scenario)
    patient_months = Decimal(treated) * months
    price = value_for(values["price_per_pack"], scenario)
    vat = _dec(scenario, "vat_rate", values)
    net_price = price / (ONE + vat)

    view_note = _view_note(view, horizon, launch_year, cfg.ramp_months, cfg.survival_kind, packs)
    res = DemandResult(
        cohort_key=cohort_key,
        scenario=scenario,
        view=view,
        eligible=eligible,
        access_share=access,
        prescribing_share=prescribing,
        treated=treated,
        patient_months=patient_months,
        packs=packs,
        net_price_per_pack=net_price,
        revenue=revenue_current,
        assumption_keys=sorted(values.keys()),
        not_defined=False,
        missing_inputs=[],
        launch_year=launch_year,
        horizon_start=horizon.start,
        horizon_end=horizon.end,
        revenue_by_year=revenue_by_year,
        revenue_horizon_total=revenue_horizon_total,
        view_note=view_note,
    )
    return CalcResult(
        result=res,
        derived={
            "treated": Decimal(treated),
            "packs": packs,
            "revenue": revenue_current,
            "revenue_horizon_total": revenue_horizon_total,
            "launch_year": Decimal(launch_year),
            "eligible_source": eligible_source,  # F3.8: leaves | leaves-upper | assumption
        },
    )


def round_packs_up_for_patient(daily_dose_units: Decimal, days: int, units_per_pack: int) -> int:
    """Упаковки из дозировки (МП §S7): ceil(суточная доза × дней / единиц в упаковке)."""
    needed = (daily_dose_units * Decimal(days)) / Decimal(units_per_pack)
    return int(needed.to_integral_value(rounding=ROUND_CEILING))
