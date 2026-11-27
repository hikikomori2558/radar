"""AST-тест (RED-TEAM ревью Ф0 п.11, МП §17 п.8): числовые литералы в calc/ — дефект.

Деньги и пороги живут в конфиге как Assumption. Разрешено: 0, 1, 2, 3 (индексы/
строки), именованные константы в consts.py. Float-литералы запрещены везде.
"""

from __future__ import annotations

import ast
from pathlib import Path

from radar.calc.consts import MONTHS_IN_YEAR, OBSERVATION_YEAR_DEFAULT, RAMP_MONTHS_DEFAULT

CALC_DIR = Path("radar/calc")
ALLOWED_INT_LITERALS = {0, 1, 2, 3}


def test_no_magic_numbers_in_calc() -> None:
    violations: list[str] = []
    for py in sorted(CALC_DIR.glob("*.py")):
        if py.name == "consts.py":
            continue
        tree = ast.parse(py.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant):
                value = node.value
                if isinstance(value, float):
                    violations.append(f"{py.name}:{node.lineno}: float-литерал {value} запрещён (Decimal, П9)")
                elif isinstance(value, int) and not isinstance(value, bool) and value not in ALLOWED_INT_LITERALS:
                    violations.append(
                        f"{py.name}:{node.lineno}: литерал {value} — вынеси в consts.py или конфиг (МП §17 п.8)"
                    )
    assert not violations, "\n" + "\n".join(violations)


def test_consts_documented() -> None:
    """Константы — именованные и документированные (unit-смысл)."""
    assert MONTHS_IN_YEAR == 12
    assert RAMP_MONTHS_DEFAULT == 6
    assert OBSERVATION_YEAR_DEFAULT == 2028
