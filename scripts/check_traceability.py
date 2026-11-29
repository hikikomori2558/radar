#!/usr/bin/env python3
"""Проверка трассировки (FIX F9.4): матрица не врёт о тестах.

Каждая строка матрицы docs/REQUIREMENTS_TRACEABILITY.md со статусом ✅ обязана
в колонке «Проверка» указывать селектор pytest, который существует (pytest
--collect-only); имя теста вида test_* — иначе строка битая (выход 1).
Статусы 🔨/⬜/контрактные (без test_*) — не проверяются.

Запуск: uv run python scripts/check_traceability.py
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MATRIX = ROOT / "docs" / "REQUIREMENTS_TRACEABILITY.md"

TEST_NAME = re.compile(r"(test_[a-zA-Z0-9_]*)(\*)?")  # `test_metric_*` — префиксный матч (wildcard матрицы)


def collect_tests() -> set[str]:
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-p", "no:cacheprovider"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return {name for name, _star in TEST_NAME.findall(result.stdout) if name != "test_"}


def matrix_rows() -> list[tuple[str, str, str]]:
    """(id, проверка, статус) из таблиц матрицы; пропускает шапки и разделители."""
    rows: list[tuple[str, str, str]] = []
    for line in MATRIX.read_text(encoding="utf-8").splitlines():
        if not line.startswith("|") or line.startswith("| # |") or set(line) <= {"|", "-", " ", ":", "#"}:
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) < 6 or not re.fullmatch(r"[A-Z]+-\d+", cells[0]):
            continue
        rows.append((cells[0], cells[4], cells[-1]))
    return rows


def main() -> int:
    tests = collect_tests()
    broken: list[str] = []
    checked = 0
    for row_id, check, status in matrix_rows():
        if "✅" not in status:
            continue
        wanted = TEST_NAME.findall(check)
        if not wanted:  # проверка не тестом (ADR/CI-шаг/контракт) — не за чем требовать тест
            continue
        checked += 1

        def _exists(name: str, star: bool) -> bool:
            return any(existing.startswith(name) for existing in tests) if star else name in tests

        missing = [name for name, star in wanted if name != "test_" and not _exists(name, bool(star))]
        if missing:
            broken.append(f"{row_id}: тесты не существуют: {missing}")
    print(f"трассировка: ✅-строк с тестами: {checked}, битых: {len(broken)}")
    for line in broken:
        print(f"  FAIL {line}")
    return 1 if broken else 0


if __name__ == "__main__":
    raise SystemExit(main())
