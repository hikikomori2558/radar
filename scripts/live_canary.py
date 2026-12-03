"""Живая канарейка источников (НЕ в CI): jRCT, ICTRP, CDE, NMPA — по одному вызову.

Пишет JSON со статусами из harvest-report; недоступность источника фиксируется
честно (NMPA без CN-прокси → unavailable(waf_blocked)). Запуск вручную/в контейнере
с сетью; ядро и CI без сети.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import UTC, date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.harvest_snapshot import harvest  # noqa: E402


def _args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Live canary jRCT/ICTRP/CDE/NMPA")
    parser.add_argument("--as-of", default=date.today().isoformat())
    parser.add_argument("--terms", default="prostate cancer")
    parser.add_argument("--jrct-id", default="")
    parser.add_argument("--out", default="data/run/canary")
    parser.add_argument("--raw-cache", default="data/external/raw")
    parser.add_argument("--json", default="")
    return parser.parse_args(argv)


async def run(args: argparse.Namespace) -> dict[str, object]:
    target, _report = await harvest(
        as_of=date.fromisoformat(args.as_of),
        terms=[term.strip() for term in args.terms.split(",") if term.strip()],
        out_root=Path(args.out),
        raw_root=Path(args.raw_cache),
        pages=1,
        backfilled=False,
        now=datetime.now(UTC).replace(microsecond=0),
        chictr=False,
        cde=True,
        cde_pages=1,
        cde_max=1,
        nmpa=True,
        nmpa_pages=1,
        nmpa_max=1,
        jrct_ids=[args.jrct_id] if args.jrct_id else [],
        jrct_max=1,
        ictrp=True,
        ictrp_terms=["jRCT* cancer"],
        ictrp_max=1,
    )
    payload = json.loads((target / "harvest-report.json").read_text(encoding="utf-8"))
    summary = {
        "as_of": args.as_of,
        "snapshot": str(target),
        "sources": {
            item["source_id"]: {
                "status": item.get("status"),
                "records": item.get("records", 0),
                "errors": item.get("errors", 0),
                "captchas": item.get("captchas", 0),
                "error": item.get("error"),
            }
            for item in payload.get("sources", [])
        },
    }
    if args.json:
        Path(args.json).write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    return summary


def main(argv: list[str] | None = None) -> int:
    asyncio.run(run(_args(argv)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
