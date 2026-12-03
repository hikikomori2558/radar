"""S0 loader (МП §7): валидация снимка, применения mappings, фильтр as_of. БЕЗ СЕТИ."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import yaml
from contracts.snapshot import SnapshotManifest, SourceRecord, SourceStatus
from pydantic import ValidationError

from radar.provenance.atomic import atomic_write_json, atomic_write_text
from radar.provenance.chain import sha256_hex


class SnapshotError(Exception):
    """Снимок не прошёл валидацию (хэш, счётчик, coverage)."""


@dataclass
class Snapshot:
    """Сырой снимок: записи SourceRecord как в источнике."""

    manifest: SnapshotManifest
    records: dict[str, SourceRecord] = field(default_factory=dict)
    dir: Path | None = None

    @property
    def snapshot_id(self) -> str:
        return self.manifest.snapshot_id

    @property
    def as_of(self) -> date:
        return self.manifest.as_of_date

    def unavailable_sources(self) -> list[str]:
        return [s.source_id for s in self.manifest.sources if s.status is SourceStatus.UNAVAILABLE]


@dataclass
class MappedSnapshot:
    """Снимок с применёнными mappings: промежуточные записи для шагов S1+."""

    manifest: SnapshotManifest
    mapped: dict[str, dict[str, Any]] = field(default_factory=dict)
    unavailable_sources: list[str] = field(default_factory=list)
    dropped_future: list[str] = field(default_factory=list)  # record_id, отфильтрованные point-in-time

    @property
    def snapshot_id(self) -> str:
        return self.manifest.snapshot_id


def load_snapshot(snapshot_dir: str | Path) -> Snapshot:
    """Загрузка и валидация снимка: manifest pydantic + sha256 файлов + счётчики."""
    d = Path(snapshot_dir)
    manifest_path = d / "manifest.json"
    if not manifest_path.exists():
        raise SnapshotError(f"manifest.json не найден: {d}")
    try:
        manifest = SnapshotManifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
    except ValidationError as e:
        raise SnapshotError(f"manifest невалиден: {e}") from e

    records: dict[str, SourceRecord] = {}
    for src in manifest.sources:
        f = d / src.source_id / "records.jsonl"
        if src.status is SourceStatus.UNAVAILABLE:
            if f.exists():
                raise SnapshotError(f"{f}: источник UNAVAILABLE, но файл присутствует")
            continue
        if not f.exists():
            raise SnapshotError(f"{f}: ожидается для источника {src.source_id} со статусом {src.status.value}")
        actual_sha = sha256_hex(f.read_text(encoding="utf-8"))
        if actual_sha != src.file_sha256:
            raise SnapshotError(f"{f}: sha256 не совпадает с manifest")
        n = 0
        for line in f.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            rec = SourceRecord.model_validate_json(line)
            if rec.record_id in records:
                raise SnapshotError(f"дубликат record_id в снимке: {rec.record_id}")
            records[rec.record_id] = rec
            n += 1
        if n != src.record_count:
            raise SnapshotError(f"{src.source_id}: record_count {src.record_count} != фактических {n}")

    return Snapshot(manifest=manifest, records=records, dir=d)


def filter_as_of(
    records: list[SourceRecord], as_of: date, *, backfilled: bool = False
) -> tuple[list[SourceRecord], list[SourceRecord]]:
    """Point-in-time (МП П4, ADR-0010): видно только то, что существовало на срез.

    Правило: event_date ≤ as_of И publication_date ≤ as_of
    И (ingest_date ≤ as_of ИЛИ снимок исторический backfilled=True).
    Backfilled-выгрузка собрана сегодня под прошлую as_of, поэтому для неё
    ingest_date не ограничивает, а даты события/публикации — по-прежнему да.
    """
    accepted: list[SourceRecord] = []
    leaked: list[SourceRecord] = []
    for rec in records:
        prov = rec.provenance
        future = (prov.event_date is not None and prov.event_date > as_of) or (
            prov.publication_date is not None and prov.publication_date > as_of
        )
        if not backfilled and prov.ingest_date > as_of:
            future = True
        (leaked if future else accepted).append(rec)
    accepted.sort(key=lambda r: r.record_id)
    leaked.sort(key=lambda r: r.record_id)
    return accepted, leaked


def _resolve_path(payload: dict[str, Any], dotted: str) -> Any:
    cur: Any = payload
    for part in dotted.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


def _is_empty(value: Any) -> bool:
    """Пусто = None, "" или []; НОЛЬ — не пусто (МП §S4: не подменять неизвестное нулём)."""
    return value is None or (isinstance(value, str | list) and not value)


def _first_present(payload: dict[str, Any], paths: list[Any]) -> Any:
    for path in paths:
        value = _resolve_path(payload, str(path))
        if not _is_empty(value):
            return value
    return None


def _extract_many(value: Any, item_path: Any) -> list[Any]:
    """Список значений; item_path достаёт поле из элемента-словаря (secondaryIdInfos.id)."""
    items = value if isinstance(value, list) else [value]
    if item_path:
        items = [_resolve_path(item, str(item_path)) if isinstance(item, dict) else item for item in items]
    return [item for item in items if not _is_empty(item)]


def _extract_field(payload: dict[str, Any], spec: Any) -> Any:
    """Извлечение поля по спецификации mapping (F8.2).

    Формы spec:
    - строка — путь;
    - список строк — кандидаты, первый непустой путь побеждает (v1-совместимость);
    - словарь: {"paths": [...], "many": bool, "item_path": str, "split": str}.
      many=True — значение-список; скаляр оборачивается в список (Condition: строка),
      item_path — поле элемента-словаря (secondaryIdInfos: {type, id} → id).
    """
    if isinstance(spec, str):
        return _resolve_path(payload, spec)
    if isinstance(spec, list):
        return _first_present(payload, spec)
    if not isinstance(spec, dict):
        raise SnapshotError(f"mapping: неизвестная форма спецификации поля: {spec!r}")
    paths = spec.get("paths")
    if not isinstance(paths, list) or not paths:
        raise SnapshotError(f"mapping: у поля нет непустого списка paths: {spec!r}")
    found = _first_present(payload, paths)
    if _is_empty(found):
        return None
    if spec.get("many"):
        return _extract_many(found, spec.get("item_path"))
    split = spec.get("split")
    if split:
        return [part.strip() for part in str(found).split(str(split)) if part.strip()]
    return found
    raise SnapshotError(f"mapping: неизвестная форма спецификации поля: {spec!r}")


def apply_mapping(record: SourceRecord, mapping: dict[str, Any]) -> dict[str, Any]:
    """Декларативное отображение payload → промежуточная форма (МП §7 п.2, F8.2).

    mapping: {"fields": {поле: spec}}; spec — путь, список путей или словарь
    (см. _extract_field). Единственное место, где ядро знает формат источника.
    Признак verified/source_ref переносится в запись: непроверенные mapping-пути
    видно в прогоне (МП П1: не выдавать догадку за факт).
    """
    out: dict[str, Any] = {
        "record_id": record.record_id,
        "source_id": record.source_id,
        "kind": record.kind,
        "mapping_verified": bool(mapping.get("verified", False)),
        "mapping_source_ref": mapping.get("source_ref"),
    }
    for target_field, spec in mapping.get("fields", {}).items():
        value = _extract_field(record.payload, spec)
        if not _is_empty(value):
            out[target_field] = value
    out["provenance"] = record.provenance.model_dump(mode="json")
    return out


MAPPINGS_DIR = Path(__file__).parent / "mappings"  # внутри пакета, не зависит от cwd


def load_mapping(source_id: str, mappings_dir: str | Path | None = None) -> dict[str, Any]:
    path = Path(mappings_dir or MAPPINGS_DIR) / f"{source_id}.yml"
    if not path.exists():
        raise SnapshotError(f"mappings для источника не найдены: {path}")
    data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return data


def load_snapshot_mapped(snapshot_dir: str | Path, mappings_dir: str | Path | None = None) -> MappedSnapshot:
    """Снимок с mappings и point-in-time фильтром (П4)."""
    snap = load_snapshot(snapshot_dir)
    accepted, leaked = filter_as_of(list(snap.records.values()), snap.as_of, backfilled=snap.manifest.backfilled)
    mapped: dict[str, dict[str, Any]] = {}
    for rec in accepted:
        mapping = load_mapping(rec.source_id, mappings_dir)
        mapped[rec.record_id] = apply_mapping(rec, mapping)
    return MappedSnapshot(
        manifest=snap.manifest,
        mapped=mapped,
        unavailable_sources=snap.unavailable_sources(),
        dropped_future=[r.record_id for r in leaked],
    )


def raw_records_jsonl(records: list[SourceRecord]) -> str:
    """Канонический текст records.jsonl (для sha256 и побайтной воспроизводимости)."""
    ordered = sorted(records, key=lambda r: (r.source_id, r.record_id))
    return "\n".join(r.model_dump_json() for r in ordered) + ("\n" if ordered else "")


def parse_records_jsonl(text: str) -> list[SourceRecord]:
    return [SourceRecord.model_validate_json(line) for line in text.splitlines() if line.strip()]


def write_snapshot(snapshot_dir: str | Path, manifest: SnapshotManifest, records: list[SourceRecord]) -> None:
    """Запись снимка: manifest.json + <source>/records.jsonl (атомарная запись, П11)."""
    d = Path(snapshot_dir)
    by_source: dict[str, list[SourceRecord]] = {}
    for rec in records:
        by_source.setdefault(rec.source_id, []).append(rec)

    sources: list[dict[str, Any]] = []
    for src in manifest.sources:
        recs = sorted(by_source.get(src.source_id, []), key=lambda r: r.record_id)
        lines = "\n".join(r.model_dump_json() for r in recs) + ("\n" if recs else "")
        sources.append(
            {
                "source_id": src.source_id,
                "coverage_from": src.coverage_from.isoformat() if src.coverage_from else None,
                "coverage_to": src.coverage_to.isoformat() if src.coverage_to else None,
                "status": src.status.value,
                "record_count": len(recs),
                "file_sha256": sha256_hex(lines),
                "how_obtained": src.how_obtained,
                "tool_version": src.tool_version,
            }
        )
        source_file = d / src.source_id / "records.jsonl"
        if src.status is SourceStatus.UNAVAILABLE:
            if recs:
                raise SnapshotError(f"{src.source_id}: статус unavailable, но переданы записи")
            # stale-файл прошлого прогона сделал бы срез нечитаемым — удаляем
            if source_file.exists():
                source_file.unlink()
            source_dir = d / src.source_id
            if source_dir.exists() and not any(source_dir.iterdir()):
                source_dir.rmdir()
        else:  # OK и PARTIAL: loader требует файл для любого не-unavailable статуса
            atomic_write_text(source_file, lines)
    m = dict(manifest.model_dump(mode="json"))
    m["sources"] = sources
    atomic_write_json(d / "manifest.json", m)
