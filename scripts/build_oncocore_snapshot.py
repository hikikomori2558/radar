"""Детерминированный снапшот знаний OncoCore v2 → data/artifacts/ (ADR-0017).

Запускает существующий эмиттер oncocore/scripts/make_snapshot.py с фиксированным
--now; выход читает radar/mechanism/snapshot.py. Сеть не нужна.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def build(*, now: str, out: Path) -> Path:
    emitter = ROOT / "oncocore" / "scripts" / "make_snapshot.py"
    target = out if out.is_absolute() else (ROOT / out)
    target.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(  # noqa: S603 — фиксированный emitter проекта
        [sys.executable, str(emitter), "--schema", "2", "--now", now, "--out", str(target)],
        cwd=ROOT / "oncocore",
        check=True,
    )
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Собрать oncocore-snapshot-v2.json")
    parser.add_argument("--now", default="2026-12-03T00:00:00+00:00")
    parser.add_argument("--out", default="data/artifacts/oncocore-snapshot-v2.json")
    args = parser.parse_args(argv)
    path = build(now=args.now, out=Path(args.out))
    print(f"snapshot: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
