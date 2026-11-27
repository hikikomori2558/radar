"""Round-trip SnapshotManifest + доступный/недоступный источник (МП §6.3, §7)."""

from __future__ import annotations

from datetime import date

import pytest
from contracts.snapshot import SnapshotManifest, SnapshotSource, SourceRecord, SourceStatus
from pydantic import ValidationError


def manifest() -> SnapshotManifest:
    return SnapshotManifest(
        snapshot_id="2026-09-30",
        as_of_date=date(2026, 9, 30),
        created_at="2026-09-30T23:59:59+00:00",
        sources=[
            SnapshotSource(
                source_id="ctgov",
                coverage_from=date(2026, 9, 1),
                coverage_to=date(2026, 9, 30),
                status=SourceStatus.OK,
                record_count=10,
                file_sha256="c" * 64,
                how_obtained="выгрузка API, версия парсера 0.1 (описание — TODO_HUMAN)",
                tool_version="parser-0.1",
            ),
            SnapshotSource(
                source_id="nmpa",
                coverage_from=None,
                coverage_to=None,
                status=SourceStatus.UNAVAILABLE,
                record_count=0,
                file_sha256="d" * 64,
                how_obtained="источник недоступен",
                tool_version="parser-0.1",
            ),
        ],
        schema_version="1.0.0",
        synthetic=True,
    )


def test_manifest_roundtrip() -> None:
    m = manifest()
    m2 = SnapshotManifest.model_validate_json(m.model_dump_json())
    assert m2 == m
    assert m2.sources[1].status is SourceStatus.UNAVAILABLE


def test_unavailable_source_visible_not_silent() -> None:
    """Недоступный источник (CN) обязан быть виден в manifest и пробрасываться в досье (C5)."""
    m = manifest()
    unavailable = [s for s in m.sources if s.status is SourceStatus.UNAVAILABLE]
    assert [s.source_id for s in unavailable] == ["nmpa"]


def test_source_record_payload_is_passthrough() -> None:
    rec = SourceRecord(
        record_id="ctgov-1",
        source_id="ctgov",
        kind="trial",
        payload={"NCTId": "NCT00000001", "BriefTitle": "ZX-1042 study"},
        provenance={
            "source_id": "ctgov",
            "record_locator": "NCT00000001",
            "ingest_date": "2026-09-30",
            "raw_sha256": "e" * 64,
            "snapshot_id": "2026-09-30",
        },
    )
    assert rec.payload["NCTId"] == "NCT00000001"  # payload как в источнике, без выдуманных полей
    SourceRecord.model_validate_json(rec.model_dump_json())


def test_manifest_requires_schema_version() -> None:
    data = manifest().model_dump()
    del data["schema_version"]
    with pytest.raises(ValidationError):
        SnapshotManifest.model_validate(data)
