"""ChiCTR: XML карточки → payload для mappings/chictr.yml (stdlib, без сети, без PII).

Карточка ChiCTR содержит ссылку ``DownloadXml?path=…``; XML — стабильнее HTML и
не несёт контактов (их не извлекаем). Поиск выдаёт ссылки ``showproj.html?proj=…``.
"""

from __future__ import annotations

import hashlib
import re
import xml.etree.ElementTree as ET
from datetime import date
from typing import Any

from contracts.snapshot import SourceRecord

from radar.ingest.adapters import AdapterError, parse_date, provenance

BASE = "https://www.chictr.org.cn"
PROJ_RE = re.compile(r"showproj\.html\?proj=(\d+)")
XML_RE = re.compile(r'href="(\./bin/chictr/DownloadXml\?path=[^"]+)"')


def parse_search_links(html: str) -> list[str]:
    """Ссылки карточек из выдачи поиска (дедуп, стабильный порядок)."""
    return sorted({f"{BASE}/showproj.html?proj={proj}" for proj in PROJ_RE.findall(html)})


def xml_url_from_detail(html: str) -> str | None:
    """Абсолютный URL XML-выгрузки карточки (None — карточка без XML)."""
    match = XML_RE.search(html)
    if not match:
        return None
    return f"{BASE}/{match.group(1).removeprefix('./')}"


def _text(node: ET.Element | None, path: str, default: str = "") -> str:
    if node is None:
        return default
    found = node.find(path)
    return (found.text or "").strip() if found is not None and found.text else default


def _enrollment(raw: str) -> int:
    """«control group:42;Intervention group:42;» → 84 (сумма чисел плана набора)."""
    numbers = [int(value) for value in re.findall(r":\s*(\d+)", raw)]
    return sum(numbers)


def parse_chictr_xml(xml: bytes) -> dict[str, Any]:
    """ChiCTR XML → payload в форме chictr.yml (все значения — из источника)."""
    # stdlib ET небезопасен для DTD/ENTITY (billion laughs) — отсекаем до разбора
    if b"<!DOCTYPE" in xml or b"<!ENTITY" in xml:
        raise AdapterError("chictr: DTD/ENTITY в XML запрещены (безопасность)")
    try:
        root = ET.fromstring(xml)  # noqa: S314 — DTD/ENTITY отсечены выше, зависимостей нет
    except ET.ParseError as exc:
        raise AdapterError(f"chictr: битый XML: {exc}") from exc
    main = root.find("trial/main")
    if main is None:
        raise AdapterError("chictr: нет trial/main")
    trial_id = _text(main, "trial_id")
    if not trial_id:
        raise AdapterError("chictr: нет trial_id")
    title = _text(main, "public_title") or _text(main, "scientific_title")
    status = _text(main, "recruitment_status")
    included = _text(root, "trial/criteria/inclusion_criteria")
    excluded = _text(root, "trial/criteria/exclusion_criteria")
    secondary = [
        (node.text or "").strip()
        for node in root.findall("trial/secondary_ids/secondary_id/sec_id")
        if node.text and node.text.strip()
    ]
    posted = _text(main, "results_date_posted")
    posted = posted if posted and posted != "1900-01-01" else ""
    intervention = _text(main, "i_freetext")
    return {
        "ChiCTRId": trial_id,
        "Title": title,
        "BriefTitle": title,
        "Phase": _text(main, "phase"),
        "OverallStatus": status,
        "Status": status,
        "LeadSponsor": _text(main, "primary_sponsor"),
        "Sponsor": _text(main, "primary_sponsor"),
        "Condition": _text(main, "hc_freetext"),
        "EligibilityCriteria": f"{included}\n\nExclusion:\n{excluded}".strip(),
        "EnrollmentCount": _enrollment(_text(main, "target_size")),
        "SecondaryId": "; ".join(secondary),
        "ResultsPosted": posted,
        "Interventions": [{"name": intervention}] if intervention else [],
        "StudyType": _text(main, "study_type"),
        "StudyDesign": _text(main, "study_design"),
        "Countries": _text(root, "trial/countries/country2"),
        "PrimaryOutcome": _text(root, "trial/primary_outcome/prim_outcome"),
        "SecondaryOutcome": _text(root, "trial/secondary_outcome/sec_outcome"),
        "RegistrationDate": _text(main, "date_registration"),
        "TargetSizeRaw": _text(main, "target_size"),
    }


def chictr_record(
    xml: bytes,
    *,
    source_url: str,
    as_of: date,
    ingest_date: date | None = None,
    snapshot_id: str | None = None,
) -> SourceRecord:
    """XML карточки → trial-запись; publication = дата регистрации, event не выдумываем."""
    payload = parse_chictr_xml(xml)
    publication = parse_date(payload["RegistrationDate"])
    return SourceRecord(
        record_id=f"chictr:{payload['ChiCTRId']}",
        source_id="chictr",
        kind="trial",
        payload=payload,
        provenance=provenance(
            source_id="chictr",
            record_locator=payload["ChiCTRId"],
            source_url=source_url,
            event_date=None,
            publication_date=publication,
            ingest_date=ingest_date or as_of,
            snapshot_id=snapshot_id or as_of.isoformat(),
            raw=xml,
            raw_sha256=hashlib.sha256(xml).hexdigest(),
        ),
    )
