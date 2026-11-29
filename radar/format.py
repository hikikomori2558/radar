"""Форматирование чисел для ЧЕЛОВЕЧЕСКИХ текстов (MECHANISM_PLAN §W0-c, D-04).

Decimal-шум («28800000.0», «1536000.000…») в досье/основаниях запрещён.
Функции ЕДИНЫ для текста решателя и для whitelist grounding'а (П7): факт и
его отображение в тексте обязаны нормализоваться одинаково, иначе
assert_grounded честно отклонит рендер.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal


def format_money(value: Decimal | int | str) -> str:
    """Деньги: целые рубли с пробелами. Decimal('28800000.0') → «28 800 000»."""
    whole = Decimal(str(value)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return f"{int(whole):,}".replace(",", " ")


def format_share(value: Decimal | int | float | str) -> str:
    """Доля в процентах: 0.07 → «7%», 0.075 → «7.5%», Decimal('0.2') → «20%»."""
    pct = Decimal(str(value)) * 100
    quantized = pct.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP).normalize()
    text = format(quantized, "f").rstrip("0").rstrip(".")
    if text in ("", "-0"):
        text = "0"
    return f"{text}%"


def format_count(value: Decimal | int | str) -> str:
    """Целые количества (пациенты/упаковки/год): без дробной части и шума."""
    whole = Decimal(str(value)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return f"{int(whole):,}".replace(",", " ")
