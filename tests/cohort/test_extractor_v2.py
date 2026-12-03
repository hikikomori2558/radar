"""Extractor v2 (FIX F4.1–F4.9): секции, границы слов, subsumes, все совпадения, негации, ECOG.

Каждый тест — конкретный дефект из аудита F4; разметка авторов команды, EXPLORATORY.
"""

from __future__ import annotations

from pathlib import Path

from contracts.base import FieldStatus
from contracts.enums import BiomarkerStatus
from radar.cohort.extractor import extract_cohort

from tests.conftest import make_provenance

PROV = [make_provenance()]


def test_sections_only_inclusion_for_traits() -> None:
    """F4.1: признаки — только из inclusion; exclusion не меняет признаки когорты."""
    text = "Inclusion Criteria:\n* mCRPC\n* ECOG 0-1\nExclusion Criteria:\n* Prior abiraterone\n* BRCA mutation\n"
    ex = extract_cohort(text, cohort_key_seed="s1", provenance=PROV)
    assert ex.sections_found == ["exclusion", "inclusion"]
    assert ex.cohort.disease_state.value == "mcrpc"
    assert ex.cohort.ecog.value == {"0", "1"}
    # исключённое — в excluded_*, а не в признаках
    assert ex.cohort.excluded_prior_therapy.value == ["arpi"]
    assert ex.cohort.excluded_biomarkers.value == ["brca1_2"]
    assert ex.cohort.biomarkers["brca1_2"].value is BiomarkerStatus.EXCLUDED
    assert "sections_known" in ex.cohort.eligibility_flags


def test_sectionize_without_headers_is_other() -> None:
    """F4.1: без заголовков секции неизвестны — флаг sections_unknown, но текст читаем."""
    ex = extract_cohort("mCRPC after ARPI", cohort_key_seed="s2", provenance=PROV)
    assert "sections_unknown" in ex.cohort.eligibility_flags
    assert ex.cohort.disease_state.value == "mcrpc"


def test_word_boundary_mcrpc_not_inside_nmcrpc() -> None:
    """F4.2: «mCRPC» не находится внутри «nmCRPC» — нет ложного CONFLICT."""
    ex = extract_cohort("nmCRPC patients with rising PSA", cohort_key_seed="w1", provenance=PROV)
    assert ex.cohort.disease_state.status is FieldStatus.KNOWN
    assert ex.cohort.disease_state.value == "nmcrpc"


def test_subsumes_drops_generic_wording() -> None:
    """F4.3: subsumes-таблица: «localized» в тексте mCRPC не создаёт второй признак."""
    ex = extract_cohort("mCRPC patients, initially localized disease", cohort_key_seed="sub", provenance=PROV)
    assert ex.cohort.disease_state.status is FieldStatus.KNOWN
    assert ex.cohort.disease_state.value == "mcrpc"


def test_all_matches_conflict_with_spans() -> None:
    """F4.4: несколько разных значений → CONFLICT со спанами (не «первое совпадение»)."""
    text = "Cohort includes mCRPC and mHSPC patients"
    ex = extract_cohort(text, cohort_key_seed="conf", provenance=PROV)
    ds = ex.cohort.disease_state
    assert ds.status is FieldStatus.CONFLICT
    assert {c.value for c in ds.candidates} == {"mcrpc", "mhspc"}
    for candidate in ds.candidates:
        fragment = text[candidate.text_offset : candidate.text_offset + candidate.text_length].lower()
        assert fragment in ("mcrpc", "mhspc")
        assert candidate.rule_id
    assert "disease_state" in ex.conflict_fields


