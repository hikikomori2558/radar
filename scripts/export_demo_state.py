"""Экспортёр реального состояния радара для UI (data/state.json). Читает артефакты прогона verbatim.

Пути передаются флагами — зашитых путей боевого сервера нет. meta.loaded — время экспорта,
meta.code — метка кода/образа (RADAR_CODE_REF); источники — манифесты срезов A и B из прогона.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

DEFAULT_SNAPSHOTS = Path(__file__).resolve().parents[1] / "data" / "snapshots"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Экспортёр артефактов прогона RADAR в data/state.json для демо-интерфейса")
    ap.add_argument("--run-dir", required=True, help="каталог артефактов прогона (steps/, run_result.json)")
    ap.add_argument("--out", required=True, help="путь результата state.json")
    ap.add_argument(
        "--snapshots-dir",
        default=str(DEFAULT_SNAPSHOTS),
        help="каталог срезов: манифесты источников для дат A и B из steps/diff.json",
    )
    ap.add_argument(
        "--code-ref",
        default=os.environ.get("RADAR_CODE_REF", "unknown"),
        help="метка кода/образа в meta.code (или переменная RADAR_CODE_REF)",
    )
    ap.add_argument(
        "--loaded",
        default="",
        help="метка времени загрузки в meta.loaded, 'YYYY-MM-DD HH:MM' (по умолчанию — сейчас, UTC)",
    )
    return ap.parse_args(argv)


def _load(path: Path) -> Any:
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def _sources(manifest_path: Path) -> dict[str, dict[str, Any]]:
    """Источники одного среза: статус, счётчик, способ получения, sha256 — verbatim из манифеста."""
    if not manifest_path.is_file():
        raise FileNotFoundError(f"манифест среза не найден: {manifest_path}")
    manifest = _load(manifest_path)
    return {
        s["source_id"]: {
            "status": s["status"],
            "count": s["record_count"],
            "how": s.get("how_obtained", ""),
            "sha": s.get("file_sha256", ""),
        }
        for s in manifest["sources"]
    }


def build_state(run_dir: Path, snapshots_dir: Path, *, code_ref: str, loaded: str) -> dict[str, Any]:
    """Собрать state.json из артефактов прогона: каждое число — verbatim, без пересчёта."""
    steps = run_dir / "steps"
    run_result = _load(run_dir / "run_result.json")
    issue_all = _load(steps / "issue.json")
    issue = issue_all["issue"]
    diff = _load(steps / "diff.json")
    resolve = _load(steps / "resolve.json")
    decide = _load(steps / "decide.json")["decisions"]
    cohort = _load(steps / "cohort.json")
    competitors = _load(steps / "competitors.json")
    ingest = _load(steps / "ingest.json")
    dossiers = _load(steps / "dossier.json")["dossiers"]
    _load(steps / "mechanism.json")  # артефакт механизма обязателен, в state идёт только статус

    labels = resolve.get("mol_labels") or {}
    rights = resolve.get("rights_status") or {}

    # источники: манифесты срезов A и B (реальные статусы/счётчики), даты — из diff прогона
    src_b = _sources(snapshots_dir / str(diff.get("to")) / "manifest.json")
    src_a = _sources(snapshots_dir / str(diff.get("from")) / "manifest.json")

    # выпуск: секции с событиями (verbatim, компактно)
    sections = []
    for kind, groups in issue["sections"].items():
        items = [
            {
                "record_id": e.get("record_id"),
                "event_kind": e.get("event_kind"),
                "molecule": (e.get("molecule") or {}).get("label"),
                "mol_id": (e.get("molecule") or {}).get("mol_id"),
                "phase": e.get("phase"),
                "region": e.get("region"),
                "indication": e.get("indication"),
                "was": e.get("was"),
                "now": e.get("now"),
                "dates": e.get("dates"),
                "source_ids": e.get("source_ids"),
                "group_title": g.get("title") or g.get("label") or None,
            }
            for g in groups
            for e in g.get("events", [])
        ]
        sections.append({"kind": kind, "count": len(items), "events": items})

    # выбранные программы (реальный топ выпуска) с метками из досье где есть
    dossier_mol = {pid: (d.get("molecule") or None) for pid, d in dossiers.items()}
    selected = []
    for pid in issue["selected_programs"]:
        d = decide.get(pid, {})
        f = d.get("facts", {})
        ch = (cohort.get("cohorts") or {}).get(pid, {})
        bio = {k: (v or {}).get("status") for k, v in ((ch.get("cohort") or {}).get("biomarkers") or {}).items()}
        selected.append(
            {
                "pid": pid,
                "label": dossier_mol.get(pid) or labels.get(pid) or None,
                "action": d.get("action"),
                "basis": d.get("primary_basis"),
                "risk": d.get("primary_risk"),
                "revisit": d.get("revisit_condition"),
                "rules": d.get("triggered_rule_ids"),
                "competitor_count": f.get("competitor_count"),
                "launch_year": f.get("launch_year"),
                "comparable": f.get("comparable"),
                "revenue_base": f.get("revenue_base"),
                "cohort_mode": ch.get("algebra_mode"),
                "biomarkers": bio,
                "rights_status": (rights.get(pid) or "unknown"),
                "has_dossier": pid in dossiers,
            }
        )

    # решённые программы (все) — метки через mol_labels невозможны без связи; даём pid + факт
    decisions_compact = []
    for pid, d in decide.items():
        f = d.get("facts", {})
        decisions_compact.append(
            {
                "pid": pid,
                "action": d.get("action"),
                "basis": d.get("primary_basis"),
                "competitor_count": f.get("competitor_count"),
                "launch_year": f.get("launch_year"),
                "label": dossier_mol.get(pid),
            }
        )

    # события среза: diff.new (compact) + недоступные источники
    events_new = diff.get("new", [])

    # досье: evidence строкуем на сервере (клиент не должен stringify большие объекты)
    def slim(d: dict[str, Any]) -> dict[str, Any]:
        d = dict(d)
        ev = d.get("evidence")
        s = json.dumps(ev, ensure_ascii=False)
        if len(s) > 60000:
            s = s[:60000] + " … (обрезано при экспорте: полный массив — в артефактах прогона)"
        d["evidence_json"] = s
        d.pop("evidence", None)
        return d

    dossiers_slim = {pid: slim(dict(d)) for pid, d in dossiers.items()}

    # досье verbatim (они уже компактные json)
    return {
        "meta": {
            "run_id": run_result.get("run_id"),
            "from": diff.get("from"),
            "to": diff.get("to"),
            "model": run_result.get("model_status"),
            "chain_tip": run_result.get("chain_tip"),
            "loaded": loaded,
            "code": code_ref,
            "generated_by": "экспортёр артефактов прогона (verbatim)",
        },
        "counts": {
            "records_a": len(ingest.get("from", {}).get("records", {}) or {}),
            "records_b": len(ingest.get("to", {}).get("records", {}) or {}),
            "diff_new": len(events_new),
            "diff_changed": diff.get("changed", 0),
            "programs": len(decide),
            "clusters": len(resolve.get("clusters", [])),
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
            "b": src_b,
            "a": src_a,
            "unavailable": diff.get("unavailable_sources", []),
        },
        "mechanism_status": run_result.get("mechanism_status"),
        "enrich_status": run_result.get("enrich_status"),
    }


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    loaded = args.loaded or datetime.now(UTC).strftime("%Y-%m-%d %H:%M")
    try:
        state = build_state(Path(args.run_dir), Path(args.snapshots_dir), code_ref=args.code_ref, loaded=loaded)
    except (OSError, KeyError, TypeError, ValueError) as exc:
        # нет артефакта/манифеста, битый JSON, неполный прогон — отчётливый отказ вместо трейсбека
        print(f"ошибка экспорта: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    print("wrote", out, out.stat().st_size, "bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
