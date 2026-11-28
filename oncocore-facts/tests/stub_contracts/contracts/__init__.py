"""Минимальный стаб контрактов радара для автономных тестов плагина.

Поля идентичны contracts/base.Provenance и contracts/plugins.EnrichmentFact
(без их валидаторов хронологии — их корректность гарантирует сам снапшот
и его эмиттер; в окружении радара используются настоящие модели).
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict


class Provenance(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: str
    source_url: Optional[str] = None
    record_locator: str
    event_date: Optional[date] = None
    publication_date: Optional[date] = None
    ingest_date: date
    raw_sha256: str
    snapshot_id: str


class EnrichmentFact(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mol_id: str
    key: str
    value: Any
    unit: Optional[str] = None
    method: str
    tool_version: str
    computed_at: datetime
    provenance: list[Provenance]
    kind: str  # в радаре Literal["COMPUTED", "EXTERNAL"]
