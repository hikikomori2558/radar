"""M2/C13: prevalence-лист только из known+source; known без source отвергается."""

from __future__ import annotations

import pytest
from contracts.base import Field, FieldStatus
from contracts.enums import BiomarkerStatus
from radar.mechanism.biomarkers import (
    biomarker_positive,
    midpoint_population,
    prevalence_entry,
    token_for_subgroup,
)
from radar.mechanism.snapshot import SnapshotError, SnapshotIndex, _validate_prevalence

from tests.conftest import make_provenance

KNOWN = {
    "cancer_type": "PRAD",
    "biomarker_token": "hrr",
    "population": "mCRPC",
    "kind": "any",
    "status": "known",
    "value_low": 20,
    "value_high": 30,
    "source": {"citation": "example 2025"},
}


def test_leaf_uses_cited_prevalence_only() -> None:
    index = SnapshotIndex(available=True, prevalence=[KNOWN])
    entry = prevalence_entry(index, "PRAD", "hrr")
    assert entry is not None
    assert midpoint_population(1000, entry) == 250
    assert token_for_subgroup("⊂HRR+") == "hrr"


def test_known_without_source_rejected() -> None:
    bad = dict(KNOWN, source={})
    with pytest.raises(SnapshotError, match="C13"):
        _validate_prevalence({"prevalence": [bad]})


def test_prevalence_units_are_percent_0_100() -> None:
    """M2: доли в снапшоте — проценты 0..100; вне диапазона — ошибка схемы."""
    assert midpoint_population(1000, KNOWN) == 250  # (20+30)/2 % от 1000
    with pytest.raises(SnapshotError, match="value_low"):
        _validate_prevalence({"prevalence": [dict(KNOWN, value_low=-1)]})
    with pytest.raises(SnapshotError, match="value_low"):
        _validate_prevalence({"prevalence": [dict(KNOWN, value_high=101)]})


def test_negative_biomarker_does_not_unlock_prevalence_leaf() -> None:
    """C15: required_negative не является основанием prevalence-листа."""
    negative = {
        "hrr": Field(status=FieldStatus.KNOWN, value=BiomarkerStatus.REQUIRED_NEGATIVE, provenance=[make_provenance()]),
        "brca1_2": Field(
            status=FieldStatus.KNOWN, value=BiomarkerStatus.REQUIRED_NEGATIVE, provenance=[make_provenance()]
        ),
    }
    assert biomarker_positive(negative, "hrr") is False
    positive = {
        "brca1_2": Field(
            status=FieldStatus.KNOWN, value=BiomarkerStatus.REQUIRED_POSITIVE, provenance=[make_provenance()]
        )
    }
    assert biomarker_positive(positive, "hrr") is True
