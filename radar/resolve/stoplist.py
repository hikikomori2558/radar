"""Стоп-лист кодов разработки в заголовках (F6.1): только КАНДИДАТЫ, не слияние.

Regex-коды по заголовку ловят «PSA-50», «ASCO-2025», «HER-2», годы и шкалы —
они НЕ становятся молекулами; совпадения (не из интервенций) попадают в
review_queue на ревью, автослияние запрещено.
"""

from __future__ import annotations

import re

# Формы, которые НЕ являются кодами разработки
STOPLIST_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^PSA-\d+", re.IGNORECASE),  # уровень PSA
    re.compile(r"^ASCO-\d+", re.IGNORECASE),  # год конгресса
    re.compile(r"^HER-?2", re.IGNORECASE),  # рецептор
    re.compile(r"^(EGFR|ALK|BRAF|KRAS|BRCA)-?\d*$", re.IGNORECASE),  # гены/маркеры
    re.compile(r"^(19|20)\d{2}$"),  # годы (ASCO-2025 после разбора)
    re.compile(r"^(CTCAE|ECOG|KPS|PS)-?\d*$", re.IGNORECASE),  # шкалы
)


def is_development_code(candidate: str) -> bool:
    """Похоже ли на код разработки ZX-#### (верхний регистр + цифры, не из стоп-листа)."""
    if not re.fullmatch(r"[A-Z]{2,4}-\d{2,4}", candidate):
        return False
    return not any(pattern.match(candidate) for pattern in STOPLIST_PATTERNS)


def codes_in_title(title: str) -> list[str]:
    """Коды-КАНДИДАТЫ из заголовка (не молекулы! — только для review_queue)."""
    from radar.resolve.engine import DEV_CODE_RE

    return [code.upper() for code in DEV_CODE_RE.findall(title) if is_development_code(code.upper())]
