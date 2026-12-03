"""Численности когорт из справочника РФ (F6.5): cohort_sizes.csv + relations.yml.

Справочник — ДАННЫЕ (TODO_HUMAN: реальный — из онкорегистров); features-ключ —
сортированный список признаков когорты через «|». Численность без справочника —
None (не 0, МП §S4).
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

from radar.evidence.competitors import ReferenceUnavailableError

SIZE_STATUSES = ("known", "derived", "assumption", "synthetic")


@dataclass(frozen=True)
class SizeRecord:
    """Численность с происхождением: known/derived требуют source (derived — formula)."""

    features: str
    population: int
    status: str = "synthetic"
    source: str | None = None
    formula: str | None = None


def validate_size_records(records: list[SizeRecord]) -> None:
    """Строгий статус: без источника known/derived не публикуются (C13)."""
    for record in records:
        if record.status not in SIZE_STATUSES:
            raise ValueError(f"{record.features}: неизвестный статус {record.status!r}")
        if record.population <= 0:
            raise ValueError(f"{record.features}: population обязана быть > 0")
        if record.status in ("known", "derived") and not record.source:
            raise ValueError(f"{record.features}: статус {record.status} без source запрещён")
        if record.status == "derived" and not record.formula:
            raise ValueError(f"{record.features}: derived без formula запрещён")
        if record.status == "assumption" and not record.source:
            raise ValueError(f"{record.features}: assumption без basis/source запрещён")


def load_size_records(reference_dir: str | Path) -> list[SizeRecord]:
    """Все строки справочника (со статусом/источником, если колонки есть)."""
    path = Path(reference_dir) / "cohort_sizes.csv"
    if not path.exists():
        return []
    records: list[SizeRecord] = []
    with path.open("r", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            key = (row.get("features") or "").strip()
            pop = (row.get("population") or "").strip()
            if not key or not pop.isdigit():
                continue
            records.append(
                SizeRecord(
                    features=key,
                    population=int(pop),
                    status=(row.get("status") or "synthetic").strip(),
                    source=(row.get("source") or "").strip() or None,
                    formula=(row.get("formula") or "").strip() or None,
                )
            )
    return records


def feature_key(features: frozenset[str] | set[str]) -> str:
    """Ключ справочника: сортированные признаки через «|»."""
    return "|".join(sorted(features))


def load_sizes(reference_dir: str | Path) -> dict[str, int]:
    """{features-ключ → population}; строгий meta (strict: true) валидирует строки."""
    path = Path(reference_dir) / "cohort_sizes.csv"
    if not path.exists():
        return {}
    records = load_size_records(reference_dir)
    meta_path = Path(reference_dir) / "cohort_sizes.csv.meta.yml"
    if meta_path.exists():
        import yaml

        meta = yaml.safe_load(meta_path.read_text(encoding="utf-8")) or {}
        if meta.get("strict") is True:
            validate_size_records(records)
    return {record.features: record.population for record in records}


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
