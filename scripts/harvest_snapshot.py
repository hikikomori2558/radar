"""Живой сбор среза CT.gov v2 → data/snapshots/<as_of>/ (сеть ТОЛЬКО в этом скрипте).

Инварианты: пагинация nextPageToken; поля включают SecondaryId+Type+Domain
(кросс-реестровые связи); дедуп по NCT; провенанс — три даты раздельно;
источник недоступен/не собирался — `unavailable` в манифесте без файла;
повторный разбор — из RawStore (conditional GET), детерминизм среза.

Запуск:
    uv run python scripts/harvest_snapshot.py --as-of 2026-10-31 --backfilled \
        --terms saruparib,ivonescimab --out data/snapshots --pages 3
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from contracts.snapshot import SnapshotManifest, SnapshotSource, SourceStatus  # noqa: E402
from harvest.breaker import FetchError  # noqa: E402
from harvest.browser import CamoufoxRunner  # noqa: E402
from harvest.chictr import collect_chictr  # noqa: E402
from harvest.fetch import FetchClient  # noqa: E402
from harvest.proxy import ProxyPool  # noqa: E402
from harvest.report import HarvestReport  # noqa: E402
from harvest.store import RawStore  # noqa: E402
from radar.ingest.adapters import ctgov_record  # noqa: E402
from radar.ingest.loader import write_snapshot  # noqa: E402

CTGOV = "https://clinicaltrials.gov/api/v2/studies"
# Проверенный контракт полей v2 (Phases/Conditions — неверные имена → HTTP 400)
FIELDS = (
    "NCTId|BriefTitle|OverallStatus|Phase|EnrollmentCount|Condition|InterventionName|"
    "LeadSponsorName|PrimaryOutcomeMeasure|LastUpdatePostDate|PrimaryCompletionDate|"
    "CompletionDate|StartDate|SecondaryId|SecondaryIdType|SecondaryIdDomain"
)
UNAVAILABLE_SOURCES = ("jrct", "jprn", "cde", "nmpa", "purple_book", "pmda", "fda", "publications")
EMPTY_SHA = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


async def harvest_ctgov(
    client: FetchClient,
    *,
    as_of: date,
    terms: list[str],
    pages: int,
    report: HarvestReport,
    max_studies: int = 5000,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Скачать studies по терминам с пагинацией; вернуть уникальные study + статистику."""
    studies: dict[str, dict[str, Any]] = {}
    per_term: dict[str, int] = {}
    errors: dict[str, str] = {}
    for term in sorted(terms):
        token: str | None = None
        got = 0
        for _ in range(pages):
            params: dict[str, str] = {
                "query.term": term,
                "filter.advanced": f"AREA[LastUpdatePostDate]RANGE[2020-01-01,{as_of.isoformat()}]",
                "pageSize": "100",
                "fields": FIELDS,
                "format": "json",
            }
            if token:
                params["pageToken"] = token
            url = f"{CTGOV}?{urlencode(params)}"
            try:
                response = await client.get(url, source="ctgov", ext="json")
            except FetchError as exc:
                errors[term] = f"{exc.kind}: {exc}"
                break
            payload = json.loads(response.content)
            for study in payload.get("studies") or []:
                nct = str(((study.get("protocolSection") or {}).get("identificationModule") or {}).get("nctId") or "")
                if nct and nct not in studies and len(studies) < max_studies:
                    studies[nct] = study
                    got += 1
            token = payload.get("nextPageToken")
            if not token:
                break
        per_term[term] = got
    report.source("ctgov").note = f"terms={len(terms)}; pages≤{pages}; studies={len(studies)}"
    if errors:
        report.source("ctgov").error = "; ".join(f"{term}: {message}" for term, message in sorted(errors.items()))
        if len(errors) == len(terms):
            report.source("ctgov").status = "unavailable"
    return [studies[nct] for nct in sorted(studies)], {"per_term": per_term, "errors": errors, "studies": len(studies)}


