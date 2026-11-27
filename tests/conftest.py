"""Общие фикстуры тестов."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from contracts.base import Field, FieldStatus, Provenance

REPO_ROOT = Path(__file__).resolve().parent.parent


def make_provenance(
    record_locator: str = "NCT00000001",
    ingest: date = date(2026, 9, 30),
    event: date | None = date(2026, 9, 1),
    publication: date | None = date(2026, 9, 15),
) -> Provenance:
    return Provenance(
        source_id="ctgov",
        record_locator=record_locator,
        event_date=event,
        publication_date=publication,
        ingest_date=ingest,
        raw_sha256="a" * 64,
        snapshot_id="2026-09-30",
    )


def known_field(value: object) -> Field[object]:
    return Field(status=FieldStatus.KNOWN, value=value, provenance=[make_provenance()])


@pytest.fixture
def repo_root() -> Path:
    return REPO_ROOT


@pytest.fixture
def fixed_now() -> datetime:
    return datetime(2026, 11, 27, 12, 0, 0, tzinfo=UTC)
