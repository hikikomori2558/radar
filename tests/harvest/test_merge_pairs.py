"""Слияние pair-каталогов: дедуп и один глобальный cluster-split (без утечки)."""

from __future__ import annotations

import json
from pathlib import Path

from scripts.merge_pairs import merge


def _row(anchor: str, positive: str, negative: str = "N") -> dict[str, str]:
    return {
        "anchor_id": anchor,
        "anchor_text": "a",
        "positive_id": positive,
        "positive_text": "p",
        "negative_id": negative,
        "negative_text": "n",
    }


def _write(directory: Path, name: str, rows: list[dict[str, str]]) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / name).write_text("\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")


def test_merge_dedup_and_global_cluster(tmp_path: Path) -> None:
    eu = tmp_path / "eu"
    jp = tmp_path / "jp"
    _write(eu, "train.jsonl", [_row("A", "B"), _row("B", "C")])
    _write(jp, "test.jsonl", [_row("A", "B")])  # дубль между каталогами
    out = tmp_path / "out"
    stats = merge([eu, jp], out, target=3)
    assert stats["pairs"] == 2  # дубль удалён
    rows = [
        json.loads(line)
        for name in ("train.jsonl", "val.jsonl", "test.jsonl")
        for line in (out / name).read_text(encoding="utf-8").splitlines()
    ]
    assert len(rows) == 2
    assert len({row["cluster_id"] for row in rows}) == 1  # A-B-C один trial
    assert all(row["cluster_id"] == rows[0]["cluster_id"] for row in rows)
