"""Адаптеры источников → SourceRecord: payload-форма для mappings, провенанс с тремя датами."""

from __future__ import annotations

from datetime import date

import pytest
from radar.ingest.adapters import (
    AdapterError,
    ctgov_record,
    openfda_records,
    parse_date,
    publication_record,
)

AS_OF_A = date(2026, 10, 31)
AS_OF_B = date(2026, 12, 3)


def _ctgov_study(nct: str = "NCT06123456", last_update: str = "2026-11-20", start: str = "2025-01-15") -> dict:
    return {
        "protocolSection": {
            "identificationModule": {"nctId": nct, "briefTitle": "Study of Example in mCRPC"},
            "statusModule": {
                "overallStatus": "RECRUITING",
                "lastUpdatePostDateStruct": {"date": last_update},
                "startDateStruct": {"date": start},
            },
            "designModule": {"phases": ["PHASE1", "PHASE2"], "enrollmentInfo": {"count": 120}},
            "armsInterventionsModule": {"interventions": [{"name": "Saruparib"}]},
            "conditionsModule": {"conditions": ["Metastatic Castration-Resistant Prostate Cancer"]},
        }
    }


def test_parse_date_iso_and_openfda() -> None:
    assert parse_date("2025-01-22") == date(2025, 1, 22)
    assert parse_date("20250122") == date(2025, 1, 22)
    assert parse_date("") is None
    assert parse_date("not-a-date") is None


def test_ctgov_record_dates_and_payload_identity() -> None:
    study = _ctgov_study()
    record = ctgov_record(study, as_of=AS_OF_A, ingest_date=AS_OF_B)
    assert record.record_id == "ctgov:NCT06123456"
    assert record.payload == study  # payload как в источнике (pydantic копирует)
    prov = record.provenance
    assert prov.publication_date == date(2026, 11, 20)  # lastUpdate
    assert prov.event_date == date(2025, 1, 15)  # start ≤ publication
    assert prov.ingest_date == AS_OF_B and prov.snapshot_id == AS_OF_A.isoformat()
    assert len(prov.raw_sha256) == 64


def test_ctgov_future_start_is_not_event_date() -> None:
    study = _ctgov_study(start="2026-12-30")
    record = ctgov_record(study, as_of=AS_OF_B)
    assert record.provenance.event_date is None  # start позже publication — не событие


def test_ctgov_without_nct_is_adapter_error() -> None:
    with pytest.raises(AdapterError, match="nctId"):
        ctgov_record({"protocolSection": {"statusModule": {}}}, as_of=AS_OF_B)


def _openfda_result() -> dict:
    return {
        "application_number": "NDA021038",
        "sponsor_name": "EXAMPLE PHARMA",
        "products": [{"brand_name": "EXAMPLIN", "active_ingredients": [{"name": "SARUPARIB"}]}],
        "submissions": [
            {
                "submission_type": "ORIG",
                "submission_number": "1",
                "submission_status": "AP",
                "submission_status_date": "20250122",
                "submission_class_code_description": "Type 1 - New Molecular Entity",
                "indications_for_use": ["Treatment of mCRPC"],
            },
            {
                "submission_number": "2",
                "submission_status": "WITHDRAWN",
                "submission_status_date": "20250201",
            },
        ],
    }


def test_openfda_only_approved_with_iso_dates() -> None:
    records = openfda_records(_openfda_result(), as_of=AS_OF_B)
    assert len(records) == 1  # withdrawn не событие
    record = records[0]
    assert record.record_id == "fda:NDA021038:1"
    assert record.payload["ActionDate"] == "2025-01-22"
    assert record.payload["MoleculeCode"] == "SARUPARIB"
    assert record.payload["BLANumber"] == "NDA021038"
    assert record.provenance.event_date == record.provenance.publication_date == date(2025, 1, 22)


def test_publication_record_links_trial() -> None:
    record = publication_record(
        {"pmid": "43089992", "title": "Saruparib in mCRPC", "firstPublicationDate": "2026-11-19"},
        trial_id="NCT06123456",
        as_of=AS_OF_B,
    )
    assert record.record_id == "publications:43089992"
    assert record.kind == "publication"
    assert record.payload["TrialId"] == "NCT06123456"
    assert record.provenance.publication_date == date(2026, 11, 19)
