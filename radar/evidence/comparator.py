"""S5 Evidence Comparator (МП §S5, КС слайд 8): флаги сопоставимости, НЕ объединённый эффект.

- Популяция: линия, биомаркеры, прошлая терапия — совпадает / частично / нет / неизвестно.
- Дизайн: рандомизация, контроль, ослепление, n.
- Конечная точка: типы НЕСОПОСТАВИМЫ между собой (OS vs rPFS vs ORR).
- Срок наблюдения: разрыв > порога (Assumption) → флаг.
- Грейд A–D по ПРАВИЛАМ ДИЗАЙНА (пороги — Assumption в конфиге).
- Запрет «однорукавное vs рандомизированное» как «лучше/хуже» — явная блокировка.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any


class IncomparableError(Exception):
    """Попытка поставить однорукавное исследование рядом с рандомизированным."""


@dataclass
class TrialEvidence:
    """Минимальный набор для сопоставления (из нормализованных записей Trial)."""

    trial_key: str
    randomized: bool | None  # None = не знаю (не False!)
    control: str | None  # placebo | active | none | unknown
    endpoint_type: str | None  # os | pfs | rpfs | orr | ...
    primary_completion: str | None  # дата ISO или None
    n: int | None
    single_arm: bool | None
    biomarkers: set[str]
    prior_therapy: set[str]
    line: str | None


@dataclass
class ComparisonResult:
    comparable: str  # yes | partial | no | unknown
    reasons: list[str]
    grade: str | None  # A–D по правилам дизайна
    grade_basis: str
    blocked: bool = False  # заблокировано правило однорукавности


def _same_or_unknown(va: str | None, vb: str | None) -> str:
    if va is None or vb is None:
        return "unknown"
    return "yes" if va == vb else "no"


def compare(  # noqa: PLR0912, PLR0915 — ветви = независимые флаги сопоставимости (МП §S5)
    a: TrialEvidence, b: TrialEvidence, config: dict[str, Any]
) -> ComparisonResult:
    """Сравнение двух исследований для «одной» когорты: флаги, не эффект."""
    reasons: list[str] = []
    # ЗАПРЕТ (МП §S5): однорукавное нельзя ставить рядом с рандомизированным
    if (a.single_arm and b.randomized) or (b.single_arm and a.randomized):
        return ComparisonResult(
            comparable="no",
            reasons=["однорукавное исследование не сравнивается с рандомизированным напрямую (МП §S5)"],
            grade=None,
            grade_basis="blocked",
            blocked=True,
        )
    if (a.single_arm or b.single_arm) and not config.get("allow_single_arm_pairs", False):
        reasons.append("однорукавные исследования сопоставимы только как «partial» без ранжирования")

    # популяция: биомаркеры и прошлая терапия — пересечение множеств
    bio_common = a.biomarkers & b.biomarkers
    bio_only_a = a.biomarkers - b.biomarkers
    bio_only_b = b.biomarkers - a.biomarkers
    if not a.biomarkers or not b.biomarkers:
        pop = "unknown"
        reasons.append("биомаркеры не извлечены — сопоставимость популяции неизвестна")
    elif a.biomarkers == b.biomarkers or (bio_common and not (bio_only_a or bio_only_b)):
        pop = "yes"
    elif bio_common:
        pop = "partial"
        reasons.append(f"биомаркеры частично совпадают (общие: {sorted(bio_common)})")
    else:
        pop = "no"
        reasons.append("биомаркеры не совпадают")

    prior_common = a.prior_therapy & b.prior_therapy
    if a.prior_therapy == b.prior_therapy:
        pass
    elif prior_common:
        reasons.append(f"прошлая терапия частично совпадает ({sorted(prior_common)})")
        pop = "partial" if pop in ("yes", "partial") else pop
    else:
        reasons.append("прошлая терапия не совпадает")
        pop = "partial" if pop == "yes" else pop

    line_cmp = _same_or_unknown(a.line, b.line)
    if line_cmp == "no":
        reasons.append("разные линии терапии")
        pop = "no"
    elif line_cmp == "unknown":
        reasons.append("линия терапии неизвестна хотя бы в одном исследовании")
        if pop == "yes":
            pop = "partial"

    # дизайн
    design_cmp = _same_or_unknown(
        "randomized" if a.randomized else ("single" if a.single_arm else None),
        "randomized" if b.randomized else ("single" if b.single_arm else None),
    )
    if design_cmp == "no":
        reasons.append("разный дизайн (рандомизация)")
    control_cmp = _same_or_unknown(a.control, b.control)
    if control_cmp == "no":
        reasons.append("разный контроль (плацебо/активный)")
    if a.n is not None and b.n is not None and abs(a.n - b.n) > config.get("n_gap_flag", 300):
        reasons.append(f"существенная разница n ({a.n} vs {b.n})")

    # конечная точка: типы несопоставимы
    endpoint_cmp = _same_or_unknown(a.endpoint_type, b.endpoint_type)
    if endpoint_cmp == "no":
        reasons.append(f"разные ТИПЫ конечных точек ({a.endpoint_type} vs {b.endpoint_type}) — не ранжировать")
    if endpoint_cmp == "unknown":
        reasons.append("тип конечной точки неизвестен хотя бы в одном")

    # срок наблюдения: разрыв > порога (Assumption в конфиге)
    if a.primary_completion and b.primary_completion:
        gap_days = abs(_iso_days(a.primary_completion) - _iso_days(b.primary_completion))
        threshold = Decimal(str(config.get("observation_gap_days", 365)))
        if gap_days > threshold:
            reasons.append(f"разрыв сроков наблюдения {gap_days} дн. > порога {threshold} дн.")

    comparable = "yes"
    if reasons:
        comparable = (
            "no"
            if any(
                r.startswith(("разные ТИПЫ", "разные линии", "разный дизайн")) or "однорукавное" in r for r in reasons
            )
            else "partial"
        )

    grade, basis = _grade(a, b, config)
    return ComparisonResult(comparable=comparable, reasons=reasons, grade=grade, grade_basis=basis)


def _grade(a: TrialEvidence, b: TrialEvidence, config: dict[str, Any]) -> tuple[str | None, str]:
    """Грейд A–D по ПРАВИЛАМ ДИЗАЙНА (пороги — Assumption; МП §S5)."""
    if a.randomized and b.randomized and a.control in ("placebo", "active") and b.control in ("placebo", "active"):
        min_n = min(x for x in (a.n, b.n) if x is not None) if (a.n and b.n) else None
        if min_n is not None and min_n >= int(config.get("grade_a_min_n", 300)):
            return "A", f"двойное рандомизированное с контролем, n≥{config.get('grade_a_min_n', 300)} (Assumption)"
        return "B", "рандомизированное с контролем, n меньше порога A (Assumption)"
    if a.randomized or b.randomized:
        return "C", "только одно рандомизированное / контроль не совпадает"
    return "D", "однорукавные или I/II фазы — только контекст, не сравнение"


def _iso_days(iso: str) -> int:
    try:
        d = date.fromisoformat(iso[:10])
    except ValueError:
        return 0
    return d.toordinal()
