"""Быстрая проверка Фаз 2–4: резолвер, дедуп, негатив, досье, diff, quality."""
import json
import sys
from pathlib import Path

from pathlib import Path as _P
sys.path.insert(0, str(_P(__file__).resolve().parent.parent))
PROJECT_ROOT = _P(__file__).resolve().parent.parent

from backend import dossier_engine as de  # noqa: E402
from backend import radar_scoring as rs  # noqa: E402
from backend.entity_resolver import (  # noqa: E402
    EntityResolver, deduplicate_events, unique_trial_stats)

T1 = json.loads((PROJECT_ROOT / "backend/assets/snapshots/radar_snapshot_t1.json")
                .read_text(encoding="utf-8"))
T2 = json.loads((PROJECT_ROOT / "backend/assets/snapshots/radar_snapshot_t2.json")
                .read_text(encoding="utf-8"))


def main() -> None:
    # 1. резолвер: склейка кодов США/Японии/Китая
    r = EntityResolver(T1["molecules"])
    ids = {r.resolve(a) for a in ("AZD5305", "サルパリブ", "CTR2025-01871",
                                  "NCT06112345")}
    assert ids == {"mol-saruparib"}, ids
    print("resolver glue OK:", ids)

    # 2. дедуп: jRCT-дубль помечен, пациенты не раздуваются
    saru = [e for e in T1["events"] if e["molecule_id"] == "mol-saruparib"]
    st = unique_trial_stats(saru)
    assert st["events_duplicate"] == 1
    n_all = sum(e["cohort_criteria"]["n_patients"] for e in saru)
    n_uniq = sum(e["cohort_criteria"]["n_patients"] for e in saru
                 if not e["is_duplicate"])
    assert n_uniq < n_all
    print(f"dedup OK: unique {st['events_unique']} (patients {n_uniq}) "
          f"vs total {n_all}")

    # 3. негативный сигнал tiragolumab: T1 → T2
    m1 = next(m for m in T1["molecules"] if m["molecule_id"] == "mol-tiragolumab")
    m2 = next(m for m in T2["molecules"] if m["molecule_id"] == "mol-tiragolumab")
    e1 = [e for e in T1["events"] if e["molecule_id"] == "mol-tiragolumab"]
    e2 = [e for e in T2["events"] if e["molecule_id"] == "mol-tiragolumab"]
    s1 = rs.score_candidate(m1, e1)
    s2 = rs.score_candidate(m2, e2, prev_score=s1["total_score"])
    assert s2["total_score"] < s1["total_score"], (s1, s2)
    assert s2["priority_tier"] == "Снизить приоритет"
    print(f"negative OK: tiragolumab {s1['total_score']} -> {s2['total_score']} "
          f"| tier: {s2['priority_tier']}")

    # 4. досье флагмана T2 (ivonescimab: gap по OS + конфликт ORR)
    flag = next(m for m in T2["molecules"] if m["molecule_id"] == "mol-ivonescimab")
    d = de.build_dossier(flag, T2, T1)
    assert {"block1_cohort", "block2_regimen_ru", "block3_clinical",
            "block4_market", "block5_hypothesis"} <= set(d)
    assert d["data_gaps"] and d["conflicts"]
    assert d["score"]["recommended_action"] in ("own_rd", "licensing",
                                                "manufacturing", "watch",
                                                "deprioritize")
    print(f"dossier OK: {d['molecule_id']} | action: "
          f"{d['score']['recommended_action']} | score: {d['score']['total_score']} "
          f"| gaps: {len(d['data_gaps'])} | conflicts: {len(d['conflicts'])}")

    # 5. diff + quality
    diff = de.compute_snapshot_diff(T1, T2)
    assert not diff["molecules_removed"] and diff["events_added_total"] > 0
    q = de.generate_quality_report(T2)
    assert q["countries_coverage_ok"]
    assert q["dates_completeness_pct"] == 100.0
    print(f"diff OK: событий добавлено {diff['events_added_total']} "
          f"({diff['events_added_by_country']}) | полнота дат "
          f"{q['dates_completeness_pct']}%")
    print("PHASE 2-4 CORE OK")


if __name__ == "__main__":
    main()
