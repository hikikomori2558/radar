"""Пациенто-циклы (КС материалы п.4): 100 стартов, 80% и 60% к циклам 2/3 → 240 упаковок."""

from __future__ import annotations

from decimal import Decimal

from radar.calc.engine import survival_curve


def test_patient_cycles_240() -> None:
    """Пример КС: 100 пациентов, к началу 2-го цикла 80%, 3-го 60% → 100+80+60=240 упаковок
    при расходе 1 упаковки на цикл."""
    starts = Decimal(100)
    shares = [Decimal(1), Decimal("0.8"), Decimal("0.6")]  # доли получивших цикл k
    packs = sum(starts * share for share in shares)
    assert packs == Decimal("240")


def test_survival_curve_matches_hypothesis_concept() -> None:
    """Кривая сохранения S(t) — доля продолжающих к месяцу t (экспоненциальная модель
    по медиане; табличная замена — в вертикали)."""
    assert survival_curve(0, Decimal(6)) == Decimal(1)
    # к месяцу, равному медиане, ровно половина
    assert survival_curve(6, Decimal(6), "exponential") == Decimal("0.5")
