"""Пакет передачи заказчику (КС слайд 14): прототип, код, инструкция, срезы, выпуск,
досье, XLSX, отчёт проверки, следующие шаги.

Исключения (ADR-0003): manual.md, *.pdf, data/external, секреты, .zcode/.video_agent,
.venv, .worktrees — НЕ попадают в пакет. RADAR_SWARM_MASTER_PROMPT.md входит
(спецификация проекта). Проверка состава — тест; дубли имён в zip запрещены.
"""

from __future__ import annotations

import os
import zipfile
from pathlib import Path

EXCLUDED_NAMES = {"manual.md", "manual"}
EXCLUDED_PATTERNS = ("*.pdf", "*.key", "*.pem", ".env*")
EXCLUDED_DIRS = {
    ".git",
    ".venv",
    ".zcode",
    ".video_agent",
    ".worktrees",
    ".mypy_cache",
    ".ruff_cache",
    ".pytest_cache",
    ".hypothesis",
    "__pycache__",
    "dist",
    "data/external",
    "data/artifacts",
    "data/snapshots",
    "data/reference",
    "data/backups",
}


def _excluded(path: Path, root: Path) -> bool:
    rel = path.relative_to(root).as_posix()
    if path.name in EXCLUDED_NAMES:
        return True
    if any(rel == d or rel.startswith(d + "/") for d in EXCLUDED_DIRS):
        return True
    if path.is_file() and any(path.match(pat) for pat in EXCLUDED_PATTERNS):
        return True
    return any(part in EXCLUDED_DIRS for part in rel.split("/")[:-1])


def make_package(root: Path, out_path: Path) -> Path:
    """ZIP с деревом проекта (без исключений) + manifest состава. Дубли имён запрещены."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    seen: set[str] = set()
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for dirpath, dirnames, filenames in os.walk(root):
            rel_dir = Path(dirpath).relative_to(root).as_posix()
            if rel_dir in EXCLUDED_DIRS:
                dirnames[:] = []
                continue
            dirnames[:] = [
                d
                for d in dirnames
                if f"{rel_dir}/{d}".strip("/") not in EXCLUDED_DIRS and not d.startswith(".")
            ]
            for name in sorted(filenames):
                p = Path(dirpath) / name
                if _excluded(p, root):
                    continue
                rel = p.relative_to(root).as_posix()
                if rel in seen:
                    raise AssertionError(f"дубль имени в пакете: {rel}")
                seen.add(rel)
                zf.write(p, rel)
        zf.writestr("PACKAGE_MANIFEST.txt", _manifest_text(root))
        seen.add("PACKAGE_MANIFEST.txt")
    return out_path


def _manifest_text(root: Path) -> str:
    lines = [
        "Состав пакета передачи (КС слайд 14):",
        "- Работающий прототип, исходный код и инструкция запуска (README.md, Makefile)",
        "- RADAR_SWARM_MASTER_PROMPT.md — спецификация проекта",
        "- Синтетические фикстуры двух срезов A/B с описанием получения (data/fixtures)",
        "- Пакет НЕ содержит: manual.md, *.pdf, data/external, секретов (ADR-0003)",
        "- Следующие шаги: docs/TODO_HUMAN.md",
    ]
    docs = [str(p.relative_to(root)) for p in sorted((root / "docs").glob("*.md")) if p.exists()]
    lines.append("- Документы: " + ", ".join(docs))
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    import sys

    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(".")
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("dist/radar-package.zip")
    path = make_package(root, out)
    print(f"package: {path} ({path.stat().st_size} bytes)")
