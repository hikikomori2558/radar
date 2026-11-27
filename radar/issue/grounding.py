"""Number-grounding (МП П7): каждое число в тексте обязано существовать в фактах.

Валидатор принимает текст + список фактов (строковые представления чисел с
форматами: 28 800 000 / 28,800,000 / 720 / 40 000 ₽ / 60% ...). Число в тексте,
не покрытое фактами → текст ОТКЛОНЯЕТСЯ. Процедура работает и для шаблонной
прозы, и для (опциональной) LLM-прозы; пайплайн корректен с LLM выключенным.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from radar.provenance.chain import sha256_hex

NUM_RE = re.compile(r"\d[\d\s\u00a0,]*(?:\.\d+)?")


def _normalize_number(raw: str) -> str:
    """«28 800 000» / «28,800,000» / «28 800 000.50» → канонический вид."""
    cleaned = raw.replace("\u00a0", "").replace(" ", "").replace(",", "")
    if cleaned.endswith("."):
        cleaned = cleaned[:-1]
    try:
        value = float(cleaned)
    except ValueError:
        return cleaned
    if value == int(value):
        return str(int(value))
    return str(value)


@dataclass
class GroundingReport:
    ok: bool
    ungrounded: list[str]  # числа текста, не найденные в фактах
    text_sha256: str


def ground_numbers(text: str, facts: list[str]) -> GroundingReport:
    """Числа текста ⊆ числа фактов (после нормализации разделителей).

    facts — строки-факты (значения + тексты, содержащие числа). Относительные
    доли (60%) нормализуются; числа текста сравниваются по канонической форме.
    """
    fact_numbers = {_normalize_number(n) for fact in facts for n in NUM_RE.findall(fact)}
    ungrounded: list[str] = []
    for match in NUM_RE.finditer(text):
        canon = _normalize_number(match.group(0))
        if canon not in fact_numbers:
            ungrounded.append(match.group(0))
    return GroundingReport(
        ok=not ungrounded,
        ungrounded=ungrounded,
        text_sha256=sha256_hex(text),
    )


def assert_grounded(text: str, facts: list[str]) -> GroundingReport:
    """Отклонить текст при неграндированных числах (МП П7: обязательный валидатор)."""
    report = ground_numbers(text, facts)
    if not report.ok:
        raise ValueError(f"text отклонён: неграндированные числа {report.ungrounded}")
    return report
