"""F0.5: идентификаторы не смешивают кириллицу и латиницу (иначе нечитаемый код)."""

from __future__ import annotations

import ast
from pathlib import Path

CYRILLIC = set("абвгдеёжзийклмнопрстуфхцчшщъыьэюяАБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ")


def _bad(token: str) -> bool:
    has_cyr = any(char in CYRILLIC for char in token)
    has_lat = any("a" <= char.lower() <= "z" for char in token)
    return has_cyr and has_lat


def test_identifiers_do_not_mix_scripts() -> None:
    offenders: list[str] = []
    for root in (Path("radar"), Path("scripts"), Path("eval")):
        for path in root.rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                for name in (
                    getattr(node, "name", None),
                    getattr(node, "arg", None),
                    getattr(node, "attr", None),
                ):
                    if isinstance(name, str) and _bad(name):
                        offenders.extend([f"{path}:{name}"])
    assert not offenders, f"смешанные кириллица+латиница в идентификаторах: {offenders[:5]}"
