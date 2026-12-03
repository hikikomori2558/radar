"""NMPA-коллектор: signed API через страницу; 412 → честный waf_blocked/unavailable."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Any

from harvest.nmpa import collect_nmpa
from harvest.report import HarvestReport
from harvest.store import RawStore


class _Response:
    def __init__(self, status: int) -> None:
        self.status = status


class _Page:
    def __init__(self, status: int = 200, ready: bool = True) -> None:
        self._status = status
        self._ready = ready

    def goto(self, url: str, **_kwargs: Any) -> _Response:
        return _Response(self._status)

    def wait_for_timeout(self, _ms: int) -> None:
        return None

    def evaluate(self, script: str, arg: Any = None) -> Any:
        if "pajax !== 'undefined'" in script:
            return self._ready
        if "queryList" in script:
            return {"code": 200, "data": {"list": [{"f0": "A1", "f1": "Drug", "f4": "DETAIL1"}], "total": 1}}
        if "queryDetail" in script:
            return {"code": 200, "data": {"f0": "国药准字H1", "f1": "Drug", "f6": "MAH", "f9": "2025-02-27"}}
        return None


class _Runner:
    def __init__(self, page: _Page) -> None:
        self._page = page
        self.available = True

    @contextmanager
    def page(self):
        yield self._page


def test_collect_signed_api_record(tmp_path: Path) -> None:
    report = HarvestReport()
    records = collect_nmpa(
        _Runner(_Page()),
        terms=["Drug"],
        pages=1,
        as_of=date(2026, 12, 3),
        store=RawStore(tmp_path / "raw"),
        report=report,
        max_records=1,
    )
    assert [record.record_id for record in records] == ["nmpa:国药准字H1"]
    assert records[0].payload["Indication"] == ""
    assert report.source("nmpa").records == 1


def test_412_is_honest_unavailable(tmp_path: Path) -> None:
    report = HarvestReport()
    records = collect_nmpa(
        _Runner(_Page(status=412, ready=False)),
        terms=["Drug"],
        pages=1,
        as_of=date(2026, 12, 3),
        store=RawStore(tmp_path / "raw"),
        report=report,
    )
    assert records == []
    source = report.source("nmpa")
    assert source.status == "unavailable" and "waf_blocked" in source.error
