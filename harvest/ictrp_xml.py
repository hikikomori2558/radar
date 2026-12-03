"""ICTRP XML (WHO TrialService SOAP) — только с кредами ICTRP_USERNAME/PASSWORD.

Анонимный HTML остаётся основным. XML: SOAP POST GetTrialDetails по WSDL
TrialService.asmx; креды идут в теле, не в URL. Без даты публикации запись
отвергается (PIT), без кредов — честный unavailable.
"""

from __future__ import annotations

import base64
import hashlib
import os
import xml.etree.ElementTree as ET
from datetime import date
from typing import Any

from contracts.snapshot import SourceRecord
from radar.ingest.adapters import AdapterError, provenance
from radar.ingest.parsers.ictrp import normalize_secondary_ids, parse_ictrp_date

from harvest.breaker import FetchError
from harvest.fetch import FetchClient
from harvest.report import HarvestReport

DEFAULT_XML_URL = "https://trialsearch.who.int/TrialService.asmx"
SOAP_NS = "http://schemas.xmlsoap.org/soap/envelope/"
SERVICE_NS = "https://trialsearch.who.int/"
FIELD_MAP = {
    "MainID": "TrialID",
    "TrialID": "TrialID",
    "PublicTitle": "Public title",
    "ScientificTitle": "Scientific title",
    "Condition": "Condition",
    "Intervention": "Interventions",
    "Phase": "Phase",
    "Sponsor": "Primary sponsor",
    "PrimarySponsor": "Primary sponsor",
    "LastRefreshed": "Last refreshed",
    "DateOfRegistration": "Date of registration",
}
SECONDARY_TAGS = {"SecondaryID", "SecondaryId", "SecondaryIDnum"}


def _guard_xml(xml: bytes) -> None:
    upper = xml[:4096].upper()
    if b"<!DOCTYPE" in upper or b"<!ENTITY" in upper:
        raise AdapterError("ictrp XML: DOCTYPE/ENTITY запрещены")


def parse_ictrp_xml(xml: bytes) -> list[dict[str, Any]]:
    _guard_xml(xml)
    root = ET.fromstring(xml)  # noqa: S314 — после DOCTYPE/ENTITY guard
    records: list[dict[str, Any]] = []
    for node in root.iter():
        children = list(node)
        tags = {child.tag.rsplit("}", 1)[-1] for child in children}
        if not (tags & {"MainID", "TrialID"}):
            continue
        payload: dict[str, Any] = {}
        for tag in children:
            name = tag.tag.rsplit("}", 1)[-1]
            if name in FIELD_MAP and (tag.text or "").strip():
                payload[FIELD_MAP[name]] = (tag.text or "").strip()
        secs = [
            str(child.text).strip()
            for child in children
            if child.tag.rsplit("}", 1)[-1] in SECONDARY_TAGS and child.text
        ]
        if secs:
            payload["SecondaryIds"] = normalize_secondary_ids(" ".join(secs))
        if payload.get("TrialID"):
            records.append(payload)
    return records


def _soap_body(trial_id: str, username: str, password: str) -> bytes:
    # XML-escape минимальный: ID/креды — обычные токены, но экранируем &<>
    esc = lambda value: value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")  # noqa: E731
    return f"""<?xml version="1.0" encoding="utf-8"?>
<soap:Envelope xmlns:soap="{SOAP_NS}"><soap:Body>
<GetTrialDetails xmlns="{SERVICE_NS}">
<TrialIDnum>{esc(trial_id)}</TrialIDnum><username>{esc(username)}</username><password>{esc(password)}</password>
</GetTrialDetails></soap:Body></soap:Envelope>""".encode()


def _auth_placeholder(username: str, password: str) -> str:
    return base64.b64encode(f"{username}:{password}".encode()).decode()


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
    url = os.environ.get("ICTRP_XML_URL", DEFAULT_XML_URL)
    source = report.source("ictrp")
    if not username or not password:
        source.status = "unavailable"
        source.error = "ICTRP_USERNAME/PASSWORD не заданы"
        return []
    out: list[SourceRecord] = []
    headers = {
        "Content-Type": "text/xml; charset=utf-8",
        "SOAPAction": f'"{SERVICE_NS}GetTrialDetails"',
    }
    for trial_id in sorted(dict.fromkeys(trial_ids)):
        try:
            response = await client.post(
                url, body=_soap_body(trial_id, username, password), source="ictrp", ext="xml", headers=headers
            )
        except FetchError as exc:
            source.observe(errors=1)
            source.error = f"{trial_id}: {exc.kind}"
            continue
        try:
            parsed = parse_ictrp_xml(response.content)
            if not parsed:
                raise AdapterError("ictrp XML: пустой ответ")
            for payload in parsed:
                out.append(
                    xml_record(payload, source_url=url, raw=response.content, as_of=as_of, ingest_date=ingest_date)
                )
                source.observe(pages=1, records=1)
        except (ET.ParseError, AdapterError) as exc:
            source.observe(errors=1)
            source.error = f"{trial_id}: {exc}"
    if not out and source.status == "ok":
        source.status = "unavailable"
        source.error = "0 записей в XML"
    return out
