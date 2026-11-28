"""Численности когорт из справочника РФ (F6.5): cohort_sizes.csv + relations.yml.

Справочник — ДАННЫЕ (TODO_HUMAN: реальный — из онкорегистров); features-ключ —
сортированный список признаков когорты через «|». Численность без справочника —
None (не 0, МП §S4).
"""

from __future__ import annotations

import csv
from pathlib import Path

from radar.evidence.competitors import ReferenceUnavailableError


def feature_key(features: frozenset[str] | set[str]) -> str:
    """Ключ справочника: сортированные признаки через «|»."""
    return "|".join(sorted(features))


def load_sizes(reference_dir: str | Path) -> dict[str, int]:
    """{features-ключ → population}; файла нет → пусто (eligible падает на assumption)."""
    path = Path(reference_dir) / "cohort_sizes.csv"
    if not path.exists():
        return {}
    sizes: dict[str, int] = {}
    with path.open("r", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            key = (row.get("features") or "").strip()
            pop = (row.get("population") or "").strip()
            if key and pop.isdigit():
                sizes[key] = int(pop)
    return sizes


def load_relations(reference_dir: str | Path) -> list[dict[str, object]]:
    """Объявления отношений подгрупп (F6.5) из cohort_relations.yml; нет файла → []."""
    import yaml

    path = Path(reference_dir) / "cohort_relations.yml"
    if not path.exists():
        raise ReferenceUnavailableError(str(path))
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return list(data.get("relations", []))


def node_population(features: frozenset[str] | set[str], sizes: dict[str, int]) -> int | None:
    """Численность когорты по признакам; None = UNKNOWN (не 0)."""
    return sizes.get(feature_key(features))
