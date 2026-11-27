"""Гейд размера PR: рукописный дифф ≤ 450 строк против base-ветки.

Исключаются сгенерированные и нетекстовые зоны (МП §17.1: «≤ ~400 строк диффа»,
с поправкой на lock/jsonschema/фикстуры, зафиксировано в ADR-0002).
"""

from __future__ import annotations

import subprocess
import sys

LIMIT = 450
EXCLUDED_PREFIXES = (
    "uv.lock",
    "contracts/jsonschema/",
    "data/fixtures/",
    "data/golden/",
)
EXCLUDED_SUFFIXES = (".json", ".yml", ".yaml", ".csv", ".xlsx")


def excluded(path: str) -> bool:
    return path.startswith(EXCLUDED_PREFIXES) or path.endswith(EXCLUDED_SUFFIXES)


def total_added(base_ref: str) -> tuple[int, list[str]]:
    diff = subprocess.run(  # noqa: S603
        ["/usr/bin/git", "diff", "--numstat", f"{base_ref}...HEAD"],
        capture_output=True,
        text=True,
        check=True,
    )
    total = 0
    offenders: list[str] = []
    for line in diff.stdout.splitlines():
        added_s, _removed_s, path = line.split("\t")
        if added_s == "-":  # бинарный файл — не строки (ADR-0005)
            continue
        if excluded(path):
            continue
        total += int(added_s)
        offenders.append(f"{path}: +{added_s}")
    return total, offenders


def main() -> int:
    base_ref = sys.argv[1] if len(sys.argv) > 1 else "origin/main"
    total, offenders = total_added(base_ref)
    for line in offenders:
        print(f"  {line}")
    if total > LIMIT:
        print(f"FAIL: рукописный дифф {total} строк > {LIMIT}; режь PR (МП §17.1)")
        return 1
    print(f"OK: рукописный дифф {total} строк ≤ {LIMIT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
