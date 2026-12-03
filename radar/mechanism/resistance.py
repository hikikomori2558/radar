"""M5: флаги известной резистентности из rule_index (effect=resistance)."""

from __future__ import annotations

from typing import Any

from radar.mechanism.snapshot import SnapshotIndex


def _resistance_rules(index: SnapshotIndex, cancer_type: str | None, genes: list[str]) -> list[dict[str, Any]]:
    if cancer_type is None:
        return []  # опухоль не определена — не угадываем правила
    flags: dict[str, dict[str, Any]] = {}
    for rule in index.rules.values():
        if rule.get("effect") != "resistance":
            continue
        rule_cancer = rule.get("cancer_type")
        if rule_cancer and cancer_type and rule_cancer != cancer_type:
            continue
        rule_genes = set(rule.get("gene_set") or [])
        if rule_genes and genes and not (rule_genes & set(genes)):
            continue
        flags[str(rule["rule_id"])] = {
            "rule_id": rule["rule_id"],
            "gene_set": sorted(rule_genes),
            "therapy_class": rule.get("therapy_class"),
            "kr_ref": rule.get("kr_ref"),
            "source_doc": rule.get("source_doc"),
        }
    return [flags[key] for key in sorted(flags)]


def resistance_flags(index: SnapshotIndex, cancer_type: str | None, genes: list[str]) -> list[dict[str, Any]]:
    """Правила resistance по (опухоль, ген); пусто = неизвестно, не «нет резистентности»."""
    return _resistance_rules(index, cancer_type, genes)


def resistance_coverage(index: SnapshotIndex, cancer_type: str | None, genes: list[str]) -> int:
    """M5: число применимых resistance-правил; 0 → флаг решения None (нет покрытия)."""
    return len(_resistance_rules(index, cancer_type, genes))
