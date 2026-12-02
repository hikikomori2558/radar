"""Проверка Фазы 5: все /api/radar/* маршруты + [GUARD-2]."""
import sys
import tempfile
import shutil
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.api_server import create_app  # noqa: E402
from backend.config import Settings  # noqa: E402

tmp = Path(tempfile.mkdtemp(prefix="radar_phase5_"))
app = create_app(Settings(data_dir=tmp))

from fastapi.testclient import TestClient  # noqa: E402

with TestClient(app) as client:
    checks = [
        ("/api/radar/snapshots", "snapshots"),
        ("/api/radar/issue", "issue"),
        ("/api/radar/diff", "diff"),
        ("/api/radar/dossier/mol-ivonescimab", "dossier"),
        ("/api/radar/dedup", "dedup"),
        ("/api/radar/patents", "patents"),
        ("/api/radar/quality", "quality"),
        ("/api/radar/export/market_model:mol-saruparib", "xlsx_model"),
        ("/api/radar/export/issue_html", "issue_html"),
        ("/api/radar/export/snapshot_t1", "snap_t1"),
        ("/api/radar/export/snapshot_t2", "snap_t2"),
        ("/api/radar/export/diff_json", "diff_json"),
    ]
    ok = 0
    for url, name in checks:
        r = client.get(url)
        assert r.status_code == 200, f"{name}: {r.status_code} {r.text[:120]}"
        ok += 1
        print(f"  {name}: {r.status_code} ({len(r.content)}b)")

    # recalculate
    r = client.post("/api/radar/market/recalculate",
                    json={"molecule_id": "mol-saruparib", "net_price_rub": 200000})
    assert r.status_code == 200
    rec = r.json()
    assert rec["base_totals"]["revenue_rub_year"] != 28_800_000  # цена ≠ 40k
    assert rec.get("decision_change_explanation")
    ok += 1
    print(f"  recalculate: {r.status_code} rev={rec['base_totals']['revenue_rub_year']}"
          f" | {rec['decision_change_explanation'][:80]}")

    # [GUARD-2]: dossier JSON-объекты, не строки
    dd = client.get("/api/radar/dossier/mol-ivonescimab").json()
    assert isinstance(dd["data_gaps"], list) and dd["data_gaps"]
    assert isinstance(dd["conflicts"], list) and dd["conflicts"]
    hyp = dd.get("hypothesis_block") or {}
    assert hyp.get("recommended_action")
    # protein_id может быть None в чистой БД (oncocore не запускался)
    if dd.get("protein_id") is not None:
        print("protein_id:", dd["protein_id"])
    ok += 1
    print(f"  dossier: action={hyp['recommended_action']} "
          f"protein_id={dd['protein_id']} gaps={len(dd['data_gaps'])} "
          f"conflicts={len(dd['conflicts'])}")

    print(f"PHASE 5 ALL {ok}/14 CHECKS OK")

shutil.rmtree(tmp, ignore_errors=True)
