"""Слить несколько pair-каталогов (EUCTR/JPRN) с ГЛОБАЛЬНЫМ cluster-split.

Пары дедуплицируются по (anchor_id, positive_id), затем один split_pairs —
одно исследование не может попасть в train и test из разных источников.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from nets.triplets import Triplet  # noqa: E402
from scripts.mine_pairs import (  # noqa: E402
    MIN_TEST,
    TARGET_PAIRS,
    _cluster_roots,
    pair_row,
    split_pairs,
)


def load_rows(dirs: list[Path]) -> list[dict[str, object]]:
    rows: dict[tuple[str, str], dict[str, object]] = {}
    for directory in dirs:
        for name in ("train.jsonl", "val.jsonl", "test.jsonl"):
            path = directory / name
            if not path.exists():
                continue
            for line in path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                key = (str(row["anchor_id"]), str(row["positive_id"]))
                rows.setdefault(key, row)
    return [rows[key] for key in sorted(rows)]


def merge(dirs: list[Path], out: Path, target: int = TARGET_PAIRS) -> dict[str, object]:
    rows = load_rows(dirs)
    triplets = [
        Triplet(
            anchor_id=str(row["anchor_id"]),
            anchor_text=str(row["anchor_text"]),
            positive_id=str(row["positive_id"]),
            positive_text=str(row["positive_text"]),
            negative_id=str(row["negative_id"]),
            negative_text=str(row["negative_text"]),
        )
        for row in rows
    ]
    buckets = split_pairs(triplets)
    roots = _cluster_roots(triplets)
    out.mkdir(parents=True, exist_ok=True)
    for name, bucket in buckets.items():
        (out / f"{name}.jsonl").write_text(
            "\n".join(json.dumps(pair_row(pair, roots), ensure_ascii=False) for pair in bucket)
            + ("\n" if bucket else ""),
            encoding="utf-8",
        )
    stats = {
        "pairs": len(triplets),
        "clusters": len(set(roots.values())),
        "split": {name: len(bucket) for name, bucket in buckets.items()},
        "target": target,
        "gate": "PASS" if len(buckets["test"]) >= MIN_TEST and len(triplets) >= target else "STOP",
    }
    (out / "pairs_report.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return stats


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Слить pair-каталоги с глобальным cluster-split")
    parser.add_argument("--inputs", nargs="+", required=True)
    parser.add_argument("--out", default="data/artifacts/pairs")
    parser.add_argument("--target-pairs", type=int, default=TARGET_PAIRS)
    args = parser.parse_args(argv)
    stats = merge([Path(item) for item in args.inputs], Path(args.out), args.target_pairs)
    print(f"pairs: {stats['pairs']} | clusters: {stats['clusters']} | split: {stats['split']} | gate: {stats['gate']}")
    return 0 if stats["gate"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
