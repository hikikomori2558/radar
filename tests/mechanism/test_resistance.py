"""M5: resistance-флаги по опухоли/гену; отсутствие покрытия — пусто (unknown)."""

from __future__ import annotations

from radar.mechanism.resistance import resistance_flags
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
