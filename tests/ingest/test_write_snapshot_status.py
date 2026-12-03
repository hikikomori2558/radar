"""Контракт записи среза: PARTIAL пишется, unavailable чистит stale, дубли запрещены."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from contracts.base import Provenance
from contracts.snapshot import SnapshotManifest, SnapshotSource, SourceRecord, SourceStatus
from radar.ingest.loader import SnapshotError, load_snapshot, write_snapshot

AS_OF = date(2026, 12, 3)
EMPTY_SHA = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


def _record(record_id: str = "ctgov:NCT00000001") -> SourceRecord:
    return SourceRecord(
        record_id=record_id,
        source_id="ctgov",
        kind="trial",
        payload={"NCTId": "NCT00000001", "Title": "T", "Interventions": [{"name": "X"}]},
        provenance=Provenance(
            source_id="ctgov",
            record_locator="NCT00000001",
            ingest_date=AS_OF,
            raw_sha256="a" * 64,
            snapshot_id=AS_OF.isoformat(),
        ),
    )


def _manifest(status: SourceStatus) -> SnapshotManifest:
    return SnapshotManifest(
        snapshot_id=AS_OF.isoformat(),
        as_of_date=AS_OF,
        created_at=datetime(2026, 12, 3, tzinfo=UTC),
        schema_version="2.0",
        sources=[
            SnapshotSource(
                source_id="ctgov",
                coverage_from=None,
                coverage_to=AS_OF if status is not SourceStatus.UNAVAILABLE else None,
                status=status,
                record_count=0,
                file_sha256="0" * 64 if status is not SourceStatus.UNAVAILABLE else EMPTY_SHA,
                how_obtained="test",
                tool_version="t",
            )
        ],
    )


def test_partial_status_writes_file_and_loads(tmp_path: Path) -> None:
    write_snapshot(tmp_path / "s", _manifest(SourceStatus.PARTIAL), [_record()])
    assert (tmp_path / "s" / "ctgov" / "records.jsonl").exists()
    snapshot = load_snapshot(tmp_path / "s")
    assert snapshot.manifest.sources[0].status is SourceStatus.PARTIAL
    assert snapshot.manifest.sources[0].record_count == 1


def test_unavailable_removes_stale_file(tmp_path: Path) -> None:
    target = tmp_path / "s"
    write_snapshot(target, _manifest(SourceStatus.OK), [_record()])
    assert (target / "ctgov" / "records.jsonl").exists()
    write_snapshot(target, _manifest(SourceStatus.UNAVAILABLE), [])
    assert not (target / "ctgov" / "records.jsonl").exists()
    assert not (target / "ctgov").exists()  # пустой каталог тоже убран
    assert load_snapshot(target).manifest.sources[0].record_count == 0


def test_unavailable_with_records_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(SnapshotError, match="unavailable"):
        write_snapshot(tmp_path / "s", _manifest(SourceStatus.UNAVAILABLE), [_record()])


def test_ok_zero_records_writes_empty_file(tmp_path: Path) -> None:
    write_snapshot(tmp_path / "s", _manifest(SourceStatus.OK), [])
    path = tmp_path / "s" / "ctgov" / "records.jsonl"
    assert path.exists() and path.read_text(encoding="utf-8") == ""
    assert load_snapshot(tmp_path / "s").manifest.sources[0].record_count == 0
