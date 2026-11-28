"""S3 Cohort Extractor (МП §S3): rule-LF → Field с offset-провенансом.

Слои (МП §S3): rule-LF (лексикон вертикали, у правила id) → микросеть-заглушка
(нет эталона) → LLM-propose НЕ реализуется (П7). Поля, где правила молчат → UNKNOWN.

FIX F4 (v2):
- F4.1 секции: признаки когорты — ТОЛЬКО из inclusion; exclusion даёт excluded_*;
- F4.2 границы слов: (?![-\\w]) — «M1» не находится внутри «nmCRPC»;
- F4.3 subsumes: частный термин поглощает общий (по вложенности спанов и карте);
- F4.4 ВСЕ совпадения → кандидаты: 1 значение → KNOWN, >1 разных → CONFLICT со спанами;
- F4.5 негации: окно 40 символов слева, маркеры EN/RU;
- F4.6 биомаркеры: required_positive/required_negative/excluded/any;
- F4.7 ECOG: множество допустимых значений из текста;
- F4.8 опухоль — из lexicon.meta.tumor;
- F4.9 span-провенанс (offset/length/rule_id) в Candidate и CohortExtraction.spans.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from contracts.base import Candidate, Field, FieldStatus, Provenance
from contracts.cohort import Cohort
from contracts.enums import BiomarkerStatus

from radar.cohort.text import Span, _biomarker_negative, _drop_subsumed, find_spans, parse_ecog, sectionize

LEXICON_PATH = Path(__file__).parent.parent.parent / "verticals" / "prostate" / "lexicon.yml"


def load_lexicon(path: Path = LEXICON_PATH) -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return data


@dataclass
class CohortExtraction:
    cohort: Cohort
    spans: list[Span]
    unknown_fields: list[str]
    conflict_fields: list[str]
    sections_found: list[str] = field(default_factory=list)  # F4.1: какие секции реально были
    exclusion_hits: list[str] = field(default_factory=list)  # что исключено текстом


# --- поля из спанов --------------------------------------------------------


def _field_from_hits(hits: list[tuple[str, Span]], provenance: list[Provenance]) -> Field[str]:
    """1 значение → KNOWN; несколько разных → CONFLICT (все спаны в candidates)."""
    if not hits:
        return Field(status=FieldStatus.UNKNOWN)
    distinct = sorted({key for key, _span in hits})
    if len(distinct) == 1:
        return Field(status=FieldStatus.KNOWN, value=distinct[0], provenance=provenance)
    return Field(
        status=FieldStatus.CONFLICT,
        candidates=[
            Candidate(
                value=key,
                provenance=provenance,
                text_offset=span.offset,
                text_length=span.length,
                rule_id=span.rule_id,
            )
            for key, span in hits
        ],
    )


# --- основной вход ---------------------------------------------------------


def extract_cohort(  # noqa: PLR0912, PLR0915 — один проход правил LF (ветви = правила)
    eligibility_text: str,
    conditions: list[str] | None = None,
    lexicon: dict[str, Any] | None = None,
    provenance: list[Provenance] | None = None,
    cohort_key_seed: str = "",
) -> CohortExtraction:
    """Извлечение когорты из текста критериев (rule-LF, offset-провенанс, F4)."""
    lex = lexicon or load_lexicon()
    if not provenance:
        raise ValueError(
            "требуется provenance записи (П4): синтетический провенанс запрещён; "
            "передай Provenance записи реестра, из которой извлекается текст"
        )
    prov = provenance
    text = eligibility_text or ""
    sections = sectionize(text, lex)
    # Признаки — только из inclusion (+ текст без заголовков); exclusion — отдельно.
    # Каждый сегмент сканируется со своим базовым смещением: офсеты всегда по оригиналу.
    include_segments = [
        (text[start:end], start, kind) for kind, start, end in sections if kind in ("inclusion", "other")
    ]
    exclude_segments = [(text[start:end], start, "exclusion") for kind, start, end in sections if kind == "exclusion"]
    sections_known = any(kind != "other" for kind, _s, _e in sections)

    negations = [str(m).lower() for m in (lex.get("negation") or {}).get("markers", [])]
    subsumes = lex.get("subsumes") or {}
    spans: list[Span] = []
    unknown: list[str] = []
    conflicts: list[str] = []

    def scan_terms(segments: list[tuple[str, int, str]], terms: list[str], rule_id: str) -> list[Span]:
        found: list[Span] = []
        for segment_text, base, section in segments:
            found.extend(find_spans(segment_text, terms, rule_id, section, negations, base_offset=base))
        spans.extend(found)
        return found

    def scan_group(group: str, keys: tuple[str, ...]) -> list[tuple[str, Span]]:
        """Все совпадения группы (inclusion+other) с офсетами; subsumes отбрасывает общие."""
        hits: list[tuple[str, Span]] = []
        for key in keys:
            entry = lex.get(group, {}).get(key, {})
            for lang in ("en", "ru", "jp", "zh"):
                terms = entry.get(f"terms_{lang}", [])
                if not terms:
                    continue
                hits.extend((key, span) for span in scan_terms(include_segments, terms, f"LF-{group}.{key}.{lang}"))
        return _drop_subsumed(hits, subsumes.get(group, {}))

    def positive(hits: list[tuple[str, Span]]) -> list[tuple[str, Span]]:
        return [(key, span) for key, span in hits if not span.negated]

    def negated_only(hits: list[tuple[str, Span]]) -> list[tuple[str, Span]]:
        return [(key, span) for key, span in hits if span.negated]

    group_keys = {
        "disease_state": ("mhspc", "nmcrpc", "mcrpc", "localized"),
        "metastasis": ("m1", "n1m0", "m0"),
        "hormone_sensitivity": ("sensitive", "resistant"),
        "line_of_therapy": ("1L", "2L", "after_arpi", "after_taxane"),
        "prior_therapy": ("arpi", "taxane", "adt"),
        "progression": ("recist", "pcwg", "psa_progression"),
    }
    groups = {name: scan_group(name, keys) for name, keys in group_keys.items()}

    for name, hits in groups.items():
        pos = positive(hits)
        if not pos:
            unknown.append(name)
        if len({key for key, _span in pos}) > 1:
            conflicts.append(name)

    # F4.6 биомаркеры: inclusion-упоминание → required_positive; негация → required_negative;
    # упоминание в секции exclusion → EXCLUDED (в признаки когорты не идёт).
    biomarkers: dict[str, Field[BiomarkerStatus]] = {}
    exclusion_biomarkers: set[str] = set()
    for key in lex.get("biomarkers", {}):
        hits = scan_group("biomarkers", (key,))
        in_exclusion: list[Span] = []
        for lang in ("en", "ru", "jp", "zh"):
            terms = lex["biomarkers"][key].get(f"terms_{lang}", [])
            if terms:
                in_exclusion.extend(scan_terms(exclude_segments, terms, f"LF-biomarkers.{key}.{lang}.excl"))
        pos = [(key, span) for key, span in hits if not _biomarker_negative(text, span)]
        neg = [(key, span) for key, span in hits if _biomarker_negative(text, span)]
        if in_exclusion:
            biomarkers[key] = Field(status=FieldStatus.KNOWN, value=BiomarkerStatus.EXCLUDED, provenance=prov)
            exclusion_biomarkers.add(key)
        elif pos:
            biomarkers[key] = Field(
                status=FieldStatus.KNOWN,
                value=BiomarkerStatus.REQUIRED_POSITIVE,
                provenance=prov,
            )
        elif neg:
            biomarkers[key] = Field(
                status=FieldStatus.KNOWN,
                value=BiomarkerStatus.REQUIRED_NEGATIVE,
                provenance=prov,
            )
        else:
            biomarkers[key] = Field(status=FieldStatus.UNKNOWN)

    # F4.7 ECOG (только из включения; exclusion-ECOG не признак когорты)
    ecog_values: set[str] = set()
    for segment_text, base, _section in include_segments:
        values, ecog_spans = parse_ecog(segment_text)
        if values:
            ecog_values |= values
        spans.extend(
            Span(
                text=span.text,
                offset=span.offset + base,
                length=span.length,
                rule_id=span.rule_id,
                section=span.section,
            )
            for span in ecog_spans
        )
    ecog_field: Field[set[str]] = (
        Field(status=FieldStatus.KNOWN, value=ecog_values, provenance=prov)
        if ecog_values
        else Field(status=FieldStatus.UNKNOWN)
    )
    if not ecog_values:
        unknown.append("ecog")

    prior_pos = sorted({key for key, _span in positive(groups["prior_therapy"])})
    excluded_prior: set[str] = {key for key, _span in negated_only(groups["prior_therapy"])}
    for key in ("arpi", "taxane", "adt"):
        for lang in ("en", "ru"):
            terms = lex.get("prior_therapy", {}).get(key, {}).get(f"terms_{lang}", [])
            if terms and scan_terms(exclude_segments, terms, f"LF-prior_therapy.{key}.{lang}.excl"):
                excluded_prior.add(key)

    flags: list[str] = ["sections_known" if sections_known else "sections_unknown"]
    if any(span.negated for span in spans):
        flags.append("negation_applied")

    def f(group: str) -> Field[str]:
        return _field_from_hits(positive(groups[group]), prov)

    cohort = Cohort(
        cohort_key="c-" + (cohort_key_seed or "draft"),
        tumor=str((lex.get("meta") or {}).get("tumor", "")),
        histology=Field(status=FieldStatus.UNKNOWN),  # правило не покрывает — TODO_HUMAN
        disease_state=f("disease_state"),
        metastasis=f("metastasis"),
        hormone_sensitivity=f("hormone_sensitivity"),
        line_of_therapy=f("line_of_therapy"),
        prior_therapy=Field(
            status=FieldStatus.KNOWN if prior_pos else FieldStatus.UNKNOWN,
            value=prior_pos or None,
            provenance=prov,
            note=None if prior_pos else "не найдено в тексте правилами",
        ),
        prior_response=Field(status=FieldStatus.UNKNOWN),  # TODO_HUMAN: эксперт
        progression_event=f("progression"),
        biomarkers=biomarkers,
        ecog=ecog_field,
        excluded_prior_therapy=Field(
            status=FieldStatus.KNOWN if excluded_prior else FieldStatus.UNKNOWN,
            value=sorted(excluded_prior) or None,
            provenance=prov,
            note=None if excluded_prior else "исключений в тексте не найдено",
        ),
        excluded_biomarkers=Field(
            status=FieldStatus.KNOWN if exclusion_biomarkers else FieldStatus.UNKNOWN,
            value=sorted(exclusion_biomarkers) or None,
            provenance=prov,
            note=None if exclusion_biomarkers else "исключений в тексте не найдено",
        ),
        eligibility_flags=flags,
    )
    conflicts.extend(validate_contradictions(cohort))

    return CohortExtraction(
        cohort=cohort,
        spans=spans,
        unknown_fields=sorted(set(unknown)),
        conflict_fields=sorted(set(conflicts)),
        sections_found=sorted({kind for kind, _s, _e in sections}),
        exclusion_hits=sorted(excluded_prior | exclusion_biomarkers),
    )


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
