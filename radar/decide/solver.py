"""Решатель точек пересмотра (F5.16): break_even_price / share / launch_year.

Выручка линейна по цене (путь «упаковки × цена» без округлений) и по ДОЛЕ НАЗНАЧЕНИЙ
с точностью до пола воронки (treated = floor(eligible × access × prescribing)) —
решатель учитывает пол; шаг квантования — копейка для цены, 0.0001 для доли.

Гарантия (проверяется тестами подстановкой через compute()):
- при найденной цене/доле выручка ≥ порога, а на шаг меньше — уже < порога;
- launch_year* — последний год запуска, при котором revenue_horizon_total ≥ порога.

revenue_base ≤ 0 / неизвестные входы → None (точки пересмотра не выдумываются).
"""

from __future__ import annotations

from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal

PRICE_STEP = Decimal("0.01")  # копейка
SHARE_STEP = Decimal("0.0001")  # доля назначений с точностью 0.01 п.п.
ZERO = Decimal("0")


def _ceil_div(a: Decimal, b: Decimal) -> int:
    """ceil(a/b) для Decimal (// у Decimal TRUNCATES, а не floor — урок решателя)."""
    return int((a / b).to_integral_value(rounding=ROUND_CEILING))


def break_even_price(
    price_base: Decimal, revenue_base: Decimal, threshold: Decimal, step: Decimal = PRICE_STEP
) -> Decimal | None:
    """Минимальная цена упаковки, при которой выручка ≥ порога (линейность по цене)."""
    if revenue_base <= ZERO or price_base <= ZERO or threshold <= ZERO:
        return None
    raw = price_base * threshold / revenue_base
    return (raw / step).to_integral_value(rounding=ROUND_CEILING) * step


def break_even_share(  # noqa: PLR0917 — сигнатура решателя: воронка + база + порог
    eligible: int,
    access_share: Decimal,
    prescribing_base: Decimal,
    revenue_base: Decimal,
    threshold: Decimal,
    step: Decimal = SHARE_STEP,
) -> Decimal | None:
    """Минимальная доля назначений, при которой выручка ≥ порога (с полом воронки).

    treated = floor(eligible × access × prescribing); ищем минимальное s на сетке
    step, при котором treated × выручка-на-пациента ≥ порога.
    """
    if revenue_base <= ZERO or threshold <= ZERO or eligible <= 0:
        return None
    if access_share <= ZERO or prescribing_base <= ZERO:
        return None
    treated_base = int((Decimal(eligible) * access_share * prescribing_base).to_integral_value(rounding=ROUND_FLOOR))
    if treated_base <= 0:
        return None
    revenue_per_treated = revenue_base / Decimal(treated_base)
    min_treated = _ceil_div(threshold, revenue_per_treated)
    raw_share = Decimal(min_treated) / (Decimal(eligible) * access_share)
    return (raw_share / step).to_integral_value(rounding=ROUND_CEILING) * step


def break_even_launch_year(
    horizon_start: int, horizon_end: int, annual_revenue: Decimal, threshold: Decimal
) -> int | None:
    """Последний год запуска, при котором revenue_horizon_total ≥ порога.

    total(Y) = annual_revenue × число лет горизонта с года запуска (fixed-выживаемость,
    одинаковая когорта в год). None = порог недостижим в горизонте.
    """
    if annual_revenue <= ZERO or threshold <= ZERO or horizon_end < horizon_start:
        return None
    years_needed = _ceil_div(threshold, annual_revenue)
    latest = horizon_end - years_needed + 1
    if latest < horizon_start:
        return None
    return latest
