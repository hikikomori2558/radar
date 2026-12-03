"""CDE-коллектор на FakePage: список → карточка → запись, без сети."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Any

from harvest.cde import collect_cde
from harvest.report import HarvestReport
from harvest.store import RawStore

FIELDS = {
    "登记号": "CTR20263954",
    "试验状态": "进行中",
    "首次公示信息日期": "2026-10-23",
    "申请人名称": "Example Pharma",
    "适应症": "晚期实体瘤",
    "试验专业题目": "Title",
    "试验通俗题目": "Public",
    "试验分期": "I期",
    "目标入组人数": "国内: 140 ；",
    "药物名称": "GEN-725片",
}


class _Page:
    def __init__(self) -> None:
        self.goto_calls: list[str] = []
        self._detail = False

    def goto(self, url: str, **_kwargs: Any) -> None:
        self.goto_calls.append(url)
        self._detail = "searchlistdetail" in url

    def wait_for_timeout(self, _ms: int) -> None:
        return None

    def content(self) -> str:
        return "<html>登记号 searchTable</html>" if self._detail else "<html>searchTable</html>"

    def evaluate(self, script: str) -> Any:
        if "searchTable" in script:
            return [["1", "CTR20263954", "进行中", "GEN-725片", "实体瘤", "Public"]]
        return FIELDS


class _Runner:
    def __init__(self, page: _Page, *, available: bool = True) -> None:
        self._page = page
        self.available = available

    @contextmanager
    def page(self):
        yield self._page


def test_collect_search_then_card(tmp_path: Path) -> None:
    page = _Page()
    report = HarvestReport()
    records = collect_cde(
        _Runner(page),
        terms=["PD-1"],
        pages=1,
        as_of=date(2026, 12, 3),
        store=RawStore(tmp_path / "raw"),
        report=report,
    )
    assert [record.record_id for record in records] == ["cde:CTR20263954"]
    assert page.goto_calls[0].startswith("https://www.chinadrugtrials.org.cn/clinicaltrials.searchlist.dhtml?")
    assert "searchlistdetail.dhtml?keywords=CTR20263954" in page.goto_calls[1]
    assert report.source("cde").records == 1


def test_unavailable_browser_is_honest(tmp_path: Path) -> None:
    report = HarvestReport()
    records = collect_cde(
        _Runner(_Page(), available=False),
        terms=["PD-1"],
        pages=1,
        as_of=date(2026, 12, 3),
        store=RawStore(tmp_path / "raw"),
        report=report,
    )
    assert records == [] and report.source("cde").status == "unavailable"


def test_zero_rows_is_unavailable_not_ok(tmp_path: Path) -> None:
    class _EmptyPage(_Page):
        def evaluate(self, script: str) -> Any:
            return [] if "searchTable" in script else {}

    report = HarvestReport()
    records = collect_cde(
        _Runner(_EmptyPage()),
        terms=["PD-1"],
        pages=1,
        as_of=date(2026, 12, 3),
        store=RawStore(tmp_path / "raw"),
        report=report,
    )
    assert records == []
    assert report.source("cde").status == "unavailable"
    assert "0 записей" in (report.source("cde").error or "")
