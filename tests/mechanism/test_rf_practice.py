"""M3: практика РФ по когорте — разные правила для разных (опухоль, ген)."""

from __future__ import annotations

from radar.mechanism.rf_practice import rf_practice
from radar.mechanism.snapshot import SnapshotIndex


def _index() -> SnapshotIndex:
    return SnapshotIndex(
        available=True,
        rules={
            "PRAD-HRD": {
                "rule_id": "PRAD-HRD",
                "effect": "sensitivity",
                "cancer_type": "PRAD",
                "gene_set": ["BRCA1", "BRCA2"],
                "therapy_class": "PARP",
                "drugs_ru": ["олапариб"],
                "kr_ref": "KR12",
                "source_doc": "minzdrav",
                "source_version": "2026",
                "verified_by": None,
            },
            "LUAD-EGFR": {
                "rule_id": "LUAD-EGFR",
                "effect": "sensitivity",
                "cancer_type": "LUAD",
                "gene_set": ["EGFR"],
                "therapy_class": "EGFR TKI",
                "drugs_ru": ["осимертиниб"],
                "source_doc": "minzdrav",
            },
        },
    )


def test_cohorts_get_different_rules() -> None:
    prad = rf_practice(_index(), "PRAD", ["BRCA1"])
    luad = rf_practice(_index(), "LUAD", ["EGFR"])
    assert [rule["rule_id"] for rule in prad] == ["PRAD-HRD"]
    assert [rule["rule_id"] for rule in luad] == ["LUAD-EGFR"]
    assert prad[0]["drugs_ru"] == ["олапариб"]


def test_unknown_cancer_returns_nothing() -> None:
    assert rf_practice(_index(), None, ["BRCA1"]) == []
