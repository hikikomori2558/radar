"""Добыча кросс-реестровых пар для обучения ER: ICTRP (jRCT/ChiCTR) ↔ CT.gov.

Пары объективны: ICTRP Secondary ID = NCT-код; вторая сторона тянется из
CT.gov API по этому NCT. Текст без кодов (B1-майнер), split — по парам,
детерминированный. Стоп-гейт: всего ≥150 и eval ≥150 (гейт П5), иначе exit 1
и честный отчёт — обучение не запускается.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from datetime import date
from pathlib import Path
from typing import Any, cast
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harvest.breaker import FetchError  # noqa: E402
from harvest.fetch import FetchClient  # noqa: E402
from harvest.ictrp import SEARCH, TRIAL, TRIAL_RE  # noqa: E402
from harvest.report import HarvestReport  # noqa: E402
from harvest.store import RawStore  # noqa: E402
from nets.triplets import Triplet, build_triplets  # noqa: E402
from radar.ingest.loader import MappedSnapshot  # noqa: E402
from radar.ingest.parsers.ictrp import ictrp_record  # noqa: E402

CTGOV_ONE = "https://clinicaltrials.gov/api/v2/studies/{nct}"
CRAWL = "https://trialsearch.who.int/crawl/crawl{number}.aspx"
CRAWL_ID_RE = re.compile(r"Trial3\.aspx\?trialid=([A-Za-z0-9._%\-]+)", re.IGNORECASE)
MIN_TOTAL = 150
MIN_EVAL = 150


def ctgov_mapped(study: dict[str, Any]) -> dict[str, Any]:
    """CT.gov study → mapped-форма для майнера (текст без кодов)."""
    proto = study.get("protocolSection") or {}
    ident = proto.get("identificationModule") or {}
    status = proto.get("statusModule") or {}
    design = proto.get("designModule") or {}
    interventions = (proto.get("armsInterventionsModule") or {}).get("interventions") or []
    return {
        "kind": "trial",
        "registry_code": str(ident.get("nctId") or ""),
        "title": str(ident.get("briefTitle") or ""),
        "sponsor": str(((proto.get("sponsorCollaboratorsModule") or {}).get("leadSponsor") or {}).get("name") or ""),
        "conditions": list((proto.get("conditionsModule") or {}).get("conditions") or []),
        "interventions": [{"name": str(item.get("name") or "")} for item in interventions if item.get("name")],
        "eligibility": str((proto.get("eligibilityModule") or {}).get("eligibilityCriteria") or ""),
        "phase": list(design.get("phases") or []),
        "status": str(status.get("overallStatus") or ""),
    }


def ictrp_mapped(payload: dict[str, Any]) -> dict[str, Any]:
    """ICTRP payload → mapped-форма: secondary_ids (NCT/jRCT/…) для must-link."""
    return {
        "kind": "trial",
        "registry_code": str(payload.get("TrialID") or ""),
        "title": str(payload.get("Public title") or payload.get("Scientific title") or ""),
        "sponsor": str(payload.get("Primary sponsor") or ""),
        "conditions": [payload["Condition"]] if payload.get("Condition") else [],
        "interventions": list(payload.get("Interventions") or []),
        "secondary_ids": list(payload.get("SecondaryIds") or []),
    }


def split_pairs(pairs: list[Triplet]) -> dict[str, list[Triplet]]:
    """Детерминированный group-split по pair_id (70/15/15)."""
    buckets: dict[str, list[Triplet]] = {"train": [], "val": [], "test": []}
    for pair in pairs:
        bucket = int(pair.pair_id[:8], 16) % 100
        key = "train" if bucket < 70 else "val" if bucket < 85 else "test"
        buckets[key].append(pair)
    return buckets


def pair_row(pair: Triplet) -> dict[str, Any]:
    return {
        "pair_id": pair.pair_id,
        "anchor_id": pair.anchor_id,
        "positive_id": pair.positive_id,
        "negative_id": pair.negative_id,
        "anchor_text": pair.anchor_text,
        "positive_text": pair.positive_text,
        "negative_text": pair.negative_text,
    }


async def _discover_ids(client: FetchClient, crawl_pages: list[int], terms: list[str]) -> list[str]:
    """ID из crawl-страниц ICTRP + первых страниц поиска; детерминированный дедуп."""
    discovered: list[str] = []
    for number in crawl_pages:
        try:
            page = await client.get(CRAWL.format(number=number), source="ictrp", ext="html")
        except FetchError:
            continue
        discovered.extend(CRAWL_ID_RE.findall(page.content.decode("utf-8", "ignore")))
    for term in terms:
        try:
            page = await client.get(SEARCH.format(quote(term)), source="ictrp", ext="html")
        except FetchError:
            continue
        discovered.extend(TRIAL_RE.findall(page.content.decode("utf-8", "ignore")))
    return list(dict.fromkeys(discovered))


async def mine(
    *,
    terms: list[str],
    crawl_pages: list[int],
    max_trials: int,
    raw_root: Path,
) -> tuple[list[Triplet], dict[str, Any]]:
    report = HarvestReport()
    store = RawStore(raw_root)
    client = FetchClient(store=store, report=report, rate_per_sec=3.0)
    ictrp_records: dict[str, dict[str, Any]] = {}
    nct_needed: set[str] = set()
    discovered = await _discover_ids(client, crawl_pages, terms)
    try:
        for trial_id in list(dict.fromkeys(discovered)):
            if len(ictrp_records) >= max_trials:
                break
            if trial_id in ictrp_records:
                continue
            try:
                detail = await client.get(TRIAL.format(quote(trial_id)), source="ictrp", ext="html")
                record = ictrp_record(
                    detail.content.decode("utf-8", "ignore"),
                    source_url=TRIAL.format(trial_id),
                    as_of=date.today(),
                )
            except (FetchError, ValueError):
                continue
            payload = record.payload
            mapped = ictrp_mapped(payload)
            if not mapped["secondary_ids"]:
                continue
            ictrp_records[trial_id] = mapped
            nct_needed.update(sid for sid in mapped["secondary_ids"] if sid.upper().startswith("NCT"))
        ctgov_records: dict[str, dict[str, Any]] = {}
        for nct in sorted(nct_needed)[:max_trials]:
            try:
                response = await client.get(CTGOV_ONE.format(nct=nct), source="ctgov", ext="json")
                study = json.loads(response.content)
            except (FetchError, json.JSONDecodeError):
                continue
            mapped = ctgov_mapped(study)
            if mapped["registry_code"]:
                ctgov_records[mapped["registry_code"]] = mapped
    finally:
        await client.close()
    combined = {**ctgov_records, **ictrp_records}
    snapshot = MappedSnapshot(manifest=cast(Any, None), mapped=combined)
    pairs = build_triplets(snapshot, snapshot)
    report.finish()
    stats = {
        "discovered": len(discovered),
        "ictrp_trials": len(ictrp_records),
        "ctgov_trials": len(ctgov_records),
        "nct_needed": len(nct_needed),
        "pairs": len(pairs),
    }
    return pairs, stats


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Добыча пар ER (ICTRP ↔ CT.gov)")
    parser.add_argument("--terms", default="jRCT* cancer,ChiCTR* cancer")
    parser.add_argument("--max-trials", type=int, default=300)
    parser.add_argument("--crawl-pages", default="26,27,3,4,5,6", help="crawl-страницы ICTRP (ID jRCT/ChiCTR)")
    parser.add_argument("--out", default="data/artifacts/pairs")
    parser.add_argument("--raw-cache", default="data/external/raw")
    args = parser.parse_args(argv)
    terms = [item.strip() for item in args.terms.split(",") if item.strip()]
    crawl_pages = [int(item) for item in args.crawl_pages.split(",") if item.strip()]
    pairs, stats = asyncio.run(
        mine(terms=terms, crawl_pages=crawl_pages, max_trials=args.max_trials, raw_root=Path(args.raw_cache))
    )
    buckets = split_pairs(pairs)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for name, bucket in buckets.items():
        (out / f"{name}.jsonl").write_text(
            "\n".join(json.dumps(pair_row(pair), ensure_ascii=False) for pair in bucket) + ("\n" if bucket else ""),
            encoding="utf-8",
        )
    stats["split"] = {name: len(bucket) for name, bucket in buckets.items()}
    stats["gate"] = "PASS" if len(pairs) >= MIN_TOTAL and len(buckets["test"]) >= MIN_EVAL else "STOP"
    (out / "pairs_report.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"pairs: {len(pairs)} | split: {stats['split']} | gate: {stats['gate']}")
    return 0 if stats["gate"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
