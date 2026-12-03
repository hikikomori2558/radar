"""jRCT detail-поля → payload jrct.yml: без выдуманных Phase/SecondaryId, PIT-даты."""

from __future__ import annotations

import hashlib
from datetime import date

import pytest
from radar.ingest.adapters import AdapterError
from radar.ingest.parsers.jrct import jrct_record, parse_jrct_date, parse_jrct_fields

FIELDS = {
    "Date of registration": "Sept. 04, 2026",
    "Last modified on": "Oct. 29, 2026",
    "Trial ID": "jRCTs071260085",
    "Scientific Title": "A Multicenter Randomized Trial",
    "Public Title": "Public title",
    "Recruitment status": "Recruiting",
    "Target sample size": "72",
    "Health Condition(s) or Problem(s) Studied": "COVID-19",
    "Source of Monetary Support / Secondary Sponsor": "Meiji Seika Pharma Co., Ltd.",
    "Inclusion Criteria": "1 Adults",
    "Exclusion Criteria": "1 Severe illness",
    "Intervention(s)": "Vaccine A or Vaccine B",
    "Actual date of first enrollment": "Oct. 26, 2026",
}


def test_dates_parse_english_month_forms() -> None:
    assert parse_jrct_date("Sept. 04, 2026") == date(2026, 9, 4)
    assert parse_jrct_date("Oct. 29, 2026") == date(2026, 10, 29)
    assert parse_jrct_date("not a date") is None


def test_payload_uses_only_source_fields() -> None:
    payload = parse_jrct_fields(FIELDS)
    assert payload["jRCTId"] == "jRCTs071260085"
    assert payload["Status"] == "Recruiting"
    assert payload["EnrollmentCount"] == 72
    assert payload["Interventions"] == [{"name": "Vaccine A or Vaccine B"}]
    assert "Phase" not in payload  # на странице нет — не выдумываем
    assert "SecondaryId" not in payload
    assert "ResultsPosted" not in payload


def test_record_provenance_and_raw_hash() -> None:
    raw = b"<html>card</html>"
    record = jrct_record(
        FIELDS,
        source_url="https://jrct.mhlw.go.jp/en-latest-detail/jRCTs071260085",
        as_of=date(2026, 12, 3),
        raw=raw,
    )
    assert record.record_id == "jrct:jRCTs071260085"
    assert record.provenance.publication_date == date(2026, 10, 29)
    assert record.provenance.event_date == date(2026, 10, 26)
    assert record.provenance.raw_sha256 == hashlib.sha256(raw).hexdigest()


def test_missing_publication_is_rejected() -> None:
    with pytest.raises(AdapterError, match="даты публикации"):
        jrct_record({"Trial ID": "jRCT1"}, source_url="u", as_of=date(2026, 12, 3))


def test_adversarial_contacts_are_not_extracted() -> None:
    from radar.ingest.parsers.jrct import parse_jrct_fields

    fields = {
        "Trial ID": "jRCT1",
        "Last modified on": "Sept. 04, 2026",
        "Contact": "Иван",
        "电话": "+7 999",
        "email": "a@b.c",
    }
    payload = parse_jrct_fields(fields)
    text = str(payload)
    assert "Иван" not in text and "+7 999" not in text and "a@b.c" not in text
