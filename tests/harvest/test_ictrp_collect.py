"""Коллектор ICTRP на MockTransport: поиск → Trial2 → запись, дедуп, отчёт."""

from __future__ import annotations

import asyncio
import random
from pathlib import Path
from typing import Any

import httpx
from harvest.fetch import FetchClient
from harvest.ictrp import collect_ictrp
from harvest.report import HarvestReport
from harvest.store import RawStore

TRIAL_HTML = """<html><body>
<div>Last refreshed on:</div><div>29 June 2026</div>
<div>Main ID:</div><div>JPRN-jRCT2031250544</div>
<div>Primary sponsor:</div><div>Org</div>
<div>Public title:</div><div>Title</div>
<div>Target sample size:</div><div>13</div>
<div>Recruitment status:</div><div>Recruiting</div>
<div>Phase:</div><div>1-2</div>
<div>Secondary ID(s)</div><div>NCT07192614</div>
</body></html>"""

SEARCH_HTML = '<a href="Trial2.aspx?TrialID=JPRN-jRCT2031250544">record</a>'


async def _no_sleep(_seconds: float) -> None:
    return None


def test_collect_search_and_trial(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/Default.aspx"):
            return httpx.Response(200, content=SEARCH_HTML.encode(), headers={"content-type": "text/html"})
        return httpx.Response(200, content=TRIAL_HTML.encode(), headers={"content-type": "text/html"})

    client = FetchClient(
        store=RawStore(tmp_path / "raw"),
        client_factory=lambda _proxy: httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        rate_per_sec=0,
        backoff_base=0,
        rng=random.Random(1),
        sleeper=_no_sleep,
    )
    report = HarvestReport()
    records = asyncio.run(
        collect_ictrp(
            client,
            terms=["jRCT* cancer"],
            as_of=__import__("datetime").date(2026, 12, 3),
            report=report,
        )
    )
    assert [record.record_id for record in records] == ["ictrp:JPRN-jRCT2031250544"]
    assert records[0].payload["SecondaryIds"] == ["NCT07192614"]
    assert report.source("ictrp").records == 1


def test_mapping_loads_and_maps_keys() -> None:
    from radar.ingest.loader import load_mapping

    mapping: dict[str, Any] = load_mapping("ictrp")
    assert mapping["source"] == "ictrp"
    assert mapping["fields"]["secondary_ids"]["many"] is True
