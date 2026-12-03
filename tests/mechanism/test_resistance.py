"""M5: resistance-флаги по опухоли/гену; отсутствие покрытия — пусто (unknown)."""

from __future__ import annotations

from radar.mechanism.resistance import resistance_coverage, resistance_flags
from radar.mechanism.snapshot import SnapshotIndex


def _index() -> SnapshotIndex:
    return SnapshotIndex(
        available=True,
        rules={
            "PRAD-RES": {
                "rule_id": "PRAD-RES",
                "effect": "resistance",
                "cancer_type": "PRAD",
                "gene_set": ["AR"],
                "therapy_class": "ARPI",
                "kr_ref": "KR12",
                "source_doc": "minzdrav",
            },
            "LUAD-RES": {
                "rule_id": "LUAD-RES",
                "effect": "resistance",
                "cancer_type": "LUAD",
                "gene_set": ["EGFR"],
                "source_doc": "minzdrav",
            },
        },
    )


def test_resistance_by_cohort_and_gene() -> None:
    assert [flag["rule_id"] for flag in resistance_flags(_index(), "PRAD", ["AR"])] == ["PRAD-RES"]
    assert resistance_flags(_index(), "PRAD", ["EGFR"]) == []  # нет покрытия — не «нет резистентности»


def test_unknown_cancer_does_not_guess() -> None:
    assert resistance_flags(_index(), None, ["AR"]) == []


def test_coverage_distinguishes_no_rule_from_no_resistance() -> None:
    """M5: покрытие 0 → решение получает None (unknown), а не False."""
    assert resistance_coverage(_index(), "PRAD", ["AR"]) == 1
    assert resistance_coverage(_index(), "PRAD", ["EGFR"]) == 0
    assert resistance_coverage(_index(), None, ["AR"]) == 0
