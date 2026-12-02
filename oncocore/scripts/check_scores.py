"""Проверка что priority_score заполняется при сиддинге."""
import sys
import tempfile
import shutil
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import database as db
from backend.radar_api import seed_radar_if_empty

tmp = Path(tempfile.mkdtemp(prefix="score_test_"))
try:
    db_path = tmp / "test.db"
    with db.get_db(db_path) as c:
        pass
    seed_radar_if_empty(db_path)
    with db.get_db(db_path) as c:
        rows = c.execute(
            "SELECT molecule_id, priority_score, priority_tier, recommended_action "
            "FROM radar_molecules ORDER BY priority_score DESC").fetchall()
        for r in rows:
            print(f"  {r['molecule_id']:25s} score={r['priority_score']} "
                  f"tier={r['priority_tier']} action={r['recommended_action']}")
        assert all(r["priority_score"] is not None for r in rows), \
            "priority_score не заполнен!"
        print(f"  OK: {len(rows)} молекул со скорами")
finally:
    shutil.rmtree(tmp, ignore_errors=True)
