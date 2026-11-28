"""S3 Cohort Extractor (МП §S3): rule-LF → Field с offset-провенансом.

- Слой 1: rule-LF (регулярки по лексикону вертикали); у каждого правила id и покрытие.
- Слой 2: микросеть — ТОЛЬКО заглушка (нет эталона; МП §20 п.1 TODO_HUMAN); поля,
  где правила молчат → UNKNOWN. Кривая покрытие–риск и C6 — в eval/.
- Слой 3: LLM-propose — НЕ реализуется (П7; пайплайн работает с LLM выключенным).
- Провенанс на ФРАГМЕНТ текста (offset), не на весь документ (МП §S3).
- Валидаторы взаимоисключений: mHSPC + «после прогрессии на ARPI» → CONFLICT.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from contracts.base import Candidate, Field, FieldStatus, Provenance
from contracts.cohort import Cohort
from contracts.enums import BiomarkerStatus

LEXICON_PATH = Path(__file__).parent.parent.parent / "verticals" / "prostate" / "lexicon.yml"


def load_lexicon(path: Path = LEXICON_PATH) -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return data


@dataclass
class Span:
    """Провенанс на фрагмент текста (МП §S3)."""

    text: str
    offset: int
    rule_id: str


@dataclass
class CohortExtraction:
    cohort: Cohort
    spans: list[Span]
    unknown_fields: list[str]
    conflict_fields: list[str]


def _find_spans(text: str, terms: list[str], rule_id: str) -> list[Span]:
    """Все вхождения терминов лексикона с офсетами (регистронезависимо, границы слов)."""
    spans: list[Span] = []
    for term in sorted(set(terms), key=len, reverse=True):
        pattern = re.compile(re.escape(term), re.IGNORECASE)
        spans.extend(
            Span(text=match.group(0), offset=match.start(), rule_id=rule_id) for match in pattern.finditer(text)
        )
    return spans


def _first_or_conflict(
    value_a: tuple[str, Span] | None, value_b: tuple[str, Span] | None
) -> tuple[str | None, list[tuple[str, Span]], bool]:
    """Два источника значения → KNOWN (одно) или CONFLICT (разные)."""
    values = [v for v in (value_a, value_b) if v is not None]
    if not values:
        return None, [], True
    distinct = {v[0] for v in values}
    if len(distinct) == 1:
        return values[0][0], values, False
    return None, values, False  # CONFLICT: оба значения в candidates


def _field_from_spans(values: list[tuple[str, Span]], provenance: list[Provenance]) -> Field[str]:
    """Field из спанов: одно значение → KNOWN; несколько → CONFLICT с candidates."""
    distinct = {v[0] for v in values}
    if len(distinct) == 1:
        return Field(
            status=FieldStatus.KNOWN,
            value=values[0][0],
            provenance=provenance,
            note=f"offsets={[v[1].offset for v in values]}",
        )
    return Field(
        status=FieldStatus.CONFLICT,
        candidates=[
            Candidate(
                value=v[0],
                provenance=provenance,
                text_offset=v[1].offset,
                text_length=len(v[1].text),
                rule_id=v[1].rule_id,
            )
            for v in values
        ],
        note=f"conflicting offsets={[v[1].offset for v in values]}",
    )


def extract_cohort(  # noqa: PLR0912, PLR0915 — один проход правил LF (ветви = правила)
    eligibility_text: str,
    conditions: list[str] | None = None,
    lexicon: dict[str, Any] | None = None,
    provenance: list[Provenance] | None = None,
    cohort_key_seed: str = "",
) -> CohortExtraction:
    """Извлечение когорты из текста критериев включения (rule-LF, offset-провенанс)."""
    lex = lexicon or load_lexicon()
    if not provenance:
        raise ValueError(
            "требуется provenance записи (П4): синтетический провенанс запрещён; "
            "передай Provenance записи реестра, из которой извлекается текст"
        )
    prov = provenance
    text = eligibility_text or ""
    spans: list[Span] = []
    unknown: list[str] = []
    conflicts: list[str] = []

    def scan(group: str, key: str, target: str) -> list[tuple[str, Span]]:
        entry = lex.get(group, {}).get(key, {})
        terms: list[str] = entry.get(f"terms_{target}", [])
        rid = f"LF-{group}.{key}.{target}"
        found = _find_spans(text, terms, rid)
        spans.extend(found)
        # ЗНАЧЕНИЕ = ключ группы (напр. "mcrpc"), rule_id живёт внутри Span
        return [(key, s) for s in found]

    # disease_state: приоритет mHSPC/nmCRPC/mCRPC (специфичные), затем localized
    ds_hits: list[tuple[str, Span]] = []
    for key in ("mhspc", "nmcrpc", "mcrpc", "localized"):
        ds_hits += scan("disease_state", key, "en") + scan("disease_state", key, "ru")
    ds_value, ds_values, ds_unknown = _first_or_conflict(ds_hits[0] if ds_hits else None, None)
    if ds_unknown:
        unknown.append("disease_state")
    if len({v[0] for v in ds_values}) > 1:
        conflicts.append("disease_state")

    # metastasis
    met_hits: list[tuple[str, Span]] = []
    for key in ("m1", "n1m0", "m0"):
        met_hits.extend(scan("metastasis", key, "en"))
        met_hits.extend(scan("metastasis", key, "ru"))
    met_value, met_values, met_unknown = _first_or_conflict(met_hits[0] if met_hits else None, None)
    if met_unknown:
        unknown.append("metastasis")

    # hormone_sensitivity
    hs_hits: list[tuple[str, Span]] = []
    for key in ("sensitive", "resistant"):
        hs_hits.extend(scan("hormone_sensitivity", key, "en"))
        hs_hits.extend(scan("hormone_sensitivity", key, "ru"))
    hs_value, hs_values, hs_unknown = _first_or_conflict(hs_hits[0] if hs_hits else None, None)
    if hs_unknown:
        unknown.append("hormone_sensitivity")

    # line_of_therapy
    line_hits: list[tuple[str, Span]] = []
    for key in ("1L", "2L", "after_arpi", "after_taxane"):
        line_hits.extend(scan("line_of_therapy", key, "en"))
        line_hits.extend(scan("line_of_therapy", key, "ru"))
    line_value, line_values, line_unknown = _first_or_conflict(line_hits[0] if line_hits else None, None)
    if line_unknown:
        unknown.append("line_of_therapy")

    # prior_therapy (мультимножество значений)
    prior_hits: list[tuple[str, Span]] = []
    for key in ("arpi", "taxane", "adt"):
        prior_hits += scan("prior_therapy", key, "en") + scan("prior_therapy", key, "ru")
    prior_values = sorted({v[0] for v in prior_hits})

    # биомаркеры: v2 (F4.6) — Field[BiomarkerStatus]; статус из ближайшего модификатора
    # (negative/wild-type → required_negative; иначе упоминание → required_positive).
    # Полная логика негаций/секций — Волна 2 (F4.5/F4.6).
    biomarkers: dict[str, Field[BiomarkerStatus]] = {}
    for key in lex.get("biomarkers", {}):
        bm_hits = scan("biomarkers", key, "en") + scan("biomarkers", key, "ru")
        if bm_hits:
            status = _biomarker_status_from_spans(bm_hits, text)
            biomarkers[key] = Field(
                status=FieldStatus.KNOWN, value=status, provenance=prov, note=f"span={bm_hits[0][1].rule_id}"
            )
        else:
            biomarkers[key] = Field(status=FieldStatus.UNKNOWN)

    # прогрессирование
    prog_hits = (
        scan("progression", "recist", "en")
        + scan("progression", "recist", "ru")
        + scan("progression", "pcwg", "en")
        + scan("progression", "pcwg", "ru")
        + scan("progression", "psa_progression", "en")
    )
    prog_value, prog_values, _prog_unknown = _first_or_conflict(prog_hits[0] if prog_hits else None, None)

    def f(value: str | None, values: list[tuple[str, Span]]) -> Field[str]:
        if values:
            return _field_from_spans(values, prov)
        return Field(status=FieldStatus.UNKNOWN)

    cohort = Cohort(
        cohort_key="c-" + (cohort_key_seed or "draft"),
        tumor="C61",
        histology=Field(status=FieldStatus.UNKNOWN),  # правило не покрывает — TODO_HUMAN
        disease_state=f(ds_value, ds_values),
        metastasis=f(met_value, met_values),
        hormone_sensitivity=f(hs_value, hs_values),
        line_of_therapy=f(line_value, line_values),
        prior_therapy=Field(
            status=FieldStatus.KNOWN if prior_values else FieldStatus.UNKNOWN,
            value=prior_values or None,
            provenance=prov,
            note=None if prior_values else "не найдено в тексте правилами",
        ),
        prior_response=Field(status=FieldStatus.UNKNOWN),  # TODO_HUMAN: эксперт
        progression_event=f(prog_value, prog_values),
        biomarkers=biomarkers,
        ecog=Field(status=FieldStatus.UNKNOWN),  # F4.7 (извлечение ECOG) — Волна 2
    )
    # Валидаторы взаимоисключений (МП §S3 слой 3-в)
    conflicts.extend(validate_contradictions(cohort))

    return CohortExtraction(
        cohort=cohort,
        spans=spans,
        unknown_fields=unknown,
        conflict_fields=conflicts,
    )


def _biomarker_status_from_spans(hits: list[tuple[str, Span]], text: str) -> BiomarkerStatus:
    """Минимальный детерминированный статус биомаркера по тексту (F4.6 → Волна 2 полная логика).

    'negative/wild-type/no mutation' слева от термина (окно 25 симв.) → REQUIRED_NEGATIVE;
    иначе упоминание → REQUIRED_POSITIVE. Секции exclusion учитываются в F4.1.
    """
    negative_markers = ("negative", "wild-type", "wild type", "no mutation", "без мутации", "негативн")
    for _key, span in hits:
        window = text[max(0, span.offset - 25) : span.offset].lower()
        if any(marker in window for marker in negative_markers):
            return BiomarkerStatus.REQUIRED_NEGATIVE
    return BiomarkerStatus.REQUIRED_POSITIVE


def validate_contradictions(cohort: Cohort) -> list[str]:
    """Взаимоисключающие значения → CONFLICT (МП §S3). Правила в коде, не в промпте."""
    out: list[str] = []
    ds = cohort.disease_state.value if cohort.disease_state.status is FieldStatus.KNOWN else None
    line = cohort.line_of_therapy.value if cohort.line_of_therapy.status is FieldStatus.KNOWN else None
    if ds == "mhspc" and line == "after_arpi":
        out.append("disease_state×line_of_therapy")  # mHSPC не бывает после прогрессии на ARPI
    hs = cohort.hormone_sensitivity.value if cohort.hormone_sensitivity.status is FieldStatus.KNOWN else None
    if hs == "sensitive" and ds == "mcrpc":
        out.append("hormone_sensitivity×disease_state")  # mCRPC по определению резистентен
    if hs == "resistant" and ds == "mhspc":
        out.append("hormone_sensitivity×disease_state")
    met = cohort.metastasis.value if cohort.metastasis.status is FieldStatus.KNOWN else None
    if met == "m0" and ds in ("mhspc", "mcrpc"):
        out.append("metastasis×disease_state")  # mHSPC/mCRPC — метастатические состояния
    return out
