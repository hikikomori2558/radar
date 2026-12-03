"""NMPA (datasearch): запись одобрения → payload nmpa.yml (partial, без indication).

В источнике НЕТ indication и истинного pathway; MoleculeCode — название продукта.
Поля заполняются только фактами источника; отсутствующее остаётся пустым.
"""

from __future__ import annotations

import hashlib
from datetime import date
from typing import Any

from contracts.snapshot import SourceRecord

from radar.ingest.adapters import AdapterError, parse_date, provenance


def nmpa_record(
    fields: dict[str, Any],
    *,
    source_url: str,
    as_of: date,
    ingest_date: date | None = None,
    snapshot_id: str | None = None,
    raw: bytes | None = None,
) -> SourceRecord:
    """Одобрение NMPA → reg_event; ActionDate обязательна (PIT), indication пустая."""
    approval = str(fields.get("approval_number") or "").strip()
    product = str(fields.get("product_name") or "").strip()
    action_date = parse_date(str(fields.get("action_date") or ""))
    if not approval:
        raise AdapterError("nmpa: нет approval_number")
    if action_date is None:
        raise AdapterError("nmpa: нет action_date — PIT невозможен")
    payload: dict[str, Any] = {
        "Action": "approval",
        "ActionDate": action_date.isoformat(),
        "MoleculeCode": product,
        "NMPAId": approval,
        "Indication": "",  # в источнике отсутствует — не выдумываем
        "Pathway": "",
    }
    for extra, key in (
        ("mah", "MarketingAuthorizationHolder"),
        ("category", "ProductCategory"),
        ("original", "OriginalApprovalNumber"),
        ("national_code", "NationalDrugCode"),
    ):
        value = str(fields.get(extra) or "").strip()
        if value:
            payload[key] = value
    raw_bytes = raw if raw is not None else repr(sorted(fields.items())).encode("utf-8")
    return SourceRecord(
        record_id=f"nmpa:{approval}",
        source_id="nmpa",
        kind="reg_event",
        payload=payload,
        provenance=provenance(
            source_id="nmpa",
            record_locator=approval,
            source_url=source_url,
            event_date=action_date,
            publication_date=action_date,
            ingest_date=ingest_date or as_of,
            snapshot_id=snapshot_id or as_of.isoformat(),
            raw=raw_bytes,
            raw_sha256=hashlib.sha256(raw_bytes).hexdigest(),
        ),
    )
