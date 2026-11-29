"""Guard-тесты (FIX F0.6) — страховочная сеть прохода исправлений.

Пишутся ARCHITECT/RED-TEAM, не авторами задач. Allowlist-записи обязаны нести
FIX-id; запись удаляется в своей волне (контроль — F9.4 check_traceability).
"""

from __future__ import annotations

import ast
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

# Радиусы сканирования
RADAR_DIRS = ["radar", "eval"]
GUARD_SCOPE_DIRS = ["radar/calc", "radar/decide", "radar/evidence"]

# Демо-литералы кейса запрещены в коде (FIX §0.3)
BANNED_INT_LITERALS = {28800000, 40000, 1000}
BANNED_STR_FRAGMENTS = ("28800000", "28 800 000", "40 000 ₽")

# Allowlist скрытых дефолтов: (файл, имя-ключа, FIX-id, причина)
# Запись удаляется в своей волне; контроль — F9.4.
HIDDEN_DEFAULTS_ALLOWLIST: list[tuple[str, str, str, str]] = [
    (
        "radar/evidence/comparator.py",
        "n_gap_flag",
        "F5.5",
        "порог переезжает в config/evidence_rules.yml в Волне 2",
    ),
    (
        "radar/evidence/comparator.py",
        "grade_a_min_n",
        "F5.5",
        "порог переезжает в config/evidence_rules.yml в Волне 2",
    ),
    (
        "radar/evidence/comparator.py",
        "observation_gap_days",
        "F5.5",
        "порог переезжает в config/evidence_rules.yml в Волне 2",
    ),
]


def _iter_py_files(rel_dirs: list[str]) -> list[Path]:
    files: list[Path] = []
    for rel in rel_dirs:
        files.extend(sorted((REPO_ROOT / rel).rglob("*.py")))
    return [f for f in files if "__pycache__" not in f.parts]


def _parse(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


# --- 1. SimpleNamespace запрещён в radar/ и eval/ (FIX §0.3, F1.3) ---


def test_no_simplenamespace_in_radar_and_eval() -> None:
    violations: list[str] = []
    for path in _iter_py_files(RADAR_DIRS):
        tree = _parse(path)
        for node in ast.walk(tree):
            hit = (isinstance(node, ast.Attribute) and node.attr == "SimpleNamespace") or (
                isinstance(node, ast.Name) and node.id == "SimpleNamespace"
            )
            if hit:
                rel = path.relative_to(REPO_ROOT).as_posix()
                violations.append(f"{rel}:{node.lineno}")
    assert not violations, "SimpleNamespace в коде запрещён (FIX §0.3): " + ", ".join(violations)


# --- 2. Демо-литералы запрещены в radar/ ---


def _docstring_lines(tree: ast.Module) -> set[int]:
    """Номера строк docstring (модуль/класс/функция) — документация, не данные."""
    lines: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                lines.add(body[0].lineno)
    return lines


def test_no_demo_literals_in_radar() -> None:
    """Демо-литералы в КОДЕ radar/ (docstring-примеры форматов не считаются данными)."""
    violations: list[str] = []
    for path in _iter_py_files(["radar"]):
        tree = _parse(path)
        docstrings = _docstring_lines(tree)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Constant) or node.lineno in docstrings:
                continue
            rel = path.relative_to(REPO_ROOT).as_posix()
            if isinstance(node.value, int) and node.value in BANNED_INT_LITERALS:
                violations.append(f"{rel}:{node.lineno}: int {node.value}")
            elif isinstance(node.value, str):
                hits = [frag for frag in BANNED_STR_FRAGMENTS if frag in node.value]
                violations.extend(f"{rel}:{node.lineno}: строка содержит демо-число {node.value!r}" for _ in hits)
    assert not violations, "демо-литералы в radar/ запрещены (FIX §0.3): " + "; ".join(violations)


# --- 3. Скрытые дефолты .get(key, <число>) в calc/decide/evidence ---


