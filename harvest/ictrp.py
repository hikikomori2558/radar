"""ICTRP: поиск и карточки Trial2 через FetchClient (HTML, GET). Без браузера.

ICTRP — агрегатор WHO: запись получает registry_code = ICTRP TrialID, нативные
NCT/jRCT/ChiCTR — в secondary_ids. XML-сервис WHO требует креды (ICTRP_USERNAME/
ICTRP_PASSWORD) — не подменяем его анонимным HTML, пока кредов нет.
"""

from __future__ import annotations

import re
from datetime import date
from urllib.parse import quote

from contracts.snapshot import SourceRecord
from radar.ingest.adapters import AdapterError
from radar.ingest.parsers.ictrp import ictrp_record

from harvest.breaker import FetchError
from harvest.fetch import FetchClient
from harvest.report import HarvestReport

SEARCH = "https://trialsearch.who.int/Default.aspx?SearchTerm={}"
TRIAL = "https://trialsearch.who.int/Trial2.aspx?TrialID={}"
TRIAL_RE = re.compile(r"Trial2\.aspx\?TrialID=([A-Za-z0-9._%\-]+)", re.IGNORECASE)


async def collect_ictrp(
    client: FetchClient,
    *,
    terms: list[str],
    as_of: date,
    report: HarvestReport,
    ingest_date: date | None = None,
    max_records: int = 200,
) -> list[SourceRecord]:
    """Поиск по терминам → Trial2 → записи; дедуп по TrialID; сбои — в отчёт."""
    records: list[SourceRecord] = []
    seen: set[str] = set()
    source = report.source("ictrp")
    for term in sorted(terms):
        try:
            page = await client.get(SEARCH.format(quote(term)), source="ictrp", ext="html")
        except FetchError as exc:
            source.observe(errors=1)
            source.error = f"{term}: {exc}"
            continue
        trial_ids = list(dict.fromkeys(TRIAL_RE.findall(page.content.decode("utf-8", "ignore"))))
        for trial_id in trial_ids:
            if len(records) >= max_records:
                return records
            if trial_id in seen:
                continue
            detail_url = TRIAL.format(quote(trial_id))
            try:
                detail = await client.get(detail_url, source="ictrp", ext="html")
                record = ictrp_record(
                    detail.content.decode("utf-8", "ignore"),
                    source_url=detail_url,
                    as_of=as_of,
                    ingest_date=ingest_date,
                )
            except (FetchError, AdapterError) as exc:
                source.observe(errors=1)
                source.error = f"{trial_id}: {exc}"
                continue
            records.append(record)
            seen.add(trial_id)
            source.observe(pages=1, records=1)
    if not records and source.errors:
        source.status = "unavailable"
    return records
