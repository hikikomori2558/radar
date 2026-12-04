"""Сбор карточек ChiCTR: поиск (серверный GET) → detail → XML (Camoufox-сессия).

Почему XML: стабильнее HTML и не содержит контактов (PII). WAF ChiCTR снимается
Camoufox (JS-челлендж ставит cookie и перезагружает — нужна пауза после goto).
Всё сырьё — в RawStore; запись строится парсером ``radar.ingest.parsers.chictr``.
"""

from __future__ import annotations

from datetime import date
from typing import Any
from urllib.parse import quote

from contracts.snapshot import SourceRecord
from radar.ingest.parsers.chictr import chictr_record, parse_search_links, xml_url_from_detail

from harvest.browser import BrowserError, CamoufoxRunner
from harvest.report import HarvestReport
from harvest.store import RawStore

BASE = "https://www.chictr.org.cn"
SETTLE_STEP_MS = 2000
SETTLE_TIMEOUT_MS = 36000


def search_url(term: str, page: int = 1) -> str:
    """URL серверного поиска ChiCTR (форма searchproj.js → GET-параметры)."""
    return f"{BASE}/searchproj.html?page={page}&title={quote(term)}&btngo=btn"


def _is_challenge(html: str) -> bool:
    """JS-WAF ChiCTR: короткий челлендж (arg1/setCookie) или блок-страница."""
    return "arg1=" in html or "setCookie" in html or "block_image" in html or "<title>405</title>" in html


def _settle(page: Any, predicate: Any) -> str:
    """Ждать снятия JS-WAF до появления нужного контента (у ChiCTR ~15–18 с)."""
    waited = 0
    html = str(page.content())
    while waited < SETTLE_TIMEOUT_MS:
        if not _is_challenge(html) and predicate(html):
            return html
        page.wait_for_timeout(SETTLE_STEP_MS)
        waited += SETTLE_STEP_MS
        html = str(page.content())
    return html


def collect_chictr(
    runner: CamoufoxRunner,
    *,
    terms: list[str],
    pages: int,
    as_of: date,
    store: RawStore,
    report: HarvestReport,
    ingest_date: date | None = None,
    max_records: int = 100,
) -> list[SourceRecord]:
    """Собрать до max_records карточек (дедуп по ссылке); сбои — честно в отчёт."""
    records: list[SourceRecord] = []
    seen: set[str] = set()
    source = report.source("chictr")
    if not runner.available:
        source.status = "unavailable"
        source.error = "camoufox не установлен (docker/harvest или uv sync --extra harvest)"
        return records
    try:
        with runner.page() as page:
            for term in sorted(terms):
                for number in range(1, pages + 1):
                    if len(records) >= max_records:
                        return records
                    page.goto(search_url(term, number), wait_until="domcontentloaded", timeout=60000)
                    html = _settle(page, lambda text: bool(parse_search_links(text)))
                    links = parse_search_links(html)
                    for link in links:
                        if len(records) >= max_records:
                            return records
                        if link in seen:
                            continue
                        page.goto(link, wait_until="domcontentloaded", timeout=60000)
                        detail = _settle(page, lambda text: xml_url_from_detail(text) is not None)
                        xml_url = xml_url_from_detail(detail)
                        if xml_url is None:
                            continue
                        response: Any = page.context.request.get(xml_url)
                        if response.status != 200:
                            source.observe(errors=1)
                            continue
                        xml: bytes = response.body()
                        store.put("chictr", xml, ext="xml")
                        records.append(chictr_record(xml, source_url=link, as_of=as_of, ingest_date=ingest_date))
                        seen.add(link)
                        source.observe(pages=1, records=1)
    except BrowserError as exc:
        source.status = "partial" if records else "unavailable"
        source.error = f"{exc.kind}: {exc}"
    if not records and source.status == "ok":
        source.status = "unavailable"
        source.error = "0 записей: поиск/термины не дали карточек"
    return records
