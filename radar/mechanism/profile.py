"""M1: профиль мишени из снапшота OncoCore (KB-факты с provenance)."""

from __future__ import annotations

from typing import Any

from radar.mechanism.snapshot import SnapshotIndex

PROFILE_KEYS = ("target.role", "target.pathway", "target.domains", "target.structure")
ALTERATION_PREFIX = "target.alteration_frequency."


def target_profile(index: SnapshotIndex, genes: list[str]) -> dict[str, list[dict[str, Any]]]:
    """Факты role/pathway/domains/structure по генам; отсутствие — пусто, не выдумка."""
    profile: dict[str, list[dict[str, Any]]] = {}
    for gene in sorted(set(genes)):
        facts = list((index.targets.get(gene) or {}).get("facts") or [])
        profile[gene] = [
            {
                "key": fact.get("key"),
                "status": fact.get("status"),
                "value": fact.get("value"),
                "provenance": fact.get("provenance") or [],
            }
            for fact in facts
            if str(fact.get("key") or "").startswith(PROFILE_KEYS)
        ]
    return profile


def alteration_frequency(index: SnapshotIndex, genes: list[str]) -> list[dict[str, Any]]:
    """W6: глобальная частота альтераций (не РФ); без licensed-фактов — пусто.

    Никогда не подменяет prevalence РФ: отдельный блок, region=global/not_ru.
    """
    out: list[dict[str, Any]] = []
    for gene in sorted(set(genes)):
        for fact in (index.targets.get(gene) or {}).get("facts") or []:
            key = str(fact.get("key") or "")
            if not key.startswith(ALTERATION_PREFIX):
                continue
            if fact.get("status") != "known" or fact.get("value") is None:
                continue
            out.append(
                {
                    "gene": gene,
                    "cancer_type": key[len(ALTERATION_PREFIX) :],
                    "value": fact.get("value"),
                    "unit": fact.get("unit") or "%",
                    "status": "known",
                    "region": "global",
                    "not_ru": True,
                    "provenance": fact.get("provenance") or [],
                }
            )
    return out