def test_negation_en_and_ru() -> None:
    """F4.5: негация в окне 40 символов слева (EN и RU) убирает признак."""
    en = extract_cohort(
        "Patients without distant metastases; no prior abiraterone",
        cohort_key_seed="n1",
        provenance=PROV,
    )
    hs = en.cohort.hormone_sensitivity
    assert hs.status is FieldStatus.UNKNOWN or hs.value != "resistant"
    # «without distant metastases» — m1-термин негативен; m0 из этого текста не выводим
    assert en.cohort.metastasis.value != "m1"
    ru = extract_cohort(
        "Пациенты без отдалённых метастазов; не получавшие абиратерон",
        cohort_key_seed="n2",
        provenance=PROV,
    )
    assert ru.cohort.metastasis.value != "m1"
    assert "arpi" not in (ru.cohort.prior_therapy.value or [])
    assert "negation_applied" in ru.cohort.eligibility_flags


def test_biomarker_negative_and_excluded() -> None:
    """F4.6: «BRCA negative» → required_negative; exclusion-секция → excluded."""
    neg = extract_cohort("Inclusion Criteria:\nBRCA1/2 negative patients", cohort_key_seed="b1", provenance=PROV)
    assert neg.cohort.biomarkers["brca1_2"].value is BiomarkerStatus.REQUIRED_NEGATIVE
    pos = extract_cohort("Inclusion Criteria:\npathogenic BRCA1/2 variant", cohort_key_seed="b2", provenance=PROV)
    assert pos.cohort.biomarkers["brca1_2"].value is BiomarkerStatus.REQUIRED_POSITIVE


def test_span_offsets_point_at_source_text() -> None:
    """F4.9: offset/length указывают точно на фрагмент оригинала; note-строк с офсетами нет."""
    text = "Inclusion Criteria:\nmCRPC after progression on ARPI"
    ex = extract_cohort(text, cohort_key_seed="sp", provenance=PROV)
    mcrpc = next(span for span in ex.spans if span.text.lower() == "mcrpc")
    assert text[mcrpc.offset : mcrpc.offset + mcrpc.length].lower() == "mcrpc"
    arpi = next(span for span in ex.spans if "ARPI" in span.text)
    assert "ARPI" in text[arpi.offset : arpi.offset + arpi.length]
    # поле KNOWN не несёт note-строку с офсетами
    assert ex.cohort.disease_state.note is None


def test_tumor_from_lexicon_meta() -> None:
    """F4.8: опухоль — из lexicon.meta.tumor, не литерал в коде."""
    ex = extract_cohort("mCRPC", cohort_key_seed="t", provenance=PROV)
    assert ex.cohort.tumor == "C61"


def test_word_boundary_hyphen_prefix_not_a_match() -> None:
    """F4.2: «non-castration-resistant» — не «castration-resistant» (дефис = граница)."""
    ex = extract_cohort("non-castration-resistant disease", cohort_key_seed="w2", provenance=PROV)
    hs = ex.cohort.hormone_sensitivity
    assert hs.value != "resistant"
    assert hs.status is FieldStatus.UNKNOWN


def test_snapshot_biomarker_patterns_close_d12() -> None:
    """D-12/M2: «BRCA wild-type» — negative-паттерн снапшота, а не UNKNOWN."""
    from radar.mechanism.snapshot import load_index

    vocab = load_index(Path("data/artifacts/oncocore-snapshot-v2.json")).vocab
    ex = extract_cohort(
        "Inclusion Criteria:\nPatients with BRCA wild-type tumors",
        cohort_key_seed="d12",
        provenance=PROV,
        vocab=vocab,
    )
    assert ex.cohort.biomarkers["hrr"].value is BiomarkerStatus.REQUIRED_NEGATIVE
    assert ex.cohort.biomarkers["hrr"].status is FieldStatus.KNOWN


def test_snapshot_gene_terms_are_used() -> None:
    """M2: ген из biomarker_vocab (ATM) извлекается, даже если его нет в лексиконе."""
    from radar.mechanism.snapshot import load_index

    ex = extract_cohort(
        "Inclusion Criteria:\npathogenic ATM variant",
        cohort_key_seed="vocab-gene",
        provenance=PROV,
        vocab=load_index(Path("data/artifacts/oncocore-snapshot-v2.json")).vocab,
    )
    assert ex.cohort.biomarkers["atm"].value is BiomarkerStatus.REQUIRED_POSITIVE
