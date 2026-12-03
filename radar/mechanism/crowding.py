"""M4: crowding по мишени — независимые программы II/III на те же гены/опухоль."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from radar.paths import config_dir

PHASE_23 = {"phase2", "phase3", "phase2_3"}


def load_crowding_rules(path: Path | str | None = None) -> dict[str, Any]:
    target = Path(path) if path else (config_dir() / "mechanism_rules.yml")
    if not target.exists():
        target = config_dir() / "mechanism_rules.yml"
    data = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
    rules = data.get("crowding") or {}
    for key in ("high_gt", "medium_gt", "source", "as_of"):
        if key not in rules:
            raise ValueError(f"mechanism_rules.crowding без {key}")
    return rules


def program_phases(resolve: dict[str, Any], normalized: dict[str, Any]) -> dict[str, set[str]]:
    """program_key → фазы его записей (только известные phase*)."""
    phases: dict[str, set[str]] = {}
    for rid, program in resolve.get("program_key", {}).items():
        phase = str((normalized.get(rid) or {}).get("fields", {}).get("phase") or "")
        if phase.startswith("phase"):
            phases.setdefault(program, set()).add(phase)
    return phases


def crowding(
    genes_by_program: dict[str, list[str]],
    phases_by_program: dict[str, set[str]],
    rules: dict[str, Any],
    *,
    cancer_by_program: dict[str, str] | None = None,
    cohort_by_program: dict[str, set[str]] | None = None,
) -> dict[str, dict[str, Any]]:
    """Для каждой программы: число других программ II/III с общим геном (по program_key)."""
    out: dict[str, dict[str, Any]] = {}
    for program in sorted(genes_by_program):
        genes = set(genes_by_program[program])
        phases = phases_by_program.get(program, set())
        cancer = (cancer_by_program or {}).get(program, "")
        if not genes or not (phases & PHASE_23) or (cancer_by_program is not None and not cancer):
            out[program] = {"level": "unknown", "count": None, "reason": "нет мишени/фазы II–III/опухоли"}
            continue
        count = 0
        for other in sorted(genes_by_program):
            if other == program or not (phases_by_program.get(other, set()) & PHASE_23):
                continue
            if cancer_by_program and cancer_by_program.get(program) != cancer_by_program.get(other):
                continue
            if cohort_by_program and cohort_by_program.get(program) != cohort_by_program.get(other):
                continue
            if genes & set(genes_by_program[other]):
                count += 1
        level = "high" if count > int(rules["high_gt"]) else "medium" if count > int(rules["medium_gt"]) else "low"
        out[program] = {"level": level, "count": count}
    return out
