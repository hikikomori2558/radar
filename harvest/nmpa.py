"""Сбор NMPA через Camoufox: сайт подписывает API сам (pajax.hasTokenGet).

С хоста без CN-прокси сайт отдаёт 412/пустой документ даже браузеру — это
честный waf_blocked (unavailable), а не повод обходить. С RADAR_PROXY_CN
коллектор вызывает queryList/queryDetail из контекста страницы.
"""

from __future__ import annotations

import json
from datetime import date
from typing import Any
from urllib.parse import quote

from contracts.snapshot import SourceRecord
from radar.ingest.parsers.nmpa import nmpa_record

from harvest.browser import BrowserError, CamoufoxRunner
from harvest.report import HarvestReport
from harvest.store import RawStore

HOME = "https://datasearch.nmpa.gov.cn/datasearch/home-index.html"
DOMESTIC = "ff80808183cad75001840881f848179f"
IMPORTED = "ff80808183cad7500184088665711800"
READY_JS = "() => typeof pajax !== 'undefined' && typeof api !== 'undefined'"

LIST_JS = """async ({itemId, term, page}) => pajax.hasTokenGet(api.queryList, {
  itemId, isSenior: 'N', searchValue: term, pageNum: page, pageSize: 20})"""
DETAIL_JS = """async ({itemId, id}) => pajax.hasTokenGet(api.queryDetail, {itemId, id})"""

DOMESTIC_MAP = {
    "approval_number": "f0",
    "product_name": "f1",
    "mah": "f6",
    "action_date": "f9",
    "category": "f11",
    "original": "f12",
    "national_code": "f13",
}
IMPORTED_MAP = {
    "approval_number": "f0",
    "product_name": "f14",
    "mah": "f4",
    "action_date": "f27",
    "category": "f39",
    "original": "f1",
    "national_code": "f36",
}


def _map_row(row: dict[str, Any], mapping: dict[str, str]) -> dict[str, Any]:
    return {name: row.get(key, "") for name, key in mapping.items()}


def _ensure_ready(page: Any) -> None:
    """Открыть SPA и дождаться pajax; 412/пустой документ → BrowserError(waf_blocked)."""
    response = page.goto(HOME, wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(8000)
    status = response.status if response is not None else 0
    try:
        ready = bool(page.evaluate(READY_JS))
    except Exception:
        ready = False
    if status == 412 or not ready:
        raise BrowserError(
            f"NMPA WAF: HTTP {status}, pajax={ready} (нужен RADAR_PROXY_CN)",
            url=HOME,
            kind="waf_blocked",
        )


def _list_rows(page: Any, *, item_id: str, term: str, number: int, store: RawStore) -> list[dict[str, Any]]:
    listing: Any = page.evaluate(LIST_JS, {"itemId": item_id, "term": term, "page": number})
    store.put("nmpa", json.dumps(listing, ensure_ascii=False).encode(), ext="json")
    return list(((listing or {}).get("data") or {}).get("list") or [])


def _record_from_row(
    page: Any,
    row: dict[str, Any],
    *,
    item_id: str,
    mapping: dict[str, str],
    as_of: date,
    ingest_date: date | None,
) -> SourceRecord | None:
    """Строка списка → detail → SourceRecord; None — если нет detail id."""
    detail_id = str(row.get("f4") or "")
    if not detail_id:
        return None
    detail: Any = page.evaluate(DETAIL_JS, {"itemId": item_id, "id": detail_id})
    fields = _map_row((detail or {}).get("data") or {}, mapping)
    url = f"https://datasearch.nmpa.gov.cn/datasearch/search-info.html?nmpa={quote(detail_id)}"
    return nmpa_record(
        {**fields, "category": fields.get("category") or item_id},
        source_url=url,
        as_of=as_of,
        ingest_date=ingest_date,
        raw=json.dumps(detail, ensure_ascii=False).encode(),
    )


def collect_nmpa(
    runner: CamoufoxRunner,
    *,
    terms: list[str],
    pages: int,
    as_of: date,
    store: RawStore,
    report: HarvestReport,
    ingest_date: date | None = None,
    max_records: int = 50,
) -> list[SourceRecord]:
    """queryList → queryDetail (domestic+imported); 412/пустой документ → waf_blocked."""
    records: list[SourceRecord] = []
    seen: set[str] = set()
    source = report.source("nmpa")
    if not runner.available:
        source.status = "unavailable"
        source.error = "camoufox не установлен"
        return records
    try:
        with runner.page() as page:
            _ensure_ready(page)
            for term in sorted(terms):
                for item_id, mapping in ((DOMESTIC, DOMESTIC_MAP), (IMPORTED, IMPORTED_MAP)):
                    for number in range(1, pages + 1):
                        if len(records) >= max_records:
                            return records
                        rows = _list_rows(page, item_id=item_id, term=term, number=number, store=store)
                        if not rows:
                            break
                        for row in rows:
                            if len(records) >= max_records:
                                return records
                            try:
                                record = _record_from_row(
                                    page,
                                    row,
                                    item_id=item_id,
                                    mapping=mapping,
                                    as_of=as_of,
                                    ingest_date=ingest_date,
                                )
                            except Exception as exc:
                                source.observe(errors=1)
                                source.error = str(exc)
                                continue
                            if record is None or record.payload["NMPAId"] in seen:
                                continue
                            records.append(record)
                            seen.add(str(record.payload["NMPAId"]))
                            source.observe(pages=1, records=1)
    except BrowserError as exc:
        source.status = "partial" if records else "unavailable"
        source.error = f"{exc.kind}: {exc}"
    if not records and source.status == "ok":
        source.status = "unavailable"
        source.error = "0 записей: queryList/термины не дали результатов"
    return records
