"""S7 Demand & Revenue Engine (МП §S7, КС слайды 8, 13): чистые функции, Decimal.

ДВА ПРЕДСТАВЛЕНИЯ (чётко разделены — иначе спорят о 720, МП §S7):
- КОНГОРТНОЕ (DemandViewKind.COHORT): все упаковки пациентов, НАЧАВШИХ в году,
  за полный курс — совпадает с примером кейса (120×6×1=720).
- КАЛЕНДАРНОЕ (DemandViewKind.CALENDAR): потреблено ВНУТРИ календарного года.

Достижимая выручка: gross = packs × price; net = gross / (1 + VAT); company =
net × supply_share × (1 − discount). Все параметры — Assumption; НДС/скидки/доля —
«проверить по регламенту ЖНВЛП/закупок» (МП §S7). Без побочных эффектов.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_CEILING, Decimal
from typing import Any

from contracts.calc import Assumption, DemandResult, DemandViewKind, ScenarioKind

from radar.calc.consts import MONTHS_IN_YEAR, OBSERVATION_YEAR_DEFAULT, RAMP_MONTHS_DEFAULT
from radar.calc.inputs import value_for

ZERO = Decimal(0)
ONE = Decimal(1)


class MissingAssumptionError(Exception):
    """Нет допущения для расчёта — «не определено» с перечнем входов, не 0 (МП §S4)."""


def _dec(a: Assumption, scenario: ScenarioKind, key: str, values: dict[str, Assumption]) -> Decimal:
    if key not in values:
        raise MissingAssumptionError(key)
    return value_for(a, scenario)


def funnel(values: dict[str, Assumption], scenario: ScenarioKind) -> tuple[int, Decimal, Decimal, int]:
    """Воронка КС слайда 8: eligible → access_share → prescribing_share → treated.

    1000 × 60% × 20% = 120 пациентов (точно, Decimal). treated — целое (пациенты
    считаются целыми; дробная часть отбрасывается к полу).
    """
    eligible = int(_dec(values["eligible"], scenario, "eligible", values))
    access = _dec(values["access_share"], scenario, "access_share", values)
    prescribing = _dec(values["prescribing_share"], scenario, "prescribing_share", values)
    treated_exact = Decimal(eligible) * access * prescribing
    treated = int(treated_exact.to_integral_value(rounding="ROUND_FLOOR"))
    return eligible, access, prescribing, treated


def packs_cohort_view(treated: int, values: dict[str, Assumption], scenario: ScenarioKind) -> Decimal:
    """КОНГОРТНОЕ представление: treated × months × packs_per_month (полный курс)."""
    months = _dec(values["therapy_months"], scenario, "therapy_months", values)
    packs_per_month = _dec(values["packs_per_month"], scenario, "packs_per_month", values)
    return Decimal(treated) * months * packs_per_month


def survival_curve(month_index: int, median_months: Decimal) -> Decimal:
    """Кривая сохранения на терапии S(t): параметрически по медиане длительности
    (МП §S7). S(0)=1; S(t) = 0.5 ** (t / median) — экспоненциальная модель;
    табличная замена — в вертикали (пока не реализовано, документировано)."""
    if month_index <= 0:
        return ONE
    return Decimal("0.5") ** (Decimal(month_index) / median_months)


def packs_calendar_view(
    treated: int,
    values: dict[str, Assumption],
    scenario: ScenarioKind,
    months_in_year: int,
    ramp_months: int,
) -> Decimal:
    """КАЛЕНДАРНОЕ представление: потребление внутри года.

    new_m — новые пациенты в месяц (годовой приток/12 × ramp после запуска);
    active_m = Σ_k new_k × S(m−k); packs_m = active_m × packs_per_month.
    """
    months = _dec(values["therapy_months"], scenario, "therapy_months", values)
    packs_per_month = _dec(values["packs_per_month"], scenario, "packs_per_month", values)
    launch_year = int(value_for(values["launch_year"], scenario))
    year = int(value_for(values["view_year"], scenario)) if "view_year" in values else OBSERVATION_YEAR_DEFAULT
    if year < launch_year:
        return ZERO
    ramp_share = min(Decimal(months_in_year) / Decimal(ramp_months), ONE) if ramp_months > 0 else ONE
    inflow_month = (Decimal(treated) / Decimal(months_in_year)) * ramp_share
    total = ZERO
    for m in range(1, months_in_year + 1):
        active = ZERO
        for k in range(1, m + 1):
            active += inflow_month * survival_curve(m - k, months)
        total += active * packs_per_month
    return total


def revenue(packs: Decimal, values: dict[str, Assumption], scenario: ScenarioKind) -> Decimal:
    """Достижимая выручка компании (Decimal).

    net_price = price / (1 + VAT); company = packs × net_price × share × (1 − discount).
    НДС/скидки/доля — Assumption «проверить по регламенту ЖНВЛП/закупок».
    """
    price = _dec(values["price_per_pack"], scenario, "price_per_pack", values)
    vat = _dec(values["vat_rate"], scenario, "vat_rate", values)
    discount = _dec(values["discount_rate"], scenario, "discount_rate", values)
    share = _dec(values["company_supply_share"], scenario, "company_supply_share", values)
    net_price = price / (ONE + vat)
    return packs * net_price * share * (ONE - discount)


@dataclass
class CalcResult:
    result: DemandResult
    derived: dict[str, Decimal]  # treated/packs/revenue для порогов и diff


def compute(
    values: dict[str, Assumption],
    scenario: ScenarioKind,
    view: DemandViewKind = DemandViewKind.COHORT,
    cohort_key: str = "cohort",
    config: dict[str, Any] | None = None,
) -> CalcResult:
    """Полный расчёт по одному сценарию и представлению. Чистая функция.

    Нет входов → not_defined=True + missing_inputs (МП §S4: «не определено», не 0).
    """
    config = config or {}
    required = ["eligible", "access_share", "prescribing_share", "therapy_months", "packs_per_month", "price_per_pack"]
    missing: list[str] = [key for key in required if key not in values]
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
        )
        return CalcResult(result=res, derived={})

    eligible, access, prescribing, treated = funnel(values, scenario)
    months = _dec(values["therapy_months"], scenario, "therapy_months", values)
    if view is DemandViewKind.COHORT:
        packs = packs_cohort_view(treated, values, scenario)
    else:
        packs = packs_calendar_view(
            treated,
            values,
            scenario,
            int(config.get("months_in_year", MONTHS_IN_YEAR)),
            int(config.get("ramp_months", RAMP_MONTHS_DEFAULT)),
        )
    patient_months = Decimal(treated) * months
    rev = revenue(packs, values, scenario)
    price = value_for(values["price_per_pack"], scenario)
    vat = _dec(values["vat_rate"], scenario, "vat_rate", values)
    net_price = price / (ONE + vat)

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
        revenue=rev,
        assumption_keys=sorted(values.keys()),
        not_defined=False,
        missing_inputs=[],
    )
    return CalcResult(result=res, derived={"treated": Decimal(treated), "packs": packs, "revenue": rev})


def round_packs_up_for_patient(daily_dose_units: Decimal, days: int, units_per_pack: int) -> int:
    """Упаковки из дозировки (МП §S7): ceil(суточная доза × дней / единиц в упаковке)."""
    needed = (daily_dose_units * Decimal(days)) / Decimal(units_per_pack)
    return int(needed.to_integral_value(rounding=ROUND_CEILING))
