"""CDE-карточка → payload cde.yml: поля, критерии, secondary CTR, PIT-дата."""

from __future__ import annotations

import hashlib
from datetime import date

import pytest
from radar.ingest.adapters import AdapterError
from radar.ingest.parsers.cde import cde_record, parse_cde_fields

FIELDS = {
    "登记号": "CTR20263954",
    "试验状态": "进行中",
    "首次公示信息日期": "2026-10-23",
    "申请人名称": "Example Pharma",
    "适应症": "晚期实体瘤",
    "试验专业题目": "Professional title",
    "试验通俗题目": "Public title",
    "试验分期": "I期",
    "目标入组人数": "国内: 140 ；",
    "相关登记号": "CTR20260001; CTR20260002",
    "药物名称": "GEN-725片",
    "入选标准": "1 理解并自愿签署知情同意书；",
    "排除标准": "1 过敏史；",
}


def test_payload_fields_and_no_contacts() -> None:
    payload = parse_cde_fields(FIELDS)
    assert payload["CTRId"] == "CTR20263954"
    assert payload["Phase"] == "I期"
    assert payload["EnrollmentCount"] == 140
    assert payload["SecondaryId"] == "CTR20260001; CTR20260002"
    assert payload["Interventions"] == [{"name": "GEN-725片"}]
    assert "入选标准" in payload["EligibilityCriteria"] and "排除标准" in payload["EligibilityCriteria"]
    assert not any("联系人" in key for key in payload)


def test_record_provenance_publication_and_raw_hash() -> None:
    raw = b"<html>cde</html>"
    record = cde_record(FIELDS, source_url="https://www.chinadrugtrials.org.cn/x", as_of=date(2026, 12, 3), raw=raw)
    assert record.record_id == "cde:CTR20263954"
    assert record.provenance.publication_date == date(2026, 10, 23)
    assert record.provenance.event_date is None
    assert record.provenance.raw_sha256 == hashlib.sha256(raw).hexdigest()


def test_missing_publication_is_rejected() -> None:
    with pytest.raises(AdapterError, match="首次公示"):
        cde_record({"登记号": "CTR1"}, source_url="u", as_of=date(2026, 12, 3))


def test_adversarial_contacts_are_not_extracted() -> None:
    fields = dict(FIELDS)
    fields.update({"联系人": "Иван", "联系人电话": "+7 999", "联系人Email": "a@b.c", "contact": "x"})
    payload = parse_cde_fields(fields)
    text = str(payload)
    assert "Иван" not in text and "+7 999" not in text and "a@b.c" not in text
