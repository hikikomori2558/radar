"""Mappings v2 (FIX F8.2): вложенные пути CT.gov API v2, списки, verified-признак.

Проверяем на образце в формате реального v2 (data/fixtures/payload_samples/):
все заявленные поля извлекаются, ничего не выдумывается, непроверенность видна.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest
from contracts.snapshot import SourceRecord
from radar.ingest.loader import SnapshotError, apply_mapping, load_mapping
from radar.normalize.engine import normalize_record

SAMPLE = Path("data/fixtures/payload_samples/ctgov_v2_NCT00000000.json")
REAL_SAMPLE = Path("data/fixtures/payload_samples/ctgov_v2_real_NCT02794571.json")


@pytest.fixture(scope="module")
def v2_record() -> SourceRecord:
    return SourceRecord(
        record_id="NCT00000000",
        source_id="ctgov",
        kind="trial",
        payload=json.loads(SAMPLE.read_text(encoding="utf-8")),
        provenance={
            "source_id": "ctgov",
            "record_locator": "NCT00000000",
            "event_date": None,
            "publication_date": "2026-10-15",
            "ingest_date": "2026-10-31",
            "raw_sha256": "a" * 64,
            "snapshot_id": "2026-10-31",
        },
    )


def test_mapping_extracts_v2_fields(v2_record: SourceRecord) -> None:
    mapped = apply_mapping(v2_record, load_mapping("ctgov"))
    assert mapped["registry_code"] == "NCT00000000"
    assert mapped["title"].startswith("A Study of ZX-1042")
    assert mapped["phase"] == ["PHASE1", "PHASE2"]  # список v2 не склеен в строку
    assert mapped["status"] == "RECRUITING"
    assert mapped["sponsor"] == "NovaParma"
    assert mapped["collaborators"] == ["Izvarino Pharma"]
    assert mapped["conditions"] == [
        "Metastatic Castration-Resistant Prostate Cancer",
        "BRCA Mutation",
    ]
    assert mapped["enrollment"] == 120
    assert mapped["secondary_ids"] == ["jRCT-000001", "2026-000001-01"]
    assert [i["name"] for i in mapped["interventions"]] == ["ZX-1042", "Placebo"]
    assert mapped["allocation"] == "RANDOMIZED"
    assert mapped["masking"] == "DOUBLE"
    assert mapped["arm_labels"] == ["ZX-1042 200 mg", "Placebo"]
    assert mapped["primary_endpoints"][0]["measure"] == "Progression-free survival"
    assert mapped["start_date"] == "2026-03-01"
    assert mapped["primary_completion_date"] == "2028-06-01"
    assert mapped["completion_date"] == "2029-01-01"
    assert mapped["locations_countries"] == ["Russian Federation", "Kazakhstan"]
    assert "Inclusion Criteria" in mapped["eligibility"]


def test_mapping_is_marked_verified(v2_record: SourceRecord) -> None:
    """Mapping сверен с живым API v2 (NCT02794571) → verified: true (МП П1)."""
    mapping = load_mapping("ctgov")
    assert mapping["verified"] is True
    assert mapping["source_ref"]
    mapped = apply_mapping(v2_record, mapping)
    assert mapped["mapping_verified"] is True


def test_real_api_v2_sample_extracts_design_and_eligibility() -> None:
    """Полный ответ API v2: критерии, дизайн, руки — извлекаются, не выдумываются."""
    record = SourceRecord(
        record_id="NCT02794571",
        source_id="ctgov",
        kind="trial",
        payload=json.loads(REAL_SAMPLE.read_text(encoding="utf-8")),
        provenance={
            "source_id": "ctgov",
            "record_locator": "NCT02794571",
            "event_date": None,
            "publication_date": "2024-12-05",
            "ingest_date": "2026-12-03",
            "raw_sha256": "d" * 64,
            "snapshot_id": "2026-12-03",
        },
    )
    mapped = apply_mapping(record, load_mapping("ctgov"))
    assert mapped["mapping_verified"] is True
    assert "Inclusion Criteria" in mapped["eligibility"]
    assert mapped["allocation"] == "NON_RANDOMIZED"
    assert mapped["intervention_model"] == "PARALLEL"
    assert mapped["masking"] == "NONE"
    assert len(mapped["arm_labels"]) == 12
    assert mapped["primary_endpoints"][0]["measure"].startswith("Percentage of Participants")


def test_normalize_keeps_v2_payload_fields(v2_record: SourceRecord) -> None:
    """Нормализация не теряет интервенции/даты/конечные точки; статус известен."""
    mapped = apply_mapping(v2_record, load_mapping("ctgov"))
    rec = normalize_record(mapped)
    assert rec.fields["status"] == "recruiting"
    assert rec.fields["enrollment"] == 120
    assert rec.fields["arms_count"] == 2
    assert rec.fields["interventions"][0]["name"] == "ZX-1042"
    assert rec.fields["start_date"] == "2026-03-01"
    assert rec.fields["primary_endpoints"][0]["measure"] == "Progression-free survival"
    assert rec.field_statuses["status"] == "known"
    assert rec.field_statuses["enrollment"] == "known"
    assert rec.field_statuses["phase"] == "known"  # список [PHASE1, PHASE2] → phase1_2


def test_scalar_wrapped_for_many_field() -> None:
    """v1-поле Condition строкой не ломает many-поле: оборачивается в список."""
    rec = SourceRecord(
        record_id="X1",
        source_id="ctgov",
        kind="trial",
        payload={"NCTId": "NCT1", "Condition": "prostate cancer"},
        provenance={
            "source_id": "ctgov",
            "record_locator": "NCT1",
            "event_date": None,
            "publication_date": None,
            "ingest_date": "2026-10-31",
            "raw_sha256": "b" * 64,
            "snapshot_id": "2026-10-31",
        },
    )
    mapped = apply_mapping(rec, load_mapping("ctgov"))
    assert mapped["conditions"] == ["prostate cancer"]


def test_bad_spec_rejected() -> None:
    """Кривая спецификация поля — ошибка, а не тихое None."""
    rec = SourceRecord(
        record_id="X2",
        source_id="ctgov",
        kind="trial",
        payload={"NCTId": "NCT2"},
        provenance={
            "source_id": "ctgov",
            "record_locator": "NCT2",
            "event_date": None,
            "publication_date": None,
            "ingest_date": "2026-10-31",
            "raw_sha256": "c" * 64,
            "snapshot_id": "2026-10-31",
        },
    )
    with pytest.raises(SnapshotError, match="paths"):
        apply_mapping(rec, {"fields": {"title": {"many": True}}})


_ = date  # используется в аннотациях провенанса (mypy)
