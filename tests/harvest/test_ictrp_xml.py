"""ICTRP XML: креды, парсинг, отсутствие кредов — unavailable (MockTransport)."""

from __future__ import annotations

import asyncio
import random
from datetime import date
from pathlib import Path

import httpx
from harvest.fetch import FetchClient
from harvest.ictrp_xml import collect_ictrp_xml, parse_ictrp_xml
from harvest.report import HarvestReport
from harvest.store import RawStore

XML = b"""<NewDataSet><Table><MainID>JPRN-jRCT1</MainID><PublicTitle>T</PublicTitle>
<LastRefreshed>29 June 2026</LastRefreshed><SecondaryID>NCT00000001</SecondaryID></Table></NewDataSet>"""
XML_PII = b"""<NewDataSet><Table><MainID>JPRN-jRCT1</MainID><PublicTitle>T</PublicTitle>
<LastRefreshed>29 June 2026</LastRefreshed><Contact>\xd0\x98\xd0\xb2\xd0\xb0\xd0\xbd</Contact>
<Phone>+7 999</Phone><Email>a@b.c</Email></Table></NewDataSet>"""


def test_parse_xml_payload() -> None:
    rows = parse_ictrp_xml(XML)
    assert rows[0]["TrialID"] == "JPRN-jRCT1"
    assert rows[0]["SecondaryIds"] == ["NCT00000001"]


def test_missing_credentials_is_unavailable(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("ICTRP_USERNAME", raising=False)
    monkeypatch.delenv("ICTRP_PASSWORD", raising=False)
    report = HarvestReport()
    records = asyncio.run(
        collect_ictrp_xml(
            FetchClient(store=RawStore(tmp_path / "raw"), rate_per_sec=0),
            trial_ids=["JPRN-jRCT1"],
            as_of=date(2026, 12, 3),
            report=report,
        )
    )
    assert records == [] and report.source("ictrp").status == "unavailable"


def test_credentials_and_mock_transport(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("ICTRP_USERNAME", "u")
    monkeypatch.setenv("ICTRP_PASSWORD", "p")
    monkeypatch.setenv("ICTRP_XML_URL", "https://example.org/trial")
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.content.decode())
        return httpx.Response(200, content=XML)

    async def _no_sleep(_seconds: float) -> None:
        return None

    client = FetchClient(
        store=RawStore(tmp_path / "raw"),
        client_factory=lambda _proxy: httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        rate_per_sec=0,
        backoff_base=0,
        rng=random.Random(1),
        sleeper=_no_sleep,
    )
    records = asyncio.run(
        collect_ictrp_xml(client, trial_ids=["JPRN-jRCT1"], as_of=date(2026, 12, 3), report=HarvestReport())
    )
    assert records[0].record_id == "ictrp:JPRN-jRCT1"
    assert seen and "<username>u</username>" in seen[0] and "<password>p</password>" in seen[0]
    assert "u:p" not in str(seen[0]) or "<username>" in seen[0]


def test_contacts_are_not_whitelisted_into_payload() -> None:
    """PII контактов не попадает в payload: поля не входят в белый список."""
    rows = parse_ictrp_xml(XML_PII)
    text = str(rows[0])
    assert "Иван" not in text and "+7 999" not in text and "a@b.c" not in text
