"""Ядро не импортирует nets на верхнем уровне: только ленивые импорты внутри функций."""

from __future__ import annotations

import ast
from pathlib import Path


def test_no_top_level_nets_import_in_radar() -> None:
    offenders: list[str] = []
    for path in sorted(Path("radar").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:  # только верхний уровень модуля
            if isinstance(node, ast.Import):
                if any(alias.name.split(".")[0] == "nets" for alias in node.names):
                    offenders.append(str(path))
            elif isinstance(node, ast.ImportFrom) and node.module and node.module.split(".")[0] == "nets":
                offenders.append(str(path))
    assert offenders == [], f"top-level import nets: {offenders}"
