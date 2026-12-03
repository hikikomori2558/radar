"""ChiCTR-коллектор на фейковой браузерной сессии: поиск → карточка → XML (без сети)."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Any

from harvest.chictr import collect_chictr, search_url
from harvest.report import HarvestReport
from harvest.store import RawStore

XML = b"""<trials><trial><main><trial_id>ChiCTR2600000002</trial_id>
<date_registration>2026-11-01</date_registration><primary_sponsor>Test</primary_sponsor>
<public_title>Prostate trial</public_title><recruitment_status>Recruiting</recruitment_status>
<phase>Phase 1</phase><hc_freetext>Prostate cancer</hc_freetext>
<i_freetext>Drug Y</i_freetext><target_size>group:5;</target_size></main></trial></trials>"""

SEARCH_HTML = '<a href="showproj.html?proj=1">card</a>'
DETAIL_HTML = '<a href="./bin/chictr/DownloadXml?path=token">下载XML文档</a>'


class _Response:
    status = 200

    def body(self) -> bytes:
        return XML


class _Request:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def get(self, url: str) -> _Response:
        self.calls.append(url)
        return _Response()


class _Context:
    def __init__(self) -> None:
        self.request = _Request()


class _Page:
    def __init__(self, contents: list[str], context: _Context) -> None:
        self._contents = iter(contents)
        self.context = context
        self.goto_calls: list[str] = []

    def goto(self, url: str, **_kwargs: Any) -> None:
        self.goto_calls.append(url)

    def content(self) -> str:
        return next(self._contents)

    def wait_for_timeout(self, _ms: int) -> None:
        return None


class _Runner:
    def __init__(self, page: _Page, *, available: bool = True) -> None:
        self._page = page
        self.available = available

    @contextmanager
    def page(self):
        yield self._page


def test_collect_fetches_search_then_card_xml(tmp_path: Path) -> None:
    context = _Context()
    page = _Page([SEARCH_HTML, DETAIL_HTML], context)
    store = RawStore(tmp_path / "raw")
    report = HarvestReport()
    records = collect_chictr(
        _Runner(page),
        terms=["prostate"],
        pages=1,
        as_of=date(2026, 12, 3),
        store=store,
        report=report,
    )
    assert [record.record_id for record in records] == ["chictr:ChiCTR2600000002"]
    assert records[0].payload["Title"] == "Prostate trial"
    assert context.request.calls == ["https://www.chictr.org.cn/bin/chictr/DownloadXml?path=token"]
    assert store.put("chictr", XML, ext="xml")  # сырьё сохранено в RawStore
    assert report.source("chictr").records == 1


def test_unavailable_browser_is_honest(tmp_path: Path) -> None:
    report = HarvestReport()
    records = collect_chictr(
        _Runner(_Page([], _Context()), available=False),
        terms=["prostate"],
        pages=1,
        as_of=date(2026, 12, 3),
        store=RawStore(tmp_path / "raw"),
        report=report,
    )
    assert records == []
    assert report.source("chictr").status == "unavailable"


def test_search_url_encodes_term() -> None:
    assert search_url("prostate cancer", 2) == (
        "https://www.chictr.org.cn/searchproj.html?page=2&title=prostate%20cancer&btngo=btn"
    )
