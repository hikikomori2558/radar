"""Текстовые примитивы извлечения (F4.1/F4.2/F4.3/F4.5/F4.7): секции, границы, негации, ECOG."""

from __future__ import annotations

from radar.cohort.text import Span, _drop_subsumed, _is_negated, find_spans, parse_ecog, sectionize

SECTIONS = {
    "sections": {
        "inclusion": ["inclusion criteria", "критерии включения"],
        "exclusion": ["exclusion criteria", "критерии исключения"],
    }
}


def test_sectionize_en_ru() -> None:
    """F4.1: заголовки inclusion/exclusion распознаются (EN/RU), текст до них — other."""
    text = "Preamble.\nInclusion Criteria:\n* mCRPC\nExclusion Criteria:\n* prior ARPI"
    sections = sectionize(text, SECTIONS)
    assert sections[0][0] == "other"
    kinds = [kind for kind, _s, _e in sections]
    assert kinds == ["other", "inclusion", "exclusion"]
    inclusion = next((s, e) for k, s, e in sections if k == "inclusion")
    assert "* mCRPC" in text[inclusion[0] : inclusion[1]]
    ru = sectionize("Критерии включения: мКРРПЖ\nКритерии исключения: без метастазов", SECTIONS)
    assert [kind for kind, _s, _e in ru] == ["inclusion", "exclusion"]


def test_sectionize_no_headers() -> None:
    """F4.1: без заголовков — весь текст «other», секции неизвестны."""
    assert sectionize("mCRPC after ARPI", {}) == [("other", 0, 16)]


def test_word_boundary_not_inside_word_or_hyphen() -> None:
    """F4.2: термин не находится внутри слова или после дефиса."""
    spans = find_spans("nmCRPC and mCRPC; anti-mCRPC", ["mCRPC"], "LF-test", "inclusion", [])
    assert [span.text for span in spans] == ["mCRPC"]  # «nmCRPC» и «anti-mCRPC» не совпали


def test_negation_window_left_only() -> None:
    """F4.5: маркер негации действует в окне 40 символов слева, не справа."""
    text = "mCRPC patients; no prior abiraterone"
    spans = find_spans(text, ["abiraterone", "mCRPC"], "LF-test", "inclusion", ["no "])
    abi = next(span for span in spans if span.text == "abiraterone")
    mcrpc = next(span for span in spans if span.text == "mCRPC")
    assert abi.negated is True
    assert mcrpc.negated is False
    assert _is_negated(text, text.index("abiraterone"), ["no "])


def test_subsumes_drops_generic_key_and_nested_span() -> None:
    """F4.3: частный ключ поглощает общий; вложенный спан не дублируется."""
    hits: list[tuple[str, Span]] = [
        ("mcrpc", Span("mCRPC", 0, 5, "r1", "inclusion")),
        ("localized", Span("localized", 20, 9, "r2", "inclusion")),
        ("m1", Span("distant metastases", 40, 18, "r3", "inclusion")),
        ("m0", Span("no distant metastases", 37, 21, "r4", "inclusion")),
    ]
    kept = _drop_subsumed(hits, {"mcrpc": ["localized"]})
    assert [(key, span.text) for key, span in kept] == [
        ("mcrpc", "mCRPC"),
        ("m0", "no distant metastases"),
    ]


def test_ecog_variants() -> None:
    """F4.7: диапазоны, неравенства, одиночные значения, «or»."""
    assert parse_ecog("ECOG 0-1")[0] == {"0", "1"}
    assert parse_ecog("ECOG PS ≤2")[0] == {"0", "1", "2"}
    assert parse_ecog("ECOG performance status 2")[0] == {"2"}
    assert parse_ecog("ECOG 0 or 1")[0] == {"0", "1"}
    assert parse_ecog("no performance data")[0] is None
    _values, spans = parse_ecog("ECOG 0-1 включён")
    assert spans[0].rule_id == "LF-ecog"
    assert spans[0].length > 0
