"""Инварианты Field и Provenance (МП §6.1) + JSON round-trip."""

from __future__ import annotations

from datetime import date

import pytest
from contracts.base import Candidate, Field, FieldStatus, Provenance
from pydantic import ValidationError

from tests.conftest import make_provenance


def known(value: str) -> Field[str]:
    return Field(status=FieldStatus.KNOWN, value=value, provenance=[make_provenance()])


def test_known_field_without_provenance_invalid() -> None:
    """МП §6.3: Field со статусом KNOWN без provenance невалиден."""
    with pytest.raises(ValidationError, match="provenance"):
        Field(status=FieldStatus.KNOWN, value="abc", provenance=[])


def test_known_field_requires_value() -> None:
    with pytest.raises(ValidationError, match="value"):
        Field(status=FieldStatus.KNOWN, value=None, provenance=[make_provenance()])


def test_conflict_requires_candidates_and_no_single_value() -> None:
    """CONFLICT хранит ВСЕ значения (МП П3), не выбирает одно."""
    pa = make_provenance(record_locator="jrct-R0001")
    pb = make_provenance(record_locator="ctgov-NCT1", ingest=date(2026, 10, 31))
    field: Field[int] = Field(
        status=FieldStatus.CONFLICT,
        candidates=[
            Candidate(value=100, provenance=[pa], text_offset=0, text_length=3, rule_id="LF-test.a"),
            Candidate(value=120, provenance=[pb], text_offset=10, text_length=3, rule_id="LF-test.b"),
        ],
    )
    assert field.value is None
    assert len(field.candidates) == 2
    with pytest.raises(ValidationError, match="candidates"):
        Field(status=FieldStatus.CONFLICT, candidates=[])


def test_unknown_and_unavailable_carry_no_value() -> None:
    with pytest.raises(ValidationError):
        Field(status=FieldStatus.UNKNOWN, value="x")
    with pytest.raises(ValidationError):
        Field(status=FieldStatus.UNAVAILABLE, value="x")


def test_three_dates_stored_separately() -> None:
    """Три даты не склеиваются: событие / публикация / загрузка — разные поля (КС)."""
    p = Provenance(
        source_id="fda",
        record_locator="BLA123",
        event_date=date(2026, 5, 1),
        publication_date=date(2026, 6, 1),
        ingest_date=date(2026, 9, 30),
        raw_sha256="b" * 64,
        snapshot_id="2026-09-30",
    )
    assert p.event_date != p.publication_date != p.ingest_date
    # При отсутствующих датах они остаются None, а не подменяются ingest_date.
    p2 = make_provenance(event=None, publication=None)
    assert p2.event_date is None
    assert p2.publication_date is None
    assert p2.ingest_date == date(2026, 9, 30)


def test_provenance_sha256_shape() -> None:
    with pytest.raises(ValidationError):
        make_provenance().__class__.model_validate(
            {
                "source_id": "x",
                "record_locator": "y",
                "ingest_date": "2026-01-01",
                "raw_sha256": "zz",
                "snapshot_id": "s",
            }
        )


def test_field_json_roundtrip() -> None:
    """МП §6.3: round-trip модель → JSON → модель на фикстурах."""
    f = known("trial-value")
    f2 = Field[str].model_validate_json(f.model_dump_json())
    assert f2 == f
    assert f2.provenance[0].event_date == date(2026, 9, 1)
