"""M1: профиль мишени из снапшота OncoCore (KB-факты с provenance)."""

from __future__ import annotations

from typing import Any

from radar.mechanism.snapshot import SnapshotIndex

PROFILE_KEYS = ("target.role", "target.pathway", "target.domains", "target.structure")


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
