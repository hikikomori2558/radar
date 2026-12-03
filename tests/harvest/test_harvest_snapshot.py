"""Сбор среза CT.gov (MockTransport): пагинация, дедуп, PIT, манифест, отчёт."""

from __future__ import annotations

import asyncio
import json
from datetime import date, datetime
from pathlib import Path
from typing import Any

import httpx
from contracts.base import FieldStatus
from radar.ingest.loader import load_snapshot, load_snapshot_mapped
from scripts.harvest_snapshot import harvest

AS_OF = date(2026, 10, 31)
NOW = datetime.fromisoformat("2026-12-03T00:00:00+00:00")
TERMS = ["saruparib", "ivonescimab"]


def _study(nct: str, last_update: str = "2026-10-20") -> dict[str, Any]:
    return {
        "protocolSection": {
            "identificationModule": {
                "nctId": nct,
                "briefTitle": f"Study {nct} in mCRPC",
                "secondaryIdInfos": [
                    {"id": "jRCT2031220456", "type": "REGISTRY", "domain": "jRCT"},
                ],
            },
            "statusModule": {
                "overallStatus": "RECRUITING",
                "lastUpdatePostDateStruct": {"date": last_update},
                "startDateStruct": {"date": "2025-01-15"},
            },
            "designModule": {"phases": ["PHASE1", "PHASE2"], "enrollmentInfo": {"count": 120}},
            "armsInterventionsModule": {"interventions": [{"name": "Saruparib"}]},
            "conditionsModule": {"conditions": ["Metastatic Castration-Resistant Prostate Cancer"]},
        }
    }


def _handler(request: httpx.Request) -> httpx.Response:
    params = dict(request.url.params)
    term = params["query.term"]
    token = params.get("pageToken")
    assert "SecondaryIdType" in params["fields"] and "Phases" not in params["fields"]
    if term == "saruparib" and token is None:
        return httpx.Response(200, json={"studies": [_study("NCT0001"), _study("NCT0002")], "nextPageToken": "p2"})
    if term == "saruparib" and token == "p2":
        return httpx.Response(200, json={"studies": [_study("NCT0002"), _study("NCT0003")]})
    if term == "ivonescimab":
        return httpx.Response(200, json={"studies": [_study("NCT0004", last_update="2026-11-05")]})
    return httpx.Response(200, json={"studies": []})


def test_harvest_builds_pit_snapshot(tmp_path: Path) -> None:
    target, report = asyncio.run(
        harvest(
            as_of=AS_OF,
            terms=TERMS,
            out_root=tmp_path / "snapshots",
            raw_root=tmp_path / "raw",
            pages=3,
            backfilled=True,
            now=NOW,
            transport=httpx.MockTransport(_handler),
        )
    )
    assert target == tmp_path / "snapshots" / "2026-10-31"
    snapshot = load_snapshot(target)
    assert snapshot.manifest.as_of_date == AS_OF
    assert snapshot.manifest.backfilled is True
    assert len(snapshot.records) == 4
    ctgov = next(item for item in snapshot.manifest.sources if item.source_id == "ctgov")
    assert ctgov.status.value == "ok" and ctgov.record_count == 4
    jrct = next(item for item in snapshot.manifest.sources if item.source_id == "jrct")
    assert jrct.status.value == "unavailable"
    assert not (target / "jrct" / "records.jsonl").exists()

    mapped = load_snapshot_mapped(target)
    assert "ctgov:NCT0001" in mapped.mapped
    assert mapped.dropped_future == ["ctgov:NCT0004"]  # lastUpdate после as_of — PIT
    prov = mapped.mapped["ctgov:NCT0001"]["provenance"]
    assert prov["snapshot_id"] == "2026-10-31"
    assert prov["publication_date"] == "2026-10-20"

    report_payload = json.loads((target / "harvest-report.json").read_text(encoding="utf-8"))
    assert report_payload["meta"]["studies"] == 4
    ctgov_report = next(item for item in report_payload["sources"] if item["source"] == "ctgov")
    assert ctgov_report["pages"] == 3
    assert report.meta["per_term"] == {"ivonescimab": 1, "saruparib": 3}


def test_mapped_fields_reach_normalizer(tmp_path: Path) -> None:
    target, _report = asyncio.run(
        harvest(
            as_of=AS_OF,
            terms=["saruparib"],
            out_root=tmp_path / "snapshots",
            raw_root=tmp_path / "raw",
            pages=1,
            backfilled=True,
            now=NOW,
            transport=httpx.MockTransport(_handler),
        )
    )
    mapped = load_snapshot_mapped(target).mapped
    payload = mapped["ctgov:NCT0001"]
    assert payload["registry_code"] == "NCT0001"
    assert payload["secondary_ids"] == ["jRCT2031220456"]
    assert payload["phase"] == ["PHASE1", "PHASE2"]
    assert payload["interventions"]  # программы строятся из интервенций
    assert FieldStatus  # контракт доступен (smoke)
