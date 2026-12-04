# Экспортёр реального состояния радара для UI (data/state.json). Читает артефакты прогона verbatim.
import argparse
import json
import os
import re
import sys
from pathlib import Path

# Пути окружения по умолчанию (боевой сервер); переопределяются флагами --run-dir/--out.
R = Path("/opt/radar-prod-20261203/data/run/docker")
OUT = Path("/var/www/demo-stand/data/state.json")

def parse_args(argv):
    ap = argparse.ArgumentParser(description="Экспортёр артефактов прогона RADAR в data/state.json для демо-интерфейса")
    ap.add_argument("--run-dir", default=str(R), help="каталог артефактов прогона (steps/, run_result.json)")
    ap.add_argument("--out", default=str(OUT), help="путь результата state.json")
    return ap.parse_args(argv)


def load(rel):
    return json.load(open(R / rel, encoding="utf-8"))

args = parse_args(sys.argv[1:])
R = Path(args.run_dir)
OUT = Path(args.out)

run_result = load("run_result.json")
issue_all = load("steps/issue.json")
issue = issue_all["issue"]
diff = load("steps/diff.json")
resolve = load("steps/resolve.json")
decide = load("steps/decide.json")["decisions"]
cohort = load("steps/cohort.json")
competitors = load("steps/competitors.json")
ingest = load("steps/ingest.json")
dossiers = load("steps/dossier.json")["dossiers"]
mech = load("steps/mechanism.json")

labels = resolve.get("mol_labels") or {}
rights = resolve.get("rights_status") or {}

# источники: манифест среза B (реальные статусы/счётчики)
snap_b = Path("/opt/radar-prod-20261203/data/snapshots/2026-12-03/manifest.json")
snap_a = Path("/opt/radar-prod-20261203/data/snapshots/2026-10-31/manifest.json")
def manifest(p):
    m = json.load(open(p, encoding="utf-8"))
    return {s["source_id"]: {"status": s["status"], "count": s["record_count"],
            "how": s.get("how_obtained", ""), "sha": s.get("file_sha256", "")} for s in m["sources"]}
src_b, src_a = manifest(snap_b), manifest(snap_a)

# выпуск: секции с событиями (verbatim, компактно)
sections = []
for kind, groups in issue["sections"].items():
    items = []
    for g in groups:
        for e in g.get("events", []):
            items.append({
                "record_id": e.get("record_id"), "event_kind": e.get("event_kind"),
                "molecule": (e.get("molecule") or {}).get("label"), "mol_id": (e.get("molecule") or {}).get("mol_id"),
                "phase": e.get("phase"), "region": e.get("region"), "indication": e.get("indication"),
                "was": e.get("was"), "now": e.get("now"),
                "dates": e.get("dates"), "source_ids": e.get("source_ids"),
                "group_title": g.get("title") or g.get("label") or None,
            })
    sections.append({"kind": kind, "count": len(items), "events": items})

# выбранные программы (реальный топ выпуска) с метками из досье где есть
dossier_mol = {pid: (d.get("molecule") or None) for pid, d in dossiers.items()}
selected = []
for pid in issue["selected_programs"]:
    d = decide.get(pid, {})
    f = d.get("facts", {})
    ch = (cohort.get("cohorts") or {}).get(pid, {})
    bio = {k: (v or {}).get("status") for k, v in ((ch.get("cohort") or {}).get("biomarkers") or {}).items()}
    selected.append({
        "pid": pid,
        "label": dossier_mol.get(pid) or labels.get(pid) or None,
        "action": d.get("action"), "basis": d.get("primary_basis"), "risk": d.get("primary_risk"),
        "revisit": d.get("revisit_condition"), "rules": d.get("triggered_rule_ids"),
        "competitor_count": f.get("competitor_count"), "launch_year": f.get("launch_year"),
        "comparable": f.get("comparable"), "revenue_base": f.get("revenue_base"),
        "cohort_mode": ch.get("algebra_mode"),
        "biomarkers": bio,
        "rights_status": (rights.get(pid) or "unknown"),
        "has_dossier": pid in dossiers,
    })

# решённые программы (все) — метки через mol_labels невозможны без связи; даём pid + факт
decisions_compact = []
for pid, d in decide.items():
    f = d.get("facts", {})
    decisions_compact.append({
        "pid": pid, "action": d.get("action"), "basis": d.get("primary_basis"),
        "competitor_count": f.get("competitor_count"), "launch_year": f.get("launch_year"),
        "label": dossier_mol.get(pid),
    })

# события среза: diff.new (compact) + недоступные источники
events_new = diff.get("new", [])

# досье: evidence строкуем на сервере (клиент не должен stringify большие объекты)
def slim(d):
    d = dict(d)
    ev = d.get("evidence")
    s = json.dumps(ev, ensure_ascii=False)
    if len(s) > 60000:
        s = s[:60000] + ' … (обрезано при экспорте: полный массив — в артефактах прогона)'
    d["evidence_json"] = s
    d.pop("evidence", None)
    return d
dossiers_slim = {pid: slim(dict(d)) for pid, d in dossiers.items()}

# досье verbatim (они уже компактные json)
state = {
    "meta": {
        "run_id": run_result.get("run_id"),
        "from": diff.get("from"), "to": diff.get("to"),
        "model": run_result.get("model_status"),
        "chain_tip": run_result.get("chain_tip"),
        "loaded": "2026-12-04 17:00",
        "code": "radar-prod:20261204b",
        "generated_by": "экспортёр артефактов прогона (verbatim)",
    },
    "counts": {
        "records_a": len(ingest.get("from", {}).get("records", {}) or {}),
        "records_b": len(ingest.get("to", {}).get("records", {}) or {}),
        "diff_new": len(events_new), "diff_changed": diff.get("changed", 0),
        "programs": len(decide), "clusters": len(resolve.get("clusters", [])),
        "candidates": issue.get("candidates_count"),
    },
    "issue": {
        "selected": selected,
        "sections": sections,
        "priority_changes": issue.get("priority_changes", []),
        "unresolved_signals": issue.get("unresolved_signals", []),
        "unavailable_sources": issue.get("unavailable_sources", []),
        "honest_shortage": issue.get("honest_shortage"),
    },
    "events_new": events_new,
    "decisions": decisions_compact,
    "mol_labels": labels,
    "dossiers": dossiers_slim,
    "competitors": {
        "world_programs_count": competitors.get("world_programs_count"),
        "rf_data_available": (competitors.get("rf_data_available")),
        "gaps": competitors.get("gaps", []),
    },
    "sources": {
        "b": src_b, "a": src_a,
        "unavailable": diff.get("unavailable_sources", []),
    },
    "mechanism_status": run_result.get("mechanism_status"),
    "enrich_status": run_result.get("enrich_status"),
}
OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
print("wrote", OUT, OUT.stat().st_size, "bytes")
