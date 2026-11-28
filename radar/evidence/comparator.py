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
from pathlib import Path
from typing import Any

from contracts.enums import Comparable


def load_evidence_rules(path: str | Path | None = None) -> dict[str, Any]:
    """Пороги правил доказательств из config/evidence_rules.yml (без дефолтов в коде)."""
    import yaml

    from radar.paths import config_dir

    target = Path(path) if path else config_dir() / "evidence_rules.yml"
    data: dict[str, Any] = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
    for key in ("grade_a_min_n", "n_gap_flag", "observation_gap_days"):
        if key not in data:
            raise ValueError(f"evidence_rules: нет обязательного ключа {key}")
    return data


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
    comparable: Comparable  # F5.17: enum, не строка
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
            comparable=Comparable.NO,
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

    comparable = Comparable.YES
    if reasons:
        comparable = (
            Comparable.NO
            if any(
                r.startswith(("разные ТИПЫ", "разные линии", "разный дизайн")) or "однорукавное" in r for r in reasons
            )
            else Comparable.PARTIAL
        )

    grade, basis = _grade(a, b, config)
    return ComparisonResult(comparable=comparable, reasons=reasons, grade=grade, grade_basis=basis)


GRADE_ORDER = "ABCD"  # A лучше, D хуже


def grade_single(ev: TrialEvidence, rules: dict[str, Any]) -> tuple[str | None, str]:
    """Грейд A–D по дизайну ОДНОГО исследования (F5.2, пороги — правило из конфига).

    grade_a_min_n — порог n для A (Assumption, config/evidence_rules.yml; без дефолта).
    Неизвестный дизайн → None (грейд не выдумывается).
    """
    threshold = int(rules["grade_a_min_n"])
    if ev.randomized is None:
        return None, "дизайн неизвестен (randomized=unknown)"
    if ev.randomized and ev.control in ("placebo", "active"):
        if ev.n is not None and ev.n >= threshold:
            return "A", f"рандомизированное с контролем, n={ev.n} ≥ {threshold} (Assumption)"
        return "B", f"рандомизированное с контролем, n={ev.n} < {threshold} (Assumption)"
    if ev.randomized:
        return "C", "рандомизированное без контроля/контроль неизвестен"
    return "D", "однорукавное/нерандомизированное — контекст, не сравнение"


def _grade(a: TrialEvidence, b: TrialEvidence, config: dict[str, Any]) -> tuple[str | None, str]:
    """Грейд пары: худший из двух одиночных (не «средний», МП §S5)."""
    grade_a, basis_a = grade_single(a, config)
    grade_b, basis_b = grade_single(b, config)
    if grade_a is None or grade_b is None:
        return None, f"неизвестный дизайн: {basis_a}; {basis_b}"
    worst = max(grade_a, grade_b, key=GRADE_ORDER.index)
    if grade_a == grade_b:
        return worst, basis_a
    return worst, f"худший из двух: {basis_a} | {basis_b}"


def _iso_days(iso: str) -> int:
    try:
        d = date.fromisoformat(iso[:10])
    except ValueError:
        return 0
    return d.toordinal()
