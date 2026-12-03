"""Диагностика harvest-слоя без сети: ``python -m harvest --check``."""

from __future__ import annotations

import argparse
import sys

from harvest.browser import CamoufoxRunner


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="harvest", description="Диагностика harvest-слоя (без сети)")
    parser.add_argument("--check", action="store_true", help="проверить доступность Camoufox")
    args = parser.parse_args(argv)
    if args.check:
        camoufox_ok = CamoufoxRunner().available
        print(f"camoufox: {'ok' if camoufox_ok else 'нет (docker build или uv sync --extra harvest)'}")
        return 0 if camoufox_ok else 1
    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
