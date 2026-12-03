"""NMPA reg_event: partial без indication, ActionDate обязательна, PIT."""

from __future__ import annotations

import hashlib
from datetime import date

import pytest
from radar.ingest.adapters import AdapterError
from radar.ingest.parsers.nmpa import nmpa_record

FIELDS = {
    "approval_number": "国药准字H20000737",
    "product_name": "愈美胶囊(Ⅰ)",
    "mah": "Example MAH",
    "action_date": "2025-02-27",
    "category": "化学药品",
    "original": "国药准字H20000737",
    "national_code": "86904251000317",
}


def test_partial_reg_event_without_indication() -> None:
    raw = b'{"data": {}}'
    record = nmpa_record(FIELDS, source_url="https://datasearch.nmpa.gov.cn/x", as_of=date(2026, 12, 3), raw=raw)
    assert record.record_id == "nmpa:国药准字H20000737"
    assert record.kind == "reg_event"
    payload = record.payload
    assert payload["Action"] == "approval"
    assert payload["Indication"] == ""  # в источнике отсутствует
    assert payload["Pathway"] == ""
    assert payload["MoleculeCode"] == "愈美胶囊(Ⅰ)"
    assert payload["MarketingAuthorizationHolder"] == "Example MAH"
    assert record.provenance.event_date == record.provenance.publication_date == date(2025, 2, 27)
    assert record.provenance.raw_sha256 == hashlib.sha256(raw).hexdigest()


def test_action_date_required() -> None:
    with pytest.raises(AdapterError, match="action_date"):
        nmpa_record({"approval_number": "X"}, source_url="u", as_of=date(2026, 12, 3))


def test_adversarial_contacts_are_not_extracted() -> None:
    fields = dict(FIELDS)
    fields.update({"contact": "Иван", "phone": "+7 999", "email": "a@b.c", "联系人": "Иван"})
    record = nmpa_record(fields, source_url="https://datasearch.nmpa.gov.cn/x", as_of=date(2026, 12, 3), raw=b"{}")
    text = str(record.payload)
    assert "Иван" not in text and "+7 999" not in text and "a@b.c" not in text