def build_manifest(
    *,
    as_of: date,
    created_at: datetime,
    backfilled: bool,
    terms: list[str],
    pages: int,
    synth: dict[str, Any],
    chictr_count: int = 0,
    chictr_note: str = "",
) -> SnapshotManifest:
    """Манифест среза: ctgov ok; chictr ok при записях (иначе unavailable с причиной)."""
    sources = [
        SnapshotSource(
            source_id="ctgov",
            coverage_from=None,
            coverage_to=as_of,
            status=SourceStatus.OK,
            record_count=0,
            file_sha256="0" * 64,
            how_obtained=f"ClinicalTrials.gov API v2, query.term ∈ {sorted(terms)}, "
            f"LastUpdatePostDate ≤ {as_of.isoformat()}, pages≤{pages}, "
            f"studies={synth['studies']}",
            tool_version="harvest_snapshot-0.1",
        )
    ]
    sources.append(
        SnapshotSource(
            source_id="chictr",
            coverage_from=None,
            coverage_to=as_of if chictr_count else None,
            status=SourceStatus.OK if chictr_count else SourceStatus.UNAVAILABLE,
            record_count=0,
            file_sha256="0" * 64 if chictr_count else EMPTY_SHA,
            how_obtained=chictr_note or f"ChiCTR XML cards: {chictr_count}",
            tool_version="harvest_snapshot-0.1",
        )
    )
    sources.extend(
        SnapshotSource(
            source_id=source_id,
            coverage_from=None,
            coverage_to=None,
            status=SourceStatus.UNAVAILABLE,
            record_count=0,
            file_sha256=EMPTY_SHA,
            how_obtained="not collected in this pass",
            tool_version="harvest_snapshot-0.1",
        )
        for source_id in UNAVAILABLE_SOURCES
    )
    return SnapshotManifest(
        snapshot_id=as_of.isoformat(),
        as_of_date=as_of,
        created_at=created_at,
        sources=sources,
        schema_version="2.0",
        synthetic=False,
        backfilled=backfilled,
    )


async def harvest(
    *,
    as_of: date,
    terms: list[str],
    out_root: Path,
    raw_root: Path,
    pages: int,
    backfilled: bool,
    now: datetime,
    proxies: ProxyPool | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    chictr: bool = False,
    chictr_pages: int = 1,
    chictr_max: int = 100,
) -> tuple[Path, HarvestReport]:
    """Собрать срез и записать его; вернуть (каталог среза, отчёт)."""
    store = RawStore(raw_root)
    report = HarvestReport()
    client = FetchClient(store=store, report=report, proxies=proxies, transport=transport)
    try:
        studies, synth = await harvest_ctgov(client, as_of=as_of, terms=terms, pages=pages, report=report)
    finally:
        await client.close()
    records = [ctgov_record(study, as_of=as_of, ingest_date=now.date()) for study in studies]
    report.source("ctgov").observe(records=len(records))
    chictr_records = []
    if chictr:
        runner = CamoufoxRunner(geo="CN", proxy=os.environ.get("RADAR_PROXY_CN") or None)
        chictr_records = await asyncio.to_thread(
            collect_chictr,
            runner,
            terms=terms,
            pages=chictr_pages,
            as_of=as_of,
            store=store,
            report=report,
            ingest_date=now.date(),
            max_records=chictr_max,
        )
        records.extend(chictr_records)
    manifest = build_manifest(
        as_of=as_of,
        created_at=now,
        backfilled=backfilled,
        terms=terms,
        pages=pages,
        synth=synth,
        chictr_count=len(chictr_records),
        chictr_note=report.source("chictr").error or f"ChiCTR XML cards: {len(chictr_records)}",
    )
    target = out_root / as_of.isoformat()
    write_snapshot(target, manifest, records)
    report.meta.update({"snapshot": target.as_posix(), "as_of": as_of.isoformat(), **synth})
    report.finish()
    report.write(target / "harvest-report.json")
    return target, report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Живой срез CT.gov v2 (сеть только здесь)")
    parser.add_argument("--as-of", required=True, help="дата среза (YYYY-MM-DD)")
    parser.add_argument("--terms", required=True, help="термины поиска через запятую")
    parser.add_argument("--out", default="data/snapshots")
    parser.add_argument("--raw-cache", default="data/external/raw")
    parser.add_argument("--pages", type=int, default=3, help="страниц на термин (pageSize=100)")
    parser.add_argument("--backfilled", action="store_true", help="исторический срез (as_of < сегодня)")
    parser.add_argument("--now", default=None, help="ISO время для детерминизма тестов")
    parser.add_argument("--chictr", action="store_true", help="добавить карточки ChiCTR (Camoufox)")
    parser.add_argument("--chictr-pages", type=int, default=1, help="страниц поиска на термин")
    parser.add_argument("--chictr-max", type=int, default=100, help="максимум карточек ChiCTR")
    args = parser.parse_args(argv)
    now = datetime.fromisoformat(args.now) if args.now else datetime.now(UTC).replace(microsecond=0)
    terms = [term.strip() for term in args.terms.split(",") if term.strip()]
    if not terms:
        print("--terms пуст", file=sys.stderr)
        return 2
    target, report = asyncio.run(
        harvest(
            as_of=date.fromisoformat(args.as_of),
            terms=terms,
            out_root=Path(args.out),
            raw_root=Path(args.raw_cache),
            pages=args.pages,
            backfilled=args.backfilled,
            now=now,
            chictr=args.chictr,
            chictr_pages=args.chictr_pages,
            chictr_max=args.chictr_max,
        )
    )
    print(f"срез: {target} | {report.summary()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
