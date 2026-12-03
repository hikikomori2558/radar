"""Сбор CDE: поиск и карточки через Camoufox (WAF 瑞数, server-rendered HTML).

Список: table.searchTable, регистрационный номер в ячейке. Карточка:
searchlistdetail.dhtml?keywords=CTR…, пары th/td. Контакты не извлекаются.
"""

from __future__ import annotations

from datetime import date
from typing import Any
from urllib.parse import quote

from contracts.snapshot import SourceRecord
from radar.ingest.parsers.cde import cde_record

from harvest.browser import BrowserError, CamoufoxRunner
from harvest.report import HarvestReport
from harvest.store import RawStore

BASE = "https://www.chinadrugtrials.org.cn"
SETTLE_STEP_MS = 3000
SETTLE_TIMEOUT_MS = 45000

LIST_JS = """() => [...document.querySelectorAll('table.searchTable tr')]
  .map(tr => [...tr.querySelectorAll('td')].map(td => td.innerText.trim()))
  .filter(cells => cells.length >= 2)"""

DETAIL_JS = """() => {
  const out = {};
  document.querySelectorAll('tr').forEach(tr => {
    const ths = [...tr.querySelectorAll('th')];
    const tds = [...tr.querySelectorAll('td')];
    ths.forEach((th, index) => {
      const td = tds[index];
      if (!td) return;
      const key = th.innerText.trim();
      if (key && !(key in out)) out[key] = td.innerText.trim();
    });
  });
  return out;
}"""


def search_url(term: str, page: int = 1) -> str:
    return f"{BASE}/clinicaltrials.searchlist.dhtml?keywords={quote(term)}&secondLevel=1&currentpage={page}"


def detail_url(ctr_id: str) -> str:
    return f"{BASE}/clinicaltrials.searchlistdetail.dhtml?keywords={quote(ctr_id)}"


def _settle(page: Any, predicate: Any) -> str:
    waited = 0
    html = str(page.content())
    while waited < SETTLE_TIMEOUT_MS:
        if not _is_challenge(html) and predicate(html):
            return html
        page.wait_for_timeout(SETTLE_STEP_MS)
        waited += SETTLE_STEP_MS
        html = str(page.content())
    return html


def _is_challenge(html: str) -> bool:
    return "FSSBBIl" in html or "setCookie" in html


def collect_cde(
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
    """Поиск по терминам → карточки CTR; дедуп по CTR; сбои — в отчёт."""
    records: list[SourceRecord] = []
    seen: set[str] = set()
    source = report.source("cde")
    if not runner.available:
        source.status = "unavailable"
        source.error = "camoufox не установлен"
        return records
    try:
        with runner.page() as page:
            for term in sorted(terms):
                for number in range(1, pages + 1):
                    if len(records) >= max_records:
                        return records
                    page.goto(search_url(term, number), wait_until="domcontentloaded", timeout=60000)
                    html = _settle(page, lambda text: "searchTable" in text)
                    if _is_challenge(html) or "searchTable" not in html:
                        source.status = "partial" if records else "unavailable"
                        source.error = f"{term}: WAF/поиск не отдал searchTable"
                        continue
                    rows: Any = page.evaluate(LIST_JS)
                    ctr_ids = [str(row[1]) for row in rows if len(row) > 1 and str(row[1]).startswith("CTR")]
                    for ctr_id in ctr_ids:
                        if len(records) >= max_records:
                            return records
                        if ctr_id in seen:
                            continue
                        url = detail_url(ctr_id)
                        page.goto(url, wait_until="domcontentloaded", timeout=60000)
                        html = _settle(page, lambda text: "登记号" in text)
                        if _is_challenge(html):
                            source.observe(errors=1)
                            source.error = f"{ctr_id}: WAF challenge"
                            continue
                        fields: Any = page.evaluate(DETAIL_JS)
                        store.put("cde", html.encode("utf-8"), ext="html")
                        try:
                            record = cde_record(
                                {str(k): str(v) for k, v in fields.items()},
                                source_url=url,
                                as_of=as_of,
                                ingest_date=ingest_date,
                                raw=html.encode("utf-8"),
                            )
                        except Exception as exc:
                            source.observe(errors=1)
                            source.error = f"{ctr_id}: {exc}"
                            continue
                        records.append(record)
                        seen.add(ctr_id)
                        source.observe(pages=1, records=1)
    except BrowserError as exc:
        source.status = "partial" if records else "unavailable"
        source.error = f"{exc.kind}: {exc}"
    if not records and source.status == "ok":
        source.status = "unavailable"
        source.error = "0 записей: WAF/термины не дали результатов"
    return records
