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
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from contracts.snapshot import SnapshotManifest, SnapshotSource, SourceRecord, SourceStatus  # noqa: E402
from harvest.breaker import FetchError  # noqa: E402
from harvest.browser import CamoufoxRunner  # noqa: E402
from harvest.cde import collect_cde  # noqa: E402
from harvest.chictr import collect_chictr  # noqa: E402
from harvest.config import ConfigError, load_config  # noqa: E402
from harvest.fetch import FetchClient  # noqa: E402
from harvest.ictrp import collect_ictrp  # noqa: E402
from harvest.jrct import collect_jrct, discover_jrct_ids  # noqa: E402
from harvest.nmpa import collect_nmpa  # noqa: E402
from harvest.outcome import CollectorOutcome  # noqa: E402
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
CANONICAL_SOURCES = ("ctgov", "chictr", "cde", "nmpa", "jrct", "ictrp")
UNAVAILABLE_SOURCES = ("jprn", "purple_book", "pmda", "fda", "publications")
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
    outcomes: dict[str, CollectorOutcome],
) -> SnapshotManifest:
    """Манифест из outcomes: статус каждого источника — факт сбора, без дублей и OK-заглушек."""
    sources: list[SnapshotSource] = []
    for source_id in (*CANONICAL_SOURCES, *UNAVAILABLE_SOURCES):
        outcome = outcomes.get(source_id)
        if outcome is None:
            outcome = CollectorOutcome(source_id, SourceStatus.UNAVAILABLE, [], "not collected in this pass")
        sources.append(
            SnapshotSource(
                source_id=source_id,
                coverage_from=None,
                coverage_to=as_of if outcome.status is SourceStatus.OK else None,
                status=outcome.status,
                record_count=0,
                file_sha256="0" * 64 if outcome.status is not SourceStatus.UNAVAILABLE else EMPTY_SHA,
                how_obtained=outcome.note or f"records={outcome.count}",
                tool_version="harvest_snapshot-0.1",
            )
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


def _status_for(source: Any, records: list[Any]) -> SourceStatus:
    if not records or source.status == "unavailable":
        return SourceStatus.UNAVAILABLE
    if source.status == "partial" or source.error:
        return SourceStatus.PARTIAL
    return SourceStatus.OK


def _outcome(source_id: str, records: list[Any], report: HarvestReport) -> CollectorOutcome:
    source = report.source(source_id)
    return CollectorOutcome(
        source_id,
        _status_for(source, records),
        records,
        note=source.error or f"{source_id}: records={len(records)}",
    )


async def _run_browser(
    make_runner: Callable[[str], CamoufoxRunner],
    report: HarvestReport,
    source_id: str,
    geo: str,
    collector: Callable[..., list[Any]],
    /,
    **kwargs: Any,
) -> list[Any]:
    """Браузерный коллектор под защитой: сбой источника — `unavailable`, а не потеря среза.

    Camoufox/Playwright бросает что угодно (таймаут goto, обрыв страницы); в еженедельном
    автозапуске это не должно обрывать сбор — источник честно получает `unavailable` с причиной.
    Свои параметры — только позиционные: коллекторам тоже передается `report=` именованным.
    """

    try:
        return list(await asyncio.to_thread(collector, make_runner(geo), **kwargs))
    except Exception as exc:  # сторонний браузер: типы исключений не ограничены
        source = report.source(source_id)
        source.status = "unavailable"
        source.error = f"collector failed: {type(exc).__name__}: {exc}"[:300]
        source.observe(errors=1)
        print(f"[harvest] {source_id}: {source.error}", file=sys.stderr)
        return []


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
    chictr_terms: list[str] | None = None,
    cde: bool = False,
    cde_pages: int = 1,
    cde_max: int = 100,
    cde_terms: list[str] | None = None,
    nmpa: bool = False,
    nmpa_pages: int = 1,
    nmpa_max: int = 50,
    nmpa_terms: list[str] | None = None,
    jrct_ids: list[str] | None = None,
    jrct_terms: list[str] | None = None,
    jrct_max: int = 50,
    ictrp: bool = False,
    ictrp_terms: list[str] | None = None,
    ictrp_max: int = 200,
    runner_factory: Callable[[str], CamoufoxRunner] | None = None,
) -> tuple[Path, HarvestReport]:
    """Собрать срез и записать его; вернуть (каталог среза, отчёт)."""

    def make_runner(geo: str) -> CamoufoxRunner:
        if runner_factory is not None:
            return runner_factory(geo)
        return CamoufoxRunner(geo=geo, proxy=os.environ.get(f"RADAR_PROXY_{geo}") or None)

    store = RawStore(raw_root)
    report = HarvestReport()
    client = FetchClient(store=store, report=report, proxies=proxies, transport=transport)
    studies, synth = await harvest_ctgov(client, as_of=as_of, terms=terms, pages=pages, report=report)
    records = [ctgov_record(study, as_of=as_of, ingest_date=now.date()) for study in studies]
    report.source("ctgov").observe(records=len(records))
    outcomes: dict[str, CollectorOutcome] = {
        "ctgov": CollectorOutcome(
            "ctgov",
            SourceStatus.OK if records else SourceStatus.UNAVAILABLE,
            records,
            note=f"ClinicalTrials.gov v2: studies={synth['studies']}, terms={len(terms)}, pages≤{pages}",
        )
    }
    if chictr:
        new_records = await _run_browser(
            make_runner,
            report,
            "chictr",
            "CN",
            collect_chictr,
            terms=chictr_terms or terms,
            pages=chictr_pages,
            as_of=as_of,
            store=store,
            report=report,
            ingest_date=now.date(),
            max_records=chictr_max,
        )
        outcomes["chictr"] = _outcome("chictr", new_records, report)
        records.extend(new_records)
    else:
        outcomes["chictr"] = CollectorOutcome("chictr", SourceStatus.UNAVAILABLE, [], "not requested (--chictr off)")

    for source_id, enabled, collector, pages_value, max_value in (
        ("cde", cde, collect_cde, cde_pages, cde_max),
        ("nmpa", nmpa, collect_nmpa, nmpa_pages, nmpa_max),
    ):
        if not enabled:
            outcomes[source_id] = CollectorOutcome(
                source_id, SourceStatus.UNAVAILABLE, [], f"not requested (--{source_id} off)"
            )
            continue
        source_terms = cde_terms if source_id == "cde" else nmpa_terms
        new_records = await _run_browser(
            make_runner,
            report,
            source_id,
            "CN",
            collector,
            terms=source_terms or terms,
            pages=pages_value,
            as_of=as_of,
            store=store,
            report=report,
            ingest_date=now.date(),
            max_records=max_value,
        )
        outcomes[source_id] = _outcome(source_id, new_records, report)
        records.extend(new_records)

    # ICTRP — индекс для CN/JP discovery: JPRN-jRCT → native jRCT detail.
    ictrp_records: list[SourceRecord] = []
    if ictrp or jrct_terms:
        terms_ictrp = list(ictrp_terms or ["jRCT* cancer", "ChiCTR* cancer"])
        terms_ictrp.extend(jrct_terms or [])
        ictrp_records = await collect_ictrp(
            client,
            terms=list(dict.fromkeys(terms_ictrp)),
            as_of=as_of,
            report=report,
            ingest_date=now.date(),
            max_records=ictrp_max,
        )
        outcomes["ictrp"] = _outcome("ictrp", ictrp_records, report)
        records.extend(ictrp_records)
    else:
        outcomes["ictrp"] = CollectorOutcome("ictrp", SourceStatus.UNAVAILABLE, [], "not requested (--ictrp off)")

    discovered_jrct = discover_jrct_ids(ictrp_records)
    all_jrct_ids = sorted(set(jrct_ids or []) | set(discovered_jrct))
    if all_jrct_ids:
        new_records = await _run_browser(
            make_runner,
            report,
            "jrct",
            "JP",
            collect_jrct,
            jrct_ids=all_jrct_ids,
            as_of=as_of,
            store=store,
            report=report,
            ingest_date=now.date(),
            max_records=jrct_max,
        )
        outcomes["jrct"] = _outcome("jrct", new_records, report)
        records.extend(new_records)
    else:
        outcomes["jrct"] = CollectorOutcome(
            "jrct", SourceStatus.UNAVAILABLE, [], "не запрошены ID (--jrct-ids/--jrct-terms)"
        )
    await client.close()
    manifest = build_manifest(as_of=as_of, created_at=now, backfilled=backfilled, outcomes=outcomes)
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
    parser.add_argument("--proxies-config", default="config/harvest/proxies.yml")
    parser.add_argument("--pages", type=int, default=3, help="страниц на термин (pageSize=100)")
    parser.add_argument("--backfilled", action="store_true", help="исторический срез (as_of < сегодня)")
    parser.add_argument("--now", default=None, help="ISO время для детерминизма тестов")
    parser.add_argument("--chictr", action="store_true", help="добавить карточки ChiCTR (Camoufox)")
    parser.add_argument("--chictr-pages", type=int, default=1, help="страниц поиска на термин")
    parser.add_argument("--chictr-max", type=int, default=100, help="максимум карточек ChiCTR")
    parser.add_argument("--chictr-terms", default="", help="термины ChiCTR; пусто = --terms")
    parser.add_argument("--cde", action="store_true", help="добавить карточки CDE (Camoufox)")
    parser.add_argument("--cde-pages", type=int, default=1)
    parser.add_argument("--cde-max", type=int, default=100)
    parser.add_argument("--cde-terms", default="", help="термины CDE (китайский/PD-1); пусто = --terms")
    parser.add_argument("--nmpa", action="store_true", help="добавить одобрения NMPA (Camoufox+CN-IP)")
    parser.add_argument("--nmpa-pages", type=int, default=1)
    parser.add_argument("--nmpa-max", type=int, default=50)
    parser.add_argument("--nmpa-terms", default="", help="термины NMPA; пусто = --terms")
    parser.add_argument("--jrct-ids", default="", help="явные jRCT ID через запятую")
    parser.add_argument("--jrct-terms", default="", help="термины ICTRP для JP discovery (jRCT*)")
    parser.add_argument("--jrct-max", type=int, default=50)
    parser.add_argument("--ictrp", action="store_true", help="добавить ICTRP (secondary IDs/пары)")
    parser.add_argument("--ictrp-terms", default="jRCT* cancer,ChiCTR* cancer")
    parser.add_argument("--ictrp-max", type=int, default=200)
    args = parser.parse_args(argv)
    now = datetime.fromisoformat(args.now) if args.now else datetime.now(UTC).replace(microsecond=0)
    terms = [term.strip() for term in args.terms.split(",") if term.strip()]
    if not terms:
        print("--terms пуст", file=sys.stderr)
        return 2
    proxies = None
    proxies_path = Path(args.proxies_config)
    if proxies_path.exists():
        try:
            proxies = ProxyPool.from_config(load_config(proxies_path))
        except ConfigError as exc:
            print(f"proxies: {exc} — прямое подключение", file=sys.stderr)
    try:
        target, report = asyncio.run(
            harvest(
                as_of=date.fromisoformat(args.as_of),
                terms=terms,
                out_root=Path(args.out),
                raw_root=Path(args.raw_cache),
                pages=args.pages,
                backfilled=args.backfilled,
                now=now,
                proxies=proxies,
                chictr=args.chictr,
                chictr_pages=args.chictr_pages,
                chictr_max=args.chictr_max,
                chictr_terms=[item.strip() for item in args.chictr_terms.split(",") if item.strip()] or None,
                cde=args.cde,
                cde_pages=args.cde_pages,
                cde_max=args.cde_max,
                cde_terms=[item.strip() for item in args.cde_terms.split(",") if item.strip()] or None,
                nmpa=args.nmpa,
                nmpa_pages=args.nmpa_pages,
                nmpa_max=args.nmpa_max,
                nmpa_terms=[item.strip() for item in args.nmpa_terms.split(",") if item.strip()] or None,
                jrct_ids=[item.strip() for item in args.jrct_ids.split(",") if item.strip()],
                jrct_terms=[item.strip() for item in args.jrct_terms.split(",") if item.strip()] or None,
                jrct_max=args.jrct_max,
                ictrp=args.ictrp,
                ictrp_terms=[item.strip() for item in args.ictrp_terms.split(",") if item.strip()],
                ictrp_max=args.ictrp_max,
            )
        )
    except Exception as exc:  # CLI возвращает код, а не трейсбэк: срез не записан
        print(f"сбор не удался: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 3
    print(f"срез: {target} | {report.summary()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
