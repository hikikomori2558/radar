"""WHO ICTRP Trial2 → payload ictrp.yml (stdlib; XML/HTML без внешних парсеров).

ICTRP — агрегатор: registry_code = ICTRP TrialID, нативные NCT/jRCT/ChiCTR —
в secondary_ids (нормализация префиксов JPRN-/CTIS). PII контактов не извлекаем.
"""

from __future__ import annotations

import hashlib
import html as html_lib
import re
from datetime import date, datetime
from typing import Any

from contracts.snapshot import SourceRecord

from radar.ingest.adapters import AdapterError, provenance

TOP_LABELS = (
    "Register",
    "Last refreshed on",
    "Main ID",
    "Date of registration",
    "Prospective Registration",
    "Primary sponsor",
    "Public title",
    "Scientific title",
    "Date of first enrolment",
    "Target sample size",
    "Recruitment status",
    "Study type",
    "Study design",
    "Phase",
    "Age minimum",
    "Age maximum",
    "Gender",
)
SECTIONS = {
    "Health Condition(s)": "condition",
    "Intervention(s)": "intervention",
    "Key inclusion & exclusion criteria": "criteria",
    "Secondary ID(s)": "secondary",
    "Primary Outcome(s)": "primary_outcomes",
    "Secondary Outcome(s)": "secondary_outcomes",
    "Source(s) of Monetary Support": "support",
    "Secondary Sponsor(s)": "sponsor2",
    "Ethics review": "ethics",
}
SECTION_SKIP = {"or Problem(s) studied"}
DATE_FORMATS = ("%d/%m/%Y", "%d %B %Y", "%d %b %Y", "%Y-%m-%d")


def parse_ictrp_date(value: str) -> date | None:
    text = str(value or "").strip()
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def html_to_lines(html: str) -> list[str]:
    """HTML → значимые строки (script/style убраны, теги схлопнуты, entities раскрыты)."""
    text = re.sub(r"<script.*?</script>", "", html, flags=re.S)
    text = re.sub(r"<style.*?</style>", "", text, flags=re.S)
    text = re.sub(r"<[^>]+>", "\n", text)
    text = html_lib.unescape(text)
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines()]
    return [line for line in lines if line]


def _is_top(line: str) -> bool:
    return any(line == f"{label}:" or line.startswith(f"{label}: ") for label in TOP_LABELS)


def _is_section(line: str) -> bool:
    return any(line == title or line.startswith(title) for title in SECTIONS)


def parse_ictrp_lines(lines: list[str]) -> dict[str, Any]:
    """Строки Trial2 → поля; секции собираются до следующей секции/лейбла."""
    fields: dict[str, Any] = {}
    index = 0
    while index < len(lines):
        line = lines[index]
        section_key = next((key for title, key in SECTIONS.items() if line == title or line.startswith(title)), None)
        if section_key is not None:
            block: list[str] = []
            cursor = index + 1
            while cursor < len(lines) and not _is_section(lines[cursor]) and not _is_top(lines[cursor]):
                if lines[cursor] not in SECTION_SKIP:
                    block.append(lines[cursor])
                cursor += 1
            fields[section_key] = "\n".join(block).strip()
            index = cursor
            continue
        for label in TOP_LABELS:
            if line == f"{label}:" or line.startswith(f"{label}: "):
                value = line[len(label) + 1 :].strip()
                if not value and index + 1 < len(lines) and not _is_top(lines[index + 1]):
                    value = lines[index + 1]
                    index += 1
                fields[label] = value
                break
        index += 1
    return fields


def normalize_secondary_ids(raw: str) -> list[str]:
    """Нативные ID из блока Secondary ID(s): JPRN-jRCT… → jRCT…, CTIS… → номер.

    Токены без цифр («Nil», «None», «known», служебные слова) — не ID и
    отбрасываются: иначе они становятся мнимыми must-link кандидатами.
    """
    found: list[str] = []
    for raw_token in re.split(r"[\s;,]+", raw or ""):
        token = raw_token.strip()
        if not token or not any(char.isdigit() for char in token):
            continue
        candidates = [token]
        if token.startswith("JPRN-"):
            candidates.append(token[len("JPRN-") :])
        if token.upper().startswith("CTIS"):
            candidates.append(token[4:])
        for candidate in candidates:
            if candidate and candidate not in found:
                found.append(candidate)
    return found


def parse_ictrp_fields(fields: dict[str, Any]) -> dict[str, Any]:
    trial_id = str(fields.get("Main ID") or "").strip()
    if not trial_id:
        raise AdapterError("ictrp: нет Main ID")
    payload: dict[str, Any] = {
        "TrialID": trial_id,
        "Public title": str(fields.get("Public title") or "").strip(),
        "Scientific title": str(fields.get("Scientific title") or "").strip(),
        "Phase": str(fields.get("Phase") or "").strip(),
        "Recruitment status": str(fields.get("Recruitment status") or "").strip(),
        "Primary sponsor": str(fields.get("Primary sponsor") or "").strip(),
    }
    condition = str(fields.get("condition") or "").strip()
    if condition:
        payload["Condition"] = condition
    criteria = str(fields.get("criteria") or "").strip()
    if criteria:
        payload["EligibilityCriteria"] = criteria
    enrollment = re.sub(r"[^\d]", "", str(fields.get("Target sample size") or ""))
    if enrollment:
        payload["Target size"] = int(enrollment)
    secondary = normalize_secondary_ids(str(fields.get("secondary") or ""))
    if secondary:
        payload["SecondaryIds"] = secondary
    intervention = str(fields.get("intervention") or "").strip()
    if intervention:
        payload["Interventions"] = [{"name": intervention}]
    return payload


def ictrp_record(
    html: str,
    *,
    source_url: str,
    as_of: date,
    ingest_date: date | None = None,
    snapshot_id: str | None = None,
) -> SourceRecord:
    """Trial2 HTML → trial-запись; publication = Last refreshed, event = first enrolment (≤ pub)."""
    fields = parse_ictrp_lines(html_to_lines(html))
    payload = parse_ictrp_fields(fields)
    publication = parse_ictrp_date(str(fields.get("Last refreshed on") or "")) or parse_ictrp_date(
        str(fields.get("Date of registration") or "")
    )
    if publication is None:
        raise AdapterError("ictrp: нет даты обновления/регистрации — PIT невозможен")
    enrollment = parse_ictrp_date(str(fields.get("Date of first enrolment") or ""))
    event = enrollment if enrollment is not None and enrollment <= publication else None
    raw = html.encode("utf-8")
    return SourceRecord(
        record_id=f"ictrp:{payload['TrialID']}",
        source_id="ictrp",
        kind="trial",
        payload=payload,
        provenance=provenance(
            source_id="ictrp",
            record_locator=payload["TrialID"],
            source_url=source_url,
            event_date=event,
            publication_date=publication,
            ingest_date=ingest_date or as_of,
            snapshot_id=snapshot_id or as_of.isoformat(),
            raw=raw,
            raw_sha256=hashlib.sha256(raw).hexdigest(),
        ),
    )
