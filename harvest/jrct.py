"""Сбор jRCT (MHLW) по явным ID: detail-страницы server-rendered, без WAF.

Поиск jRCT — POST-форма; для обнаружения ID используем ICTRP (A4b) или явный
список. Здесь — точечные карточки: минимум запросов, честные статусы.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from contracts.snapshot import SourceRecord
from radar.ingest.parsers.jrct import jrct_record

from harvest.browser import BrowserError, CamoufoxRunner
from harvest.report import HarvestReport
from harvest.store import RawStore

BASE = "https://jrct.mhlw.go.jp"

EXTRACT_JS = """() => {
  const rows = {};
  document.querySelectorAll('tr').forEach(tr => {
    const label = tr.querySelector('th label');
    const cell = tr.querySelector('td');
    if (label && cell) { const k = label.innerText.trim(); if (!(k in rows)) rows[k] = cell.innerText.trim(); }
  });
  const section = (text) => {
    const nodes = [...document.querySelectorAll('h3,h4,h5,h6,label,div')];
    const node = nodes.find(n => n.children.length === 0 && n.innerText.trim() === text);
    return node ? (node.closest('section') || node.parentElement).innerText.trim() : '';
  };
  return {
    rows,
    inclusion: section('Inclusion Criteria'),
    exclusion: section('Exclusion Criteria'),
    intervention: section('Intervention(s)'),
  };
}"""


def detail_url(jrct_id: str) -> str:
    return f"{BASE}/en-latest-detail/{jrct_id}"


def discover_jrct_ids(records: list[SourceRecord]) -> list[str]:
    """JP discovery через ICTRP: JPRN-jRCT... → native jRCT... (детали — точечно)."""
    ids: set[str] = set()
    for record in records:
        trial_id = str(record.payload.get("TrialID") or "")
        if trial_id.startswith("JPRN-jRCT"):
            ids.add(trial_id[len("JPRN-") :])
        for secondary in record.payload.get("SecondaryIds") or []:
            value = str(secondary)
            if value.startswith("jRCT"):
                ids.add(value)
            elif value.startswith("JPRN-jRCT"):
                ids.add(value[len("JPRN-") :])
    return sorted(ids)


def collect_jrct(
    runner: CamoufoxRunner,
    *,
    jrct_ids: list[str],
    as_of: date,
    store: RawStore,
    report: HarvestReport,
    ingest_date: date | None = None,
    max_records: int = 50,
) -> list[SourceRecord]:
    """Скачать карточки по ID; сбой браузера/карточки — в отчёт, не в исключение."""
    records: list[SourceRecord] = []
    source = report.source("jrct")
    if not runner.available:
        source.status = "unavailable"
        source.error = "camoufox не установлен"
        return records
    try:
        with runner.page() as page:
            for jrct_id in sorted(dict.fromkeys(jrct_ids))[:max_records]:
                url = detail_url(jrct_id)
                page.goto(url, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(1000)
                html = str(page.content())
                data: Any = page.evaluate(EXTRACT_JS)
                fields = {
                    **{str(key): str(value) for key, value in (data.get("rows") or {}).items()},
                    "Inclusion Criteria": str(data.get("inclusion") or ""),
                    "Exclusion Criteria": str(data.get("exclusion") or ""),
                    "Intervention(s)": str(data.get("intervention") or ""),
                }
                store.put("jrct", html.encode("utf-8"), ext="html")
                try:
                    records.append(
                        jrct_record(
                            fields,
                            source_url=url,
                            as_of=as_of,
                            ingest_date=ingest_date,
                            raw=html.encode("utf-8"),
                        )
                    )
                except Exception as exc:
                    source.observe(errors=1)
                    source.error = f"{jrct_id}: {exc}"
                    continue
                source.observe(pages=1, records=1)
    except BrowserError as exc:
        source.status = "partial" if records else "unavailable"
        source.error = f"{exc.kind}: {exc}"
    return records