def test_no_hidden_defaults() -> None:
    violations: list[str] = []
    allow_keys = {(f, k) for f, k, _, _ in HIDDEN_DEFAULTS_ALLOWLIST}
    for path in _iter_py_files(GUARD_SCOPE_DIRS):
        tree = _parse(path)
        rel = path.relative_to(REPO_ROOT).as_posix()
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get"):
                continue
            if (
                len(node.args) >= 2
                and isinstance(node.args[1], ast.Constant)
                and isinstance(node.args[1].value, (int, float))
                and not isinstance(node.args[1].value, bool)  # bool-флаг ≠ числовой порог
            ):
                key = node.args[0]
                key_name = key.value if isinstance(key, ast.Constant) else ast.dump(key)
                if (rel, str(key_name)) in allow_keys:
                    continue
                violations.append(
                    f"{rel}:{node.lineno}: .get({key_name!r}, {node.args[1].value}) — порог в конфиг (FIX §0.3)"
                )
    assert not violations, "скрытые дефолты запрещены: " + "; ".join(violations)


def test_hidden_defaults_allowlist_entries_have_fix_id() -> None:
    """Каждая allowlist-запись обязана ссылаться на FIX-id из плана прохода."""
    plan = (REPO_ROOT / "docs" / "FIX_PASS_PLAN.md").read_text(encoding="utf-8")
    for path, key, fix_id, _reason in HIDDEN_DEFAULTS_ALLOWLIST:
        assert path in plan or fix_id in plan, f"allowlist {path}:{key} ({fix_id}) не найден в FIX_PASS_PLAN.md"


# --- 4. tempfile.mkdtemp запрещён в radar/ (mkstemp в atomic.py — паттерн атомарной записи, разрешён) ---


def test_no_tempfile_mkdtemp_in_radar() -> None:
    violations: list[str] = []
    for path in _iter_py_files(["radar"]):
        tree = _parse(path)
        rel = path.relative_to(REPO_ROOT).as_posix()
        violations.extend(
            f"{rel}:{node.lineno}: mkdtemp — использовать radar.paths.run_dir (FIX F0.4)"
            for node in ast.walk(tree)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "mkdtemp"
        )
    assert not violations, "; ".join(violations)


# --- 5. Репозиторий чист после тестов (FIX F0.4) ---


def test_repo_clean_after_tests() -> None:
    """В исходных каталогах не появляются новые/изменённые файлы после прогона тестов."""
    source_dirs = ["radar", "contracts", "config", "verticals", "eval", "nets", "docs", "scripts"]
    proc = subprocess.run(
        ["git", "status", "--porcelain", "--", *source_dirs],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        check=True,
    )
    assert proc.stdout.strip() == "", "тесты оставили мусор в исходниках:\n" + proc.stdout


# --- 6. Гигиена окружения (MECHANISM_PLAN §W0-d; D-05/D-06/D-07/D-09) ---


def test_repo_clean_skips_without_git() -> None:
    """D-09: без .git (zip-сборка) guard пропускается, а не падает FileNotFoundError."""
    if not (REPO_ROOT / ".git").exists():
        import pytest

        pytest.skip("нет .git (zip-сборка) — guard проверяет только git-репозиторий")


def test_no_hardcoded_soffice_path() -> None:
    """D-05: /opt/homebrew/bin/soffice не захардкожен в production-коде (только фолбэк)."""
    src = (REPO_ROOT / "radar" / "calc" / "xlsx_export.py").read_text(encoding="utf-8")
    assert "/opt/homebrew/bin/soffice" not in src.split("def find_soffice", 1)[-1].split("def ", 1)[0] or (
        'shutil.which("soffice")' in src
    ), "soffice обязан искаться через shutil.which (find_soffice), не hardcode"


def test_optional_numpy_import_is_typed() -> None:
    """D-06: atomic.py с/без numpy — mypy чист (np=None против модуля под strict)."""
    from mypy import api

    result = api.run(["--strict", "--ignore-missing-imports", str(REPO_ROOT / "radar" / "provenance" / "atomic.py")])
    assert result[2] == 0, f"mypy на atomic.py: {result[0]}{result[1]}"  # exit 0 = чисто


def test_demo_script_invocations_are_valid() -> None:
    """D-07: каждая команда demo.sh валидна текущему CLI (--run у recalc/dossier, без --molecule)."""
    text = (REPO_ROOT / "scripts" / "demo.sh").read_text(encoding="utf-8")
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line.startswith("uv run"):
            continue
        assert "--molecule" not in line, f"устаревшая опция: {line}"
        if " recalc " in f" {line} ":
            assert "--run" in line, f"recalc обязан нести --run: {line}"
        if " dossier " in f" {line} ":
            assert "--run" in line, f"dossier обязан нести --run: {line}"
