"""ICTRP XML (WHO TrialService) — опциональный канал с кредами.

Анонимный HTML остаётся основным; XML включается только при
ICTRP_XML_URL + ICTRP_USERNAME/ICTRP_PASSWORD. Без кредов — unavailable,
без подмены. Формат зависит от WHO; парсер принимает простые <Trial> записи
(MainID/PublicTitle/SecondaryID/...), тесты — на фикстуре.
"""

from __future__ import annotations

import base64
import hashlib
import os
import xml.etree.ElementTree as ET
from datetime import date
from typing import Any
from urllib.parse import quote

from contracts.snapshot import SourceRecord
from radar.ingest.adapters import AdapterError, provenance
from radar.ingest.parsers.ictrp import parse_ictrp_date

from harvest.breaker import FetchError
from harvest.fetch import FetchClient
from harvest.report import HarvestReport

DEFAULT_XML_URL = "https://trialsearch.who.int/TrialService.asmx/GetTrial"
FIELD_MAP = {
    "MainID": "TrialID",
    "TrialID": "TrialID",
    "PublicTitle": "Public title",
    "ScientificTitle": "Scientific title",
    "Condition": "Condition",
    "Intervention": "Interventions",
    "Phase": "Phase",
    "Sponsor": "Primary sponsor",
    "LastRefreshed": "Last refreshed",
    "DateOfRegistration": "Date of registration",
}


def _text(node: ET.Element, names: tuple[str, ...]) -> str:
    for child in node:
        tag = child.tag.rsplit("}", 1)[-1]
        if tag in names and (child.text or "").strip():
            return str(child.text).strip()
    return ""


def parse_ictrp_xml(xml: bytes) -> list[dict[str, Any]]:
    root = ET.fromstring(xml)  # noqa: S314 — WHO XML, DTD/ENTITY не разрешаем
    records: list[dict[str, Any]] = []
    for node in root.iter():
        if node.tag.rsplit("}", 1)[-1] not in ("Trial", "TrialRecord"):
            continue
        payload: dict[str, Any] = {}
        for tag in node:
            name = tag.tag.rsplit("}", 1)[-1]
            if name in FIELD_MAP and (tag.text or "").strip():
                payload[FIELD_MAP[name]] = (tag.text or "").strip()
        secs = [
            str(child.text).strip()
            for child in node
            if child.tag.rsplit("}", 1)[-1] in ("SecondaryID", "SecondaryId") and (child.text or "").strip()
        ]
        if secs:
            payload["SecondaryIds"] = secs
        if payload.get("TrialID"):
            records.append(payload)
    return records


def xml_record(
    payload: dict[str, Any], *, source_url: str, raw: bytes, as_of: date, ingest_date: date | None = None
) -> SourceRecord:
    trial_id = str(payload["TrialID"])
    publication = parse_ictrp_date(str(payload.get("Last refreshed") or payload.get("Date of registration") or ""))
    if publication is None:
        raise AdapterError("ictrp XML: нет даты обновления/регистрации — PIT невозможен")
    return SourceRecord(
        record_id=f"ictrp:{trial_id}",
        source_id="ictrp",
        kind="trial",
        payload=payload,
        provenance=provenance(
            source_id="ictrp",
            record_locator=trial_id,
            source_url=source_url,
            event_date=None,
            publication_date=publication,
            ingest_date=ingest_date or as_of,
            snapshot_id=as_of.isoformat(),
            raw=raw,
            raw_sha256=hashlib.sha256(raw).hexdigest(),
        ),
    )


async def collect_ictrp_xml(
    client: FetchClient,
    *,
    trial_ids: list[str],
    as_of: date,
    report: HarvestReport,
    ingest_date: date | None = None,
) -> list[SourceRecord]:
    username = os.environ.get("ICTRP_USERNAME", "")
    password = os.environ.get("ICTRP_PASSWORD", "")
    base = os.environ.get("ICTRP_XML_URL", DEFAULT_XML_URL)
    source = report.source("ictrp")
    if not username or not password:
        source.status = "unavailable"
        source.error = "ICTRP_USERNAME/PASSWORD не заданы"
        return []
    token = base64.b64encode(f"{username}:{password}".encode()).decode()
    headers = {"Authorization": f"Basic {token}"}
    out: list[SourceRecord] = []
    for trial_id in sorted(dict.fromkeys(trial_ids)):
        url = f"{base}?id={quote(trial_id)}"
        try:
            response = await client.get(url, source="ictrp", ext="xml", headers=headers)
        except FetchError as exc:
            source.observe(errors=1)
            source.error = f"{trial_id}: {exc.kind}"
            continue
        try:
            for payload in parse_ictrp_xml(response.content):
                out.append(
                    xml_record(payload, source_url=url, raw=response.content, as_of=as_of, ingest_date=ingest_date)
                )
                source.observe(pages=1, records=1)
        except ET.ParseError as exc:
            source.observe(errors=1)
            source.error = f"{trial_id}: XML {exc}"
    if not out and source.status == "ok":
        source.status = "unavailable"
        source.error = "0 записей в XML"
    return out
