"""W6: глобальная частота альтераций — отдельно от prevalence РФ, без выдумок."""

from __future__ import annotations

from radar.mechanism.biomarkers import prevalence_entry
from radar.mechanism.profile import alteration_frequency
from radar.mechanism.snapshot import SnapshotIndex

FACT = {
    "key": "target.alteration_frequency.prad",
    "value": 12.5,
    "unit": "%",
    "status": "known",
    "provenance": [
        {
            "source_id": "open_cohort",
            "record_locator": "TCGA-PRAD",
            "publication_date": "2024-01-01",
            "ingest_date": "2026-12-04",
            "raw_sha256": "a" * 64,
            "snapshot_id": "s",
        }
    ],
}


def test_global_frequency_is_labelled_not_ru() -> None:
    index = SnapshotIndex(available=True, targets={"AR": {"facts": [FACT]}})
    out = alteration_frequency(index, ["AR", "BRCA1"])
    assert out == [
        {
            "gene": "AR",
            "cancer_type": "prad",
            "value": 12.5,
            "unit": "%",
            "status": "known",
            "region": "global",
            "not_ru": True,
            "provenance": FACT["provenance"],
        }
    ]


def test_no_frequency_is_empty_not_zero() -> None:
    index = SnapshotIndex(available=True, targets={"AR": {"facts": []}})
    assert alteration_frequency(index, ["AR"]) == []


def test_frequency_never_substitutes_ru_prevalence() -> None:
    index = SnapshotIndex(available=True, targets={"AR": {"facts": [FACT]}}, prevalence=[])
    assert prevalence_entry(index, "PRAD", "hrr") is None
