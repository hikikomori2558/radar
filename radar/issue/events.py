"""События выпуска (F2.1–F2.3, F2.5): классификация разделов, типы, содержание.

Разделы — по нормализованной фазе (совмещённые 1/2 и 2/3 — в ОБОИХ с исходной
меткой); типы — TrialEventKind/RegEventKind (КС слайд 10); содержание — molecule,
indication, region, phase, source_ids, три даты.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

SECTION_PHASE1 = "I фаза"
SECTION_PHASE2 = "II фаза"
SECTION_REG = "Регистрация"
SECTIONS = (SECTION_PHASE1, SECTION_PHASE2, SECTION_REG)

PHASE1_CODES = {"phase1", "early_phase1"}
PHASE2_CODES = {"phase2", "phase2_3"}
COMBINED_CODES = {"phase1_2", "phase2_3"}
# F2.1 (буквально): phase1_2 → I фаза И II фаза; phase2_3 → II фаза (с исходной меткой)
STRONG_EVENT_KINDS = {"phase1_new_protocol", "phase2_start_in_target_group", "reg_event"}

REGION_BY_SOURCE = {"fda": "US", "purple_book": "US", "pmda": "JP", "nmpa": "CN", "jprn": "JP", "jrct": "JP"}


def classify_section(kind: str, phase: str | None) -> list[str]:
    """F2.1: раздел(ы) события; совмещённая фаза видна в обоих разделах."""
    if kind == "reg_event":
        return [SECTION_REG]
    sections: list[str] = []
    if phase in PHASE1_CODES:
        sections.append(SECTION_PHASE1)
    if phase in PHASE2_CODES or phase in COMBINED_CODES:
        sections.append(SECTION_PHASE2)
    if phase in COMBINED_CODES and SECTION_PHASE1 not in sections:
        sections.insert(0, SECTION_PHASE1)
    return sections or [SECTION_PHASE2]


def event_kind_for(kind: str, phase: str | None, *, is_new: bool, was: Any, now: Any) -> str:
    """F2.2: детерминированный тип события (слайд 10)."""
    if kind == "reg_event":
        return str(now or "reg_event")  # RegEventKind: approval/refusal/withdrawal/…
    if is_new:
        return "phase1_new_protocol" if phase in PHASE1_CODES else "phase2_start_in_target_group"
    if str(was) == "planned" and str(now) == "recruiting":
        return "phase1_recruitment_start"
    if now is not None and str(now) != str(was):
        return "phase2_final_results" if phase in PHASE2_CODES else "phase2_start_in_target_group"
    return "phase2_interim_results"


def record_content(record: dict[str, Any] | None, mol_label: str | None, mol_id: str | None) -> dict[str, Any]:
    """F2.3: содержание события из нормализованной записи + провенанс (три даты)."""
    fields = (record or {}).get("fields", {})
    prov = (record or {}).get("provenance", {})
    source_id = (record or {}).get("source_id") or prov.get("source_id", "")
    return {
        "molecule": {"label": mol_label, "mol_id": mol_id},
        "indication": (fields.get("conditions") or [None])[0]
        if fields.get("conditions")
        else fields.get("indication"),
        "region": REGION_BY_SOURCE.get(source_id, ""),
        "phase": fields.get("phase"),
        "source_ids": [{"source_id": source_id, "record_locator": prov.get("record_locator", "")}],
        "dates": {
            "event_date": prov.get("event_date"),
            "publication_date": prov.get("publication_date"),
            "ingest_date": prov.get("ingest_date"),
        },
    }


def load_previous_actions(previous_log_path: str | None) -> dict[str, str]:
    """F2.5: program_key → action из лога ПРЕДЫДУЩЕГО прогона (явный путь)."""
    if not previous_log_path:
        return {}
    path = Path(previous_log_path)
    if not path.exists():
        return {}
    actions: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        entry = json.loads(line)
        if entry.get("action"):
            actions[str(entry["program_key"])] = str(entry["action"])
    return actions
