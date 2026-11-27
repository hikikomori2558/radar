"""Контракт входа от парсеров (МП §7): снимок = manifest + JSONL по источникам."""

from __future__ import annotations

from datetime import date
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from contracts.base import Provenance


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
    record_count: int
    file_sha256: str  # хэш records.jsonl источника
    how_obtained: str  # текст: как получено (для среза с описанием получения, КС слайд 14)
    tool_version: str


class SnapshotManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    snapshot_id: str  # = as_of (датированный срез, КС слайд 12: «2 датированных среза»)
    as_of_date: date
    created_at: str  # ISO datetime с таймзоной
    sources: list[SnapshotSource]
    schema_version: str
    synthetic: bool = False  # true только для фикстур


class SourceRecord(BaseModel):
    """Одна строка records.jsonl: payload КАК В ИСТОЧНИКЕ, без выдуманных полей."""

    model_config = ConfigDict(extra="forbid")

    record_id: str
    source_id: str
    kind: Literal["trial", "reg_event", "publication"]
    payload: dict[str, Any]
    provenance: Provenance
