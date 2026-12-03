"""Bulk-добыча кросс-реестровых пар ER без внешних кредов.

Источники связей: ICTRP trial records (crawl-страницы jRCT/ChiCTR + поиск),
secondary IDs → (а) другой ICTRP record (ICTRP↔ITCRP), (б) NCT → CT.gov study.
Пары объективны (must-link по вторичному ID); текст без кодов (B1). Сплит —
cluster-aware 60/20/20: trial не попадает в train и test одновременно.
Стоп-гейт: test ≥150 пар, иначе обучение не запускается.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import re
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any, cast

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
MIN_TEST = 150
TARGET_PAIRS = 1500


def parse_ranges(spec: str) -> list[int]:
    """«3-6,26-27» → [3,4,5,6,26,27] (сортировано, без дублей)."""
    pages: list[int] = []
    for raw_chunk in spec.split(","):
        chunk = raw_chunk.strip()
        if not chunk:
            continue
        if "-" in chunk:
            start, end = (int(part) for part in chunk.split("-", 1))
            pages.extend(range(start, end + 1))
        else:
            pages.append(int(chunk))
    return sorted(set(pages))


def _chunks(items: list[str], size: int) -> list[list[str]]:
    return [items[index : index + size] for index in range(0, len(items), size)]


def _link_ids(ids: list[str]) -> list[str]:
    """Добавить JPRN-вариант для jRCT-кодов (ICTRP main ID = JPRN-jRCT…)."""
    out = list(ids)
    for item in ids:
        upper = item.upper()
        if (upper.startswith("JRCT") or upper.startswith("UMIN")) and not upper.startswith("JPRN-"):
            variant = f"JPRN-{item}"
            if variant not in out:
                out.append(variant)
    return out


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
        "secondary_ids": _link_ids(list(payload.get("SecondaryIds") or [])),
    }


def _cached_bytes(client: FetchClient, store: RawStore, url: str, *, source: str, ext: str, resume: bool) -> Any:
    async def fetch() -> bytes:
        if resume:
            state = store.state(url)
            if state is not None and state.content_sha256:
                try:
                    return store.get(source, state.content_sha256, ext=ext)
                except FileNotFoundError:
                    pass
        return (await client.get(url, source=source, ext=ext)).content

    return fetch()


async def _fetch_ictrp(
    client: FetchClient,
    store: RawStore,
    trial_ids: list[str],
    *,
    as_of: date,
    resume: bool,
    batch: int,
    report: HarvestReport,
    failures: dict[str, int] | None = None,
) -> dict[str, dict[str, Any]]:
    """Параллельно скачать Trial2; кэш resume; вернуть mapped по id."""
    records: dict[str, dict[str, Any]] = {}
    for chunk in _chunks(trial_ids, batch):

        async def one(trial_id: str) -> tuple[str, dict[str, Any] | None]:
            try:
                raw = await _cached_bytes(
                    client, store, TRIAL.format(trial_id), source="ictrp", ext="html", resume=resume
                )
                record = ictrp_record(raw.decode("utf-8", "ignore"), source_url=TRIAL.format(trial_id), as_of=as_of)
                mapped = ictrp_mapped(record.payload)
                report.source("ictrp").observe(pages=1, records=1)
                return trial_id, mapped
            except (FetchError, ValueError) as exc:
                report.source("ictrp").observe(errors=1)
                if failures is not None:
                    kind = getattr(exc, "kind", type(exc).__name__)
                    failures[kind] = failures.get(kind, 0) + 1
                return trial_id, None

        results = await asyncio.gather(*(one(trial_id) for trial_id in chunk))
        records.update({trial_id: mapped for trial_id, mapped in results if mapped is not None})
    return records


async def _fetch_ctgov(
    client: FetchClient, store: RawStore, ncts: list[str], *, resume: bool, batch: int
) -> dict[str, dict[str, Any]]:
    records: dict[str, dict[str, Any]] = {}
    for chunk in _chunks(ncts, batch):

        async def one(nct: str) -> tuple[str, dict[str, Any] | None]:
            try:
                raw = await _cached_bytes(
                    client, store, CTGOV_ONE.format(nct=nct), source="ctgov", ext="json", resume=resume
                )
                mapped = ctgov_mapped(json.loads(raw))
                return mapped["registry_code"], mapped
            except (FetchError, json.JSONDecodeError):
                return nct, None

        results = await asyncio.gather(*(one(nct) for nct in chunk))
        records.update({code: mapped for code, mapped in results if mapped is not None and code})
    return records


def _cluster_roots(pairs: list[Triplet]) -> dict[str, str]:
    """Union-find по must-link (anchor, positive): кластер = одно исследование."""
    parent: dict[str, str] = {}

    def find(node: str) -> str:
        parent.setdefault(node, node)
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    for pair in pairs:
        left, right = find(pair.anchor_id), find(pair.positive_id)
        if left != right:
            parent[right] = left
    return {node: find(node) for node in parent}


def split_pairs(pairs: list[Triplet]) -> dict[str, list[Triplet]]:
    """Cluster-aware split 60/20/20: все пары одного исследования — в одном сплите."""
    roots = _cluster_roots(pairs)
    buckets: dict[str, list[Triplet]] = {"train": [], "val": [], "test": []}
    for pair in pairs:
        root = roots.get(pair.anchor_id, pair.anchor_id)
        bucket = int(hashlib.sha256(root.encode()).hexdigest()[:8], 16) % 100
        key = "train" if bucket < 60 else "val" if bucket < 80 else "test"
        buckets[key].append(pair)
    return buckets


def pair_row(pair: Triplet, roots: dict[str, str]) -> dict[str, Any]:
    return {
        "pair_id": pair.pair_id,
        "cluster_id": roots.get(pair.anchor_id, pair.anchor_id),
        "anchor_id": pair.anchor_id,
        "positive_id": pair.positive_id,
        "negative_id": pair.negative_id,
        "anchor_text": pair.anchor_text,
        "positive_text": pair.positive_text,
        "negative_text": pair.negative_text,
    }


async def _discover(client: FetchClient, crawl_pages: list[int], terms: list[str]) -> list[str]:
    discovered: list[str] = []
    for number in crawl_pages:
        try:
            page = await client.get(CRAWL.format(number=number), source="ictrp", ext="html")
        except FetchError:
            continue
        discovered.extend(CRAWL_ID_RE.findall(page.content.decode("utf-8", "ignore")))
    for term in terms:
        try:
            page = await client.get(SEARCH.format(term), source="ictrp", ext="html")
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
    concurrency: int = 8,
    rate: float = 10.0,
    batch: int = 100,
    resume: bool = True,
) -> tuple[list[Triplet], dict[str, Any]]:
    report = HarvestReport()
    store = RawStore(raw_root)
    client = FetchClient(store=store, report=report, rate_per_sec=rate, concurrency=concurrency)
    started = time.monotonic()
    failures: dict[str, int] = {}
    try:
        discovered = await _discover(client, crawl_pages, terms)
        selected = discovered[:max_trials]
        ictrp_records = await _fetch_ictrp(
            client, store, selected, as_of=date.today(), resume=resume, batch=batch, report=report, failures=failures
        )
        nct_needed = sorted(
            {
                sid
                for mapped in ictrp_records.values()
                for sid in mapped["secondary_ids"]
                if str(sid).upper().startswith("NCT")
            }
        )
        ctgov_records = await _fetch_ctgov(client, store, nct_needed[:max_trials], resume=resume, batch=batch)
    finally:
        await client.close()
    combined = {
        **{f"ctgov:{code}": mapped for code, mapped in ctgov_records.items()},
        **{f"ictrp:{trial_id}": mapped for trial_id, mapped in ictrp_records.items()},
    }
    snapshot = MappedSnapshot(manifest=cast(Any, None), mapped=combined)
    pairs = build_triplets(snapshot, snapshot)
    stats = {
        "discovered": len(discovered),
        "selected": len(selected),
        "ictrp_trials": len(ictrp_records),
        "ctgov_trials": len(ctgov_records),
        "nct_needed": len(nct_needed),
        "pairs": len(pairs),
        "ictrp_failures": failures,
        "duration_sec": round(time.monotonic() - started, 1),
    }
    return pairs, stats


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bulk-добыча пар ER (ICTRP ↔ ICTRP/CT.gov)")
    parser.add_argument("--terms", default="")
    parser.add_argument("--crawl-ranges", default="3-6,26-27")
    parser.add_argument("--max-trials", type=int, default=2400)
    parser.add_argument("--target-pairs", type=int, default=TARGET_PAIRS)
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument("--rate", type=float, default=10.0)
    parser.add_argument("--batch", type=int, default=100)
    parser.add_argument("--no-resume", action="store_true")
    parser.add_argument("--out", default="data/artifacts/pairs")
    parser.add_argument("--raw-cache", default="data/external/raw")
    args = parser.parse_args(argv)
    terms = [item.strip() for item in args.terms.split(",") if item.strip()]
    pairs, stats = asyncio.run(
        mine(
            terms=terms,
            crawl_pages=parse_ranges(args.crawl_ranges),
            max_trials=args.max_trials,
            raw_root=Path(args.raw_cache),
            concurrency=args.concurrency,
            rate=args.rate,
            batch=args.batch,
            resume=not args.no_resume,
        )
    )
    buckets = split_pairs(pairs)
    roots = _cluster_roots(pairs)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for name, bucket in buckets.items():
        (out / f"{name}.jsonl").write_text(
            "\n".join(json.dumps(pair_row(pair, roots), ensure_ascii=False) for pair in bucket)
            + ("\n" if bucket else ""),
            encoding="utf-8",
        )
    stats["split"] = {name: len(bucket) for name, bucket in buckets.items()}
    stats["clusters"] = len(set(roots.values()))
    stats["target"] = args.target_pairs
    stats["gate"] = "PASS" if len(buckets["test"]) >= MIN_TEST and len(pairs) >= args.target_pairs else "STOP"
    (out / "pairs_report.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"pairs: {len(pairs)} | clusters: {stats['clusters']} | split: {stats['split']} | gate: {stats['gate']}")
    return 0 if stats["gate"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
