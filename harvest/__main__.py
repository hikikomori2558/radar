"""Harvest CLI: диагностика (`--check`) и реальный сбор (`collect`).

Сеть разрешена только в этом слое; `collect` делегирует проверенный
`scripts/harvest_snapshot.py` (Docker-образ копирует scripts/).
"""

from __future__ import annotations

import argparse
import sys

from harvest.browser import CamoufoxRunner


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0].startswith("-"):
        parser = argparse.ArgumentParser(prog="harvest", description="Диагностика/сбор harvest-слоя")
        parser.add_argument("--check", action="store_true", help="проверить доступность Camoufox")
        args, rest = parser.parse_known_args(argv)
        if args.check:
            # честная диагностика: импорта мало — браузер должен реально запуститься
            # (контейнер работает только на чтение; проверка без сети — сборку не докачивает)
            runner = CamoufoxRunner()
            launch_ok = runner.available and runner.probe()
            if launch_ok:
                print("camoufox: ok (импортирован, браузер запускается)")
            elif runner.available:
                print("camoufox: импортирован, но браузер не запускается (python -m camoufox fetch / docker build)")
            else:
                print("camoufox: нет (docker build или uv sync --extra harvest)")
            return 0 if launch_ok else 1
        if rest:
            parser.error(f"неизвестные аргументы: {rest}")
        parser.print_help()
        return 2
    if argv[0] != "collect":
        print(f"неизвестная команда: {argv[0]} (доступно: collect, --check)", file=sys.stderr)
        return 2
    from scripts.harvest_snapshot import main as harvest_main

    return harvest_main(argv[1:])


if __name__ == "__main__":
    sys.exit(main())
