"""jRCT (MHLW): detail-страница → payload jrct.yml (stdlib, без сети и PII).

Поля, которых на странице нет (Phase/StatusReason/SecondaryId/ResultsPosted),
НЕ выдумываются: mapping просто не получит ключ. Даты — из источника:
publication = Last modified on (fallback registration), event = actual enrollment
только если ≤ publication (ADR-0005). Контакты исследователей не извлекаются.
"""

from __future__ import annotations

import hashlib
import re
from datetime import date, datetime
from typing import Any

from contracts.snapshot import SourceRecord

from radar.ingest.adapters import AdapterError, provenance

ENROLLMENT_RE = re.compile(r"\d[\d,\s]*")


def parse_jrct_date(value: str) -> date | None:
    """«Sept. 04, 2026» / «Oct. 29, 2026» → date; иное — None (не угадываем)."""
    text = str(value or "").strip().replace(".", "").replace(",", "")
    parts = text.split()
    if len(parts) != 3:
        return None
    month = parts[0][:3].title()
    try:
        return datetime.strptime(f"{month} {parts[1]} {parts[2]}", "%b %d %Y").date()
    except ValueError:
        return None


def parse_enrollment(value: str) -> int | None:
    match = ENROLLMENT_RE.search(str(value or ""))
    if not match:
        return None
    try:
        return int(re.sub(r"[\s,]", "", match.group(0)))
    except ValueError:
        return None


def parse_jrct_fields(fields: dict[str, str]) -> dict[str, Any]:
    """Поля страницы → payload в форме jrct.yml; отсутствующие ключи не добавляются."""
    trial_id = str(fields.get("Trial ID") or "").strip()
    if not trial_id:
        raise AdapterError("jrct: нет Trial ID")
    payload: dict[str, Any] = {
        "jRCTId": trial_id,
        "Title": str(fields.get("Scientific Title") or "").strip(),
        "BriefTitle": str(fields.get("Public Title") or "").strip(),
        "OverallStatus": str(fields.get("Recruitment status") or "").strip(),
        "Status": str(fields.get("Recruitment status") or "").strip(),
        "Condition": str(
            fields.get("Health Condition(s) or Problem(s) Studied") or fields.get("Health Condition(s) Keyword") or ""
        ).strip(),
        "LeadSponsor": str(fields.get("Source of Monetary Support / Secondary Sponsor") or "").strip(),
        "Sponsor": str(fields.get("Source of Monetary Support / Secondary Sponsor") or "").strip(),
    }
    enrollment = parse_enrollment(fields.get("Target sample size", ""))
    if enrollment is not None:
        payload["EnrollmentCount"] = enrollment
    included = str(fields.get("Inclusion Criteria") or "").strip()
    excluded = str(fields.get("Exclusion Criteria") or "").strip()
    criteria = "\n\n".join(part for part in (included, excluded) if part)
    if criteria:
        payload["EligibilityCriteria"] = criteria
    intervention = str(fields.get("Intervention(s)") or "").strip()
    if intervention:
        payload["Interventions"] = [{"name": intervention}]
    return payload


def jrct_record(
    fields: dict[str, str],
    *,
    source_url: str,
    as_of: date,
    ingest_date: date | None = None,
    snapshot_id: str | None = None,
    raw: bytes | None = None,
) -> SourceRecord:
    """Поля страницы → trial-запись. Без даты публикации запись не создаётся (PIT)."""
    payload = parse_jrct_fields(fields)
    publication = parse_jrct_date(fields.get("Last modified on", "")) or parse_jrct_date(
        fields.get("Date of registration", "")
    )
    if publication is None:
        raise AdapterError("jrct: нет даты публикации/регистрации — PIT невозможен")
    enrollment_date = parse_jrct_date(fields.get("Actual date of first enrollment", ""))
    event = enrollment_date if enrollment_date is not None and enrollment_date <= publication else None
    raw_bytes = raw if raw is not None else repr(sorted(fields.items())).encode("utf-8")
    return SourceRecord(
        record_id=f"jrct:{payload['jRCTId']}",
        source_id="jrct",
        kind="trial",
        payload=payload,
        provenance=provenance(
            source_id="jrct",
            record_locator=payload["jRCTId"],
            source_url=source_url,
            event_date=event,
            publication_date=publication,
            ingest_date=ingest_date or as_of,
            snapshot_id=snapshot_id or as_of.isoformat(),
            raw=raw_bytes,
            raw_sha256=hashlib.sha256(raw_bytes).hexdigest(),
        ),
    )
