"""Текстовые примитивы извлечения когорты (F4.1, F4.2, F4.3, F4.5, F4.7).

Секции критериев, поиск терминов с границами слов, негации, subsumes, ECOG.
Спаны несут offset/length/rule_id — провенанс на фрагмент оригинала (F4.9).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

NEGATION_WINDOW = 40  # F4.5: окно негации слева от термина


@dataclass(frozen=True)
class Span:
    """Провенанс на фрагмент текста (МП §S3, F4.9)."""

    text: str
    offset: int
    length: int
    rule_id: str
    section: str  # inclusion | exclusion | other
    negated: bool = False


# --- F4.1 секции -----------------------------------------------------------


def sectionize(text: str, lexicon: dict[str, Any] | None = None) -> list[tuple[str, int, int]]:
    """Разбить текст критериев на секции: (kind, start, end).

    Заголовки берутся из lexicon.sections (EN/RU/JP/ZH). Текст до первого заголовка —
    «other»; нет заголовков — весь текст «other» (в flags будет sections_unknown).
    """
    lex = lexicon or {}
    markers: list[tuple[str, str]] = []
    for kind, words in (lex.get("sections") or {}).items():
        markers.extend((str(word).lower(), kind) for word in words)
    lowered = text.lower()
    hits: list[tuple[int, str, int]] = []
    for word, kind in markers:
        start = lowered.find(word)
        while start != -1:
            hits.append((start, kind, start + len(word)))
            start = lowered.find(word, start + 1)
    if not hits:
        return [("other", 0, len(text))]
    hits.sort()
    sections: list[tuple[str, int, int]] = []
    if hits[0][0] > 0:
        sections.append(("other", 0, hits[0][0]))
    for index, (_start, kind, header_end) in enumerate(hits):
        end = hits[index + 1][0] if index + 1 < len(hits) else len(text)
        sections.append((kind, header_end, end))
    return sections


def _sections_text(text: str, sections: list[tuple[str, int, int]], kind: str) -> str:
    return "\n".join(text[start:end] for k, start, end in sections if k == kind)


# --- F4.2/F4.5 спаны -------------------------------------------------------


_CYRILLIC = re.compile(r"[А-Яа-яЁё]")


def _term_regex(term: str) -> re.Pattern[str]:
    """Границы слова (F4.2): M1 ≠ часть nmCRPC.

    Для русских терминов длиной ≥5 допускается падежное окончание до 3 кириллических
    букв («абиратерона», «доцетаксела»): окончания — отдельная таблица, TODO_HUMAN.
    """
    suffix = r"[А-Яа-яЁё]{0,3}" if _CYRILLIC.search(term) and len(term) >= 5 else ""
    return re.compile(rf"(?<![\w-]){re.escape(term)}{suffix}(?![\w-])", re.IGNORECASE | re.UNICODE)


def _is_negated(text: str, offset: int, negation_markers: list[str]) -> bool:
    """Негация в окне 40 символов слева (F4.5)."""
    window = text[max(0, offset - NEGATION_WINDOW) : offset].lower()
    return any(marker in window for marker in negation_markers)


def find_spans(  # noqa: PLR0917 — параметры правила LF читаются как его аргументы
    text: str,
    terms: list[str],
    rule_id: str,
    section: str,
    negation_markers: list[str],
    base_offset: int = 0,
) -> list[Span]:
    """Все вхождения терминов в тексте секции с офсетами оригинала (base_offset) и негацией."""
    spans: list[Span] = []
    for term in sorted(set(terms), key=len, reverse=True):
        spans.extend(
            Span(
                text=match.group(0),
                offset=match.start() + base_offset,
                length=match.end() - match.start(),
                rule_id=rule_id,
                section=section,
                negated=_is_negated(text, match.start(), negation_markers),
            )
            for match in _term_regex(term).finditer(text)
        )
    return spans


def _drop_subsumed(hits: list[tuple[str, Span]], subsumes: dict[str, list[str]]) -> list[tuple[str, Span]]:
    """Subsumes (F4.3): частный ключ поглощает общие; вложенные спаны не дублируются.

    subsumes: {частный: [общие]} — если частный найден, общие удаляются (mCRPC-текст
    может упоминать mHSPC в анамнезе: это НЕ второй признак когорты).
    Вложенность: спан, целиком лежащий внутри более длинного, отбрасывается.
    """
    present = {key for key, _span in hits}
    drop_keys: set[str] = set()
    for specific, generics in subsumes.items():
        if specific in present:
            drop_keys.update(key for key in generics if key != specific)
    kept: list[tuple[str, Span]] = []
    for key, span in hits:
        if key in drop_keys:
            continue
        contained = any(
            (other is not span)
            and other.offset <= span.offset
            and other.offset + other.length >= span.offset + span.length
            and other.length > span.length
            for _k, other in hits
        )
        if contained:
            continue
        kept.append((key, span))
    return kept


def _biomarker_negative(text: str, span: Span) -> bool:
    """Биомаркер негативен, если маркер негации стоит слева ИЛИ справа (F4.6).

    «BRCA1/2 negative» — маркер справа; окна такие же, как у F4.5 (40 слева / 25 справа).
    """
    left = text[max(0, span.offset - 40) : span.offset].lower()
    right = text[span.offset + span.length : span.offset + span.length + 25].lower()
    markers = ("negative", "wild-type", "wild type", "no mutation", "без мутации", "негативн", "отсутств")
    return any(marker in left or marker in right for marker in markers)


# --- F4.7 ECOG -------------------------------------------------------------


def parse_ecog(text: str) -> tuple[set[str] | None, list[Span]]:
    """ECOG из текста: «ECOG 0-1», «ECOG PS ≤2», «ECOG performance status 1» → множество.

    Диапазоны и неравенства раскрываются в набор допустимых значений; несколько
    упоминаний объединяются. Возвращает (значения | None, спаны).
    """
    pattern = re.compile(
        r"(?:ECOG|СОЗ)(?:\s*(?:PS|performance\s+status))?\s*(?:=|:)?\s*"
        r"(?:(?P<lo>[0-4])\s*(?:-|–|to|or)\s*(?P<hi>[0-4])"
        r"|(?P<op>≤|<=|<|≥|>=|>)?\s*(?P<num>[0-4]))",
        re.IGNORECASE,
    )
    values: set[str] = set()
    spans: list[Span] = []
    for match in pattern.finditer(text):
        if match.group("lo") is not None:
            low, high = int(match.group("lo")), int(match.group("hi"))
            low, high = min(low, high), max(low, high)
            values.update(str(value) for value in range(low, high + 1))
        else:
            operator = (match.group("op") or "").lower()
            number = int(match.group("num"))
            if operator in ("≤", "<=", "<"):
                values.update(str(value) for value in range(0, number + 1))
            elif operator in ("≥", ">=", ">"):
                values.update(str(value) for value in range(number, 5))
            else:
                values.add(str(number))
        spans.append(
            Span(
                text=match.group(0),
                offset=match.start(),
                length=len(match.group(0)),
                rule_id="LF-ecog",
                section="inclusion",
            )
        )
    return (values or None), spans
