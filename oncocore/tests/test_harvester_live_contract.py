"""Контракт живого харвестера: параметры API-запросов и честный source_health (без сети).

Регрессии, найденные при проверке 2026-12-02:
- CT.gov v2 отклоняет fields=Phases/Conditions/SecondaryIdInfos (400) → живой сбор падал;
- вмешательство в v2 лежит в поле `name`, а не `label` → пустая строка;
- openFDA на «нет совпадений» отвечает 404 NOT_FOUND — это live_ok, а не недоступность;
- openFDA-поиск шёл по несуществующему полю `submitdate` → всегда 404.
"""
import asyncio
import sys
from pathlib import Path

import httpx

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from backend import radar_harvester as h  # noqa: E402

FETCHED = "2026-12-02T00:00:00+00:00"


def _client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_ctgov_fields_and_intervention_name() -> None:
    """fields без невалидных имён; вмешательство берётся из `name` (v2-контракт)."""

    def handler(request: httpx.Request) -> httpx.Response:
        fields = dict(request.url.params).get("fields", "")
        bad = [f for f in ("Phases", "Conditions", "SecondaryIdInfos") if f in fields]
        if bad:
            return httpx.Response(400, json={"error": f"invalid field: {bad[0]}"})
        return httpx.Response(
            200,
            json={
                "studies": [
                    {
                        "protocolSection": {
                            "identificationModule": {"nctId": "NCT00000001", "briefTitle": "T"},
                            "statusModule": {
                                "overallStatus": "RECRUITING",
                                "lastUpdatePostDateStruct": {"date": "2026-01-01"},
                            },
                            "designModule": {"phases": ["PHASE1"], "enrollmentInfo": {"count": 10}},
                            "conditionsModule": {"conditions": ["Solid Tumor"]},
                            "armsInterventionsModule": {"interventions": [{"name": "Saruparib"}]},
                            "outcomesModule": {"primaryOutcomes": [{"measure": "ORR"}]},
                            "sponsorCollaboratorsModule": {"leadSponsor": {"name": "AZ"}},
                        }
                    }
                ]
            },
        )

    async def run() -> tuple[list[dict], list[dict]]:
        health = h.SourceHealth()
        async with _client(handler) as client:
            events = await h.harvest_ctgov(
                client, "2025-01-01", "2026-12-02", "saruparib", health, FETCHED
            )
        return events, health.as_list()

    events, health = asyncio.run(run())
    assert len(events) == 1
    assert events[0]["intervention_name"] == "Saruparib"
    assert health[0]["status"] == "live_ok"


def test_openfda_no_matches_is_live_ok() -> None:
    """404 NOT_FOUND — валидный пустой ответ openFDA, а не «источник недоступен»."""

    def handler(request: httpx.Request) -> httpx.Response:
        search = dict(request.url.params).get("search", "")
        assert "submissions.submission_status_date" in search  # поле существует
        return httpx.Response(
            404, json={"error": {"code": "NOT_FOUND", "message": "No matches found!"}}
        )

    async def run() -> tuple[list[dict], list[dict]]:
        health = h.SourceHealth()
        async with _client(handler) as client:
            events = await h.harvest_openfda(client, "2025-01-01", "2026-12-02", health, FETCHED)
        return events, health.as_list()

    events, health = asyncio.run(run())
    assert events == []
    assert health[0]["status"] == "live_ok"
