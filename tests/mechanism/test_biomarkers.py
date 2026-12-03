"""M2/C13: prevalence-лист только из known+source; known без source отвергается."""

from __future__ import annotations

import pytest
from radar.mechanism.biomarkers import midpoint_population, prevalence_entry, token_for_subgroup
from radar.mechanism.snapshot import SnapshotError, SnapshotIndex, _validate_prevalence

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
