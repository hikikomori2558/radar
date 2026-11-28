"""Красные тесты контрактов v2, часть cohort (FIX F0.7 PR-2, ADR-0007).

F4.1 (excluded_*), F4.6 (BiomarkerStatus), F4.7 (ECOG), F4.9 (span-провенанс).
"""

from __future__ import annotations

import pytest
from contracts.base import Field, FieldStatus
from contracts.cohort import Cohort
from contracts.enums import BiomarkerStatus
from pydantic import ValidationError

from tests.conftest import make_provenance

v2 = pytest.mark.contract_v2


def _cohort(**kw: object) -> Cohort:
    base: dict[str, object] = {
        "cohort_key": "c1",
        "tumor": "C61",
        "histology": Field(status=FieldStatus.UNKNOWN),
        "disease_state": Field(status=FieldStatus.UNKNOWN),
        "metastasis": Field(status=FieldStatus.UNKNOWN),
        "hormone_sensitivity": Field(status=FieldStatus.UNKNOWN),
        "line_of_therapy": Field(status=FieldStatus.UNKNOWN),
        "prior_therapy": Field(status=FieldStatus.UNKNOWN),
        "prior_response": Field(status=FieldStatus.UNKNOWN),
        "progression_event": Field(status=FieldStatus.UNKNOWN),
        "biomarkers": {},
        "ecog": Field(status=FieldStatus.UNKNOWN),
    }
    base.update(kw)
    return Cohort(**base)  # type: ignore[arg-type]


@v2
def test_biomarker_status_enum_values() -> None:
    """F4.6: статус биомаркера — enum, а не «значение-ключ лексикона»."""
    assert {s.value for s in BiomarkerStatus} == {
        "required_positive",
        "required_negative",
        "any",
        "excluded",
        "unknown",
    }


@v2
def test_biomarkers_typed_by_status() -> None:
    """F4.6: биомаркеры → dict[str, Field[BiomarkerStatus]]."""
    c = _cohort(
        biomarkers={
            "brca1_2": Field(
                status=FieldStatus.KNOWN,
                value=BiomarkerStatus.REQUIRED_POSITIVE,
                provenance=[make_provenance()],
            ),
            "hrr": Field(
                status=FieldStatus.KNOWN, value=BiomarkerStatus.REQUIRED_NEGATIVE, provenance=[make_provenance()]
            ),
        }
    )
    assert c.biomarkers["brca1_2"].value is BiomarkerStatus.REQUIRED_POSITIVE
    assert c.biomarkers["hrr"].value is BiomarkerStatus.REQUIRED_NEGATIVE


@v2
def test_excluded_fields_present() -> None:
    """F4.1: исключающие признаки — отдельные поля excluded_*, НЕ в когорте."""
    c = _cohort(
        excluded_prior_therapy=Field(status=FieldStatus.KNOWN, value=["taxane"], provenance=[make_provenance()]),
        excluded_biomarkers=Field(status=FieldStatus.KNOWN, value=["brca1_2"], provenance=[make_provenance()]),
        eligibility_flags=["sections_known", "negation_applied"],
    )
    assert c.excluded_prior_therapy.value == ["taxane"]
    assert c.excluded_biomarkers.value == ["brca1_2"]
    assert "negation_applied" in c.eligibility_flags


@v2
def test_ecog_is_set_of_allowed_values() -> None:
    """F4.7: ECOG — множество допустимых значений (0-1), не свободная строка."""
    c = _cohort(ecog=Field(status=FieldStatus.KNOWN, value={"0", "1"}, provenance=[make_provenance()]))
    assert c.ecog.value == {"0", "1"}


@v2
def test_candidate_spans_in_provenance() -> None:
    """F4.9: span-провенанс — offset/length/rule_id на фрагмент текста."""
    from contracts.base import Candidate

    cand = Candidate(
        value="mcrpc",
        provenance=[make_provenance()],
        text_offset=42,
        text_length=5,
        rule_id="LF-disease_state.mcrpc.en",
    )
    assert (cand.text_offset, cand.text_length) == (42, 5)
    assert cand.rule_id.startswith("LF-")
    # без offset span невалиден
    with pytest.raises(ValidationError, match="text_offset"):
        Candidate(value="x", provenance=[make_provenance()], text_length=5, rule_id="r")
