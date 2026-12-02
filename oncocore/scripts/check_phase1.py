"""Быстрая проверка Фазы 1: radar-таблицы создаются, старые не задеты."""
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import database as db  # noqa: E402

EXPECTED_RADAR = {
    "radar_snapshots", "radar_molecules", "radar_events", "radar_dossiers",
    "radar_patents", "radar_ru_alternatives", "radar_market_runs",
}
LEGACY = {"samples", "variants", "proteins", "jobs", "gene_drivers"}


def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="p1_"))
    try:
        with db.get_db(tmp / "t.db") as conn:
            tables = {r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
        radar = {t for t in tables if t.startswith("radar_")}
        missing = EXPECTED_RADAR - radar
        assert not missing, f"не созданы: {missing}"
        assert LEGACY <= tables, f"потеряны старые таблицы: {LEGACY - tables}"
        print(f"radar tables: {len(radar)}/7 OK | legacy: {len(LEGACY & tables)}/5 OK")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("PHASE 1 DB OK")


if __name__ == "__main__":
    main()
