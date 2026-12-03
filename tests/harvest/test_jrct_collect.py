"""Коллектор jRCT по ID на фейковой странице: HTML→RawStore, запись, отчёт."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Any

from harvest.jrct import collect_jrct
from harvest.report import HarvestReport
from harvest.store import RawStore

ROWS = {
    "Last modified on": "Oct. 29, 2026",
    "Trial ID": "jRCTs071260085",
    "Scientific Title": "Trial",
    "Public Title": "Trial",
    "Recruitment status": "Recruiting",
    "Target sample size": "72",
    "Health Condition(s) or Problem(s) Studied": "COVID-19",
    "Source of Monetary Support / Secondary Sponsor": "Sponsor",
    "Actual date of first enrollment": "Oct. 26, 2026",
}


class _Page:
    def __init__(self) -> None:
        self.goto_calls: list[str] = []

    def goto(self, url: str, **_kwargs: Any) -> None:
        self.goto_calls.append(url)

    def wait_for_timeout(self, _ms: int) -> None:
        return None

    def content(self) -> str:
        return "<html>card</html>"

    def evaluate(self, _script: str) -> dict[str, Any]:
        return {"rows": ROWS, "inclusion": "1 Adults", "exclusion": "1 None", "intervention": "Drug"}


class _Runner:
    def __init__(self, page: _Page, *, available: bool = True) -> None:
        self._page = page
        self.available = available

    @contextmanager
    def page(self):
        yield self._page


def test_collect_card_by_id(tmp_path: Path) -> None:
    page = _Page()
    store = RawStore(tmp_path / "raw")
    report = HarvestReport()
    records = collect_jrct(
        _Runner(page),
        jrct_ids=["jRCTs071260085"],
        as_of=date(2026, 12, 3),
        store=store,
        report=report,
    )
    assert [record.record_id for record in records] == ["jrct:jRCTs071260085"]
    assert page.goto_calls == ["https://jrct.mhlw.go.jp/en-latest-detail/jRCTs071260085"]
    assert report.source("jrct").records == 1
    assert store.put("jrct", b"<html>card</html>", ext="html")  # сырьё сохранено


def test_unavailable_browser_is_honest(tmp_path: Path) -> None:
    report = HarvestReport()
    records = collect_jrct(
        _Runner(_Page(), available=False),
        jrct_ids=["jRCT1"],
        as_of=date(2026, 12, 3),
        store=RawStore(tmp_path / "raw"),
        report=report,
    )
    assert records == []
    assert report.source("jrct").status == "unavailable"
