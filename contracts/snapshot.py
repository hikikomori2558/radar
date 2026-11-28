"""Контракт входа от парсеров (МП §7): снимок = manifest + JSONL по источникам.

Гигиена по ADR-0005: snapshot_id == as_of_date (датированный срез), created_at —
datetime, file_sha256 — lowercase hex64, record_count >= 0.
"""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, model_validator

from contracts.base import Provenance

HEX64 = "0123456789abcdef"


def _is_hex64(value: str) -> bool:
    return len(value) == 64 and all(c in HEX64 for c in value)


class SourceStatus(StrEnum):
    OK = "ok"
    PARTIAL = "partial"
    UNAVAILABLE = "unavailable"


class SnapshotSource(BaseModel):
    """Строка sources[] в manifest.json."""

    model_config = ConfigDict(extra="forbid")

    source_id: str
    coverage_from: date | None
    coverage_to: date | None
    status: SourceStatus
    record_count: int  # >= 0
    file_sha256: str  # хэш records.jsonl источника (lowercase hex64)
    how_obtained: str  # как получено (срез с описанием получения, КС слайд 14)
    tool_version: str

    @model_validator(mode="after")
    def _hygiene(self) -> SnapshotSource:
        if self.record_count < 0:
            raise ValueError("record_count >= 0 обязателен")
        if not _is_hex64(self.file_sha256):
            raise ValueError("file_sha256 обязан быть lowercase hex64")
        return self


class SnapshotManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    snapshot_id: str  # == as_of_date (датированный срез, КС слайд 12: «2 датированных среза»)
    as_of_date: date
    created_at: datetime  # ISO datetime, таймзона
    sources: list[SnapshotSource]
    schema_version: str
    synthetic: bool = False  # true только для фикстур
    # F8.4: историческая выгрузка (собрано сегодня под прошлую as_of) — фильтр
    # point-in-time идёт только по event/publication-датам, а не по ingest_date
    backfilled: bool = False

    @model_validator(mode="after")
    def _id_matches_as_of(self) -> SnapshotManifest:
        if self.snapshot_id != self.as_of_date.isoformat():
            raise ValueError(
                f"snapshot_id обязан совпадать с as_of_date.isoformat() "
                f"({self.snapshot_id!r} != {self.as_of_date.isoformat()!r})"
            )
        if self.created_at.tzinfo is None:
            raise ValueError("created_at обязан быть с таймзоной")
        return self


class SourceRecord(BaseModel):
    """Одна строка records.jsonl: payload КАК В ИСТОЧНИКЕ, без выдуманных полей."""

    model_config = ConfigDict(extra="forbid")

    record_id: str
    source_id: str
    kind: Literal["trial", "reg_event", "publication"]
    payload: dict[str, Any]
    provenance: Provenance
