"""M3: российская практика по когорте — sensitivity-правила КР (drugs_ru/kr_ref)."""

from __future__ import annotations

from typing import Any

from radar.mechanism.snapshot import SnapshotIndex


def rf_practice(index: SnapshotIndex, cancer_type: str | None, genes: list[str]) -> list[dict[str, Any]]:
    """Рекомендованные классы/МНН по (опухоль, ген); без источника — не выдумываем."""
    if cancer_type is None:
        return []
    found: dict[str, dict[str, Any]] = {}
    for rule in index.rules.values():
        if rule.get("effect") != "sensitivity":
            continue
        if rule.get("cancer_type") not in (None, "", cancer_type):
            continue
        rule_genes = set(rule.get("gene_set") or [])
        if rule_genes and genes and not (rule_genes & set(genes)):
            continue
        found[str(rule["rule_id"])] = {
            "rule_id": rule["rule_id"],
            "therapy_class": rule.get("therapy_class"),
            "drugs_ru": list(rule.get("drugs_ru") or []),
            "escat_tier": rule.get("escat_tier"),
            "kr_ref": rule.get("kr_ref"),
            "source_doc": rule.get("source_doc"),
            "source_version": rule.get("source_version"),
            "verified_by": rule.get("verified_by"),
        }
    return [found[key] for key in sorted(found)]
