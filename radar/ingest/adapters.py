"""Адаптеры сырья реестров → SourceRecord среза (без сети; тесты на образцах).

Payload — значения источника в форме, ожидаемой mapping-файлами
(``radar/ingest/mappings/<source>.yml``); ``provenance.raw_sha256`` — хэш
ИСХОДНОЙ записи источника (для ctgov payload совпадает с ней). Три даты
(event/publication/ingest) хранятся раздельно (ADR-0005), snapshot_id — as_of.

Живой сбор и запись среза — ``scripts/harvest_snapshot.py`` (следующий PR).
"""

from __future__ import annotations

from datetime import date
from typing import Any

from contracts.base import Provenance
from contracts.snapshot import SourceRecord

from radar.provenance.chain import canonical_json, sha256_hex


class AdapterError(ValueError):
    """Запись источника не может быть превращена в SourceRecord (нет ID/даты)."""


def parse_date(value: Any) -> date | None:
    """ISO (YYYY-MM-DD) или openFDA YYYYMMDD → date; пустое/битое → None."""
    if value is None:
        return None
    text = str(value).strip()
    if len(text) == 8 and text.isdigit():
        return date(int(text[:4]), int(text[4:6]), int(text[6:]))
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def provenance(
    *,
    source_id: str,
    record_locator: str,
    source_url: str | None,
    event_date: date | None,
    publication_date: date | None,
    ingest_date: date,
    snapshot_id: str,
    raw: Any,
    raw_sha256: str | None = None,
) -> Provenance:
    """Провенанс записи: даты раздельно, хэш сырья, snapshot_id = as_of среза."""
    return Provenance(
        source_id=source_id,
        record_locator=record_locator,
        source_url=source_url,
        event_date=event_date,
        publication_date=publication_date,
        ingest_date=ingest_date,
        raw_sha256=raw_sha256 or sha256_hex(canonical_json(raw)),
        snapshot_id=snapshot_id,
    )


def _ctgov_section(study: dict[str, Any], name: str) -> dict[str, Any]:
    return (study.get("protocolSection") or {}).get(name) or {}


def ctgov_record(
    study: dict[str, Any],
    *,
    as_of: date,
    ingest_date: date | None = None,
    snapshot_id: str | None = None,
) -> SourceRecord:
    """CT.gov v2 study → trial-запись. publication = lastUpdate, event = start (если ≤ publication)."""
    nct = str(_ctgov_section(study, "identificationModule").get("nctId") or "").strip()
    if not nct:
        raise AdapterError("ctgov: в study нет identificationModule.nctId")
    status = _ctgov_section(study, "statusModule")
    publication = parse_date((status.get("lastUpdatePostDateStruct") or {}).get("date"))
    start = parse_date((status.get("startDateStruct") or {}).get("date"))
    event = start if start is not None and publication is not None and start <= publication else None
    ingest = ingest_date or as_of
    return SourceRecord(
        record_id=f"ctgov:{nct}",
        source_id="ctgov",
        kind="trial",
        payload=study,
        provenance=provenance(
            source_id="ctgov",
            record_locator=nct,
            source_url=f"https://clinicaltrials.gov/study/{nct}",
            event_date=event,
            publication_date=publication,
            ingest_date=ingest,
            snapshot_id=snapshot_id or as_of.isoformat(),
            raw=study,
        ),
    )


def openfda_records(
    result: dict[str, Any],
    *,
    as_of: date,
    ingest_date: date | None = None,
    snapshot_id: str | None = None,
) -> list[SourceRecord]:
    """openFDA drugsfda application → reg_event на каждое одобренное дополнение.

    ActionDate — ISO (в источнике YYYYMMDD); MoleculeCode — действующее вещество.
    """
    application = str(result.get("application_number") or "").strip()
    if not application:
        raise AdapterError("openFDA: нет application_number")
    sponsor = str(result.get("sponsor_name") or "")
    products = result.get("products") or []
    active = ""
    for product in products:
        ingredients = product.get("active_ingredients") or []
        if ingredients:
            active = str(ingredients[0].get("name") or "")
            break
    ingest = ingest_date or as_of
    out: list[SourceRecord] = []
    for submission in result.get("submissions") or []:
        # openFDA отдаёт КОДЫ: AP (одобрено), TA, WD, …; слова — на случай API-обёрток
        status = str(submission.get("submission_status") or "").strip().lower()
        if status not in ("ap", "approved", "approved_labeling"):
            continue
        action_date = parse_date(submission.get("submission_status_date"))
        if action_date is None:
            continue
        payload = {
            "Action": "Approval" if status in ("ap", "approved") else "Approval labeling",
            "ActionDate": action_date.isoformat(),
            "Indication": (submission.get("indications_for_use") or [""])[0]
            if isinstance(submission.get("indications_for_use"), list)
            else "",
            "Pathway": str(submission.get("submission_class_code_description") or ""),
            "MoleculeCode": active,
            "BLANumber": application,
            "SubmissionNumber": submission.get("submission_number"),
            "Sponsor": sponsor,
        }
        number = submission.get("submission_number", 0)
        out.append(
            SourceRecord(
                record_id=f"fda:{application}:{number}",
                source_id="fda",
                kind="reg_event",
                payload=payload,
                provenance=provenance(
                    source_id="fda",
                    record_locator=f"{application}:{number}",
                    source_url="https://www.accessdata.fda.gov/scripts/cder/daf/",
                    event_date=action_date,
                    publication_date=action_date,
                    ingest_date=ingest,
                    snapshot_id=snapshot_id or as_of.isoformat(),
                    raw=result,
                ),
            )
        )
    return out


def publication_record(
    result: dict[str, Any],
    *,
    trial_id: str,
    as_of: date,
    ingest_date: date | None = None,
    snapshot_id: str | None = None,
) -> SourceRecord:
    """Europe PMC result → publication-запись, привязанная к trial_id (NCT/ChiCTR/…)."""
    pmid = str(result.get("pmid") or result.get("id") or "").strip()
    if not pmid or not trial_id:
        raise AdapterError("publication: нет pmid/id или trial_id")
    published = parse_date(result.get("firstPublicationDate"))
    payload = {
        "TrialId": trial_id,
        "Title": str(result.get("title") or ""),
        "ResultsPosted": published.isoformat() if published else "",
    }
    return SourceRecord(
        record_id=f"publications:{pmid}",
        source_id="publications",
        kind="publication",
        payload=payload,
        provenance=provenance(
            source_id="publications",
            record_locator=f"PMID:{pmid}",
            source_url=f"https://europepmc.org/article/MED/{pmid}",
            event_date=published,
            publication_date=published,
            ingest_date=ingest_date or as_of,
            snapshot_id=snapshot_id or as_of.isoformat(),
            raw=result,
        ),
    )
