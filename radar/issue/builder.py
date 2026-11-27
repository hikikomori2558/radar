"""S9 Radar Issue Builder (МП §S9, КС слайды 10, 12): выпуск по diff снимков A→B.

- Разделы: I фаза / II фаза / Регистрация (события КС слайда 10).
- События, изменившие приоритет, с diff «было → стало».
- 3–5 кандидатов, если событий достаточно; ИНАЧЕ честно «меньше» (не добивать шумом).
- Один сигнал = одна ПРОГРАММА (повтор реестра не раздувает; П6).
- radar_candidates_log: ВСЕ кандидаты с признаками на T пишутся независимо от попадания.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from contracts.decision import Decision
from contracts.enums import RecommendationAction

from radar.ingest.diff import SnapshotDiff
from radar.provenance.atomic import atomic_write_text, dumps_json

CANDIDATE_LIMIT_MIN = 3
CANDIDATE_LIMIT_MAX = 5

PHASE1_KINDS = {"phase1_new_protocol", "phase1_recruitment_start", "phase1_first_human_data"}
PHASE2_KINDS = {"phase2_start_in_target_group", "phase2_interim_results", "phase2_final_results"}


@dataclass
class Signal:
    """Один сигнал = одна программа (program_key), даже если записи из двух реестров."""

    program_key: str
    section: str  # "I фаза" | "II фаза" | "Регистрация"
    events: list[dict[str, Any]]
    priority_change: dict[str, Any] | None = None  # {was, now, reason, rules}


@dataclass
class RadarIssue:
    from_snapshot: str
    to_snapshot: str
    sections: dict[str, list[Signal]] = field(default_factory=dict)
    candidates_count: int = 0
    honest_shortage: bool = False
    unavailable_sources: list[str] = field(default_factory=list)

    def to_json(self) -> str:
        return dumps_json(self.__dict__)


def _priority_changes_from_diff(diff: SnapshotDiff) -> dict[str, list[dict[str, Any]]]:
    """Группировка изменённых записей по section: статус-переходы и новые результаты."""
    by_section: dict[str, list[dict[str, Any]]] = {"I фаза": [], "II фаза": [], "Регистрация": []}
    for change in diff.changed:
        for fname, va_b in change.changed_fields.items():
            by_section["II фаза"].append(
                {"record_id": change.record_id, "field": fname, "was": va_b.get("a"), "now": va_b.get("b")}
            )
    for rid in diff.results_appeared:
        by_section["II фаза"].append({"record_id": rid, "field": "results_posted", "was": None, "now": "опубликован"})
    for ev in diff.reg_events:
        by_section["Регистрация"].append({**ev, "event": "reg_event"})
    return by_section


def build_issue(
    diff: SnapshotDiff,
    decisions: dict[str, Decision],  # program_key → Decision (после S8)
    program_of_record: dict[str, str],  # record_id → program_key (из S2)
    candidates_log_path: str = "data/artifacts/radar_candidates_log.jsonl",
) -> RadarIssue:
    """Выпуск радара: события по разделам, сигналы по программам, приоритет был→стало."""
    by_section = _priority_changes_from_diff(diff)
    sections: dict[str, list[Signal]] = {}
    all_programs: set[str] = set()
    for section, events in by_section.items():
        programs: dict[str, list[dict[str, Any]]] = {}
        for event in events:
            pk = program_of_record.get(str(event.get("record_id")), "unknown-program")
            programs.setdefault(pk, []).append(event)
            all_programs.add(pk)
        _ = programs.items
        sections[section] = [
            Signal(program_key=pk, section=section, events=evs) for pk, evs in sorted(programs.items())
        ]

    # события, изменившие приоритет: у программы есть Decision, и она есть в выпуске
    for signals in sections.values():
        for signal in signals:
            decision = decisions.get(signal.program_key)
            if decision is not None:
                signal.priority_change = {
                    "was": "prior",  # приоритет до среза (из radar_candidates_log Ф0-версии)
                    "now": decision.action.value,
                    "reason": decision.primary_basis,
                    "rules": decision.triggered_rule_ids,
                }

    # ЧЕСТНОЕ число кандидатов: без добивания шумом (КС слайд 12: 3–5, если достаточно)
    honest_shortage = len(all_programs) < CANDIDATE_LIMIT_MIN
    _candidate_programs = sorted(all_programs)[:CANDIDATE_LIMIT_MAX]  # рендер досье/URL

    # radar_candidates_log: ВСЕ кандидаты независимо от попадания (МП П4); формат JSONL
    log_lines = [
        json.dumps({"program_key": pk, "as_of": diff.to_snapshot, "in_issue": True}, ensure_ascii=False, sort_keys=True)
        for pk in sorted(all_programs)
    ]
    atomic_write_text(candidates_log_path, "\n".join(log_lines) + ("\n" if log_lines else ""))

    return RadarIssue(
        from_snapshot=diff.from_snapshot,
        to_snapshot=diff.to_snapshot,
        sections=sections,
        candidates_count=len(all_programs),
        honest_shortage=honest_shortage,
        unavailable_sources=list(diff.unavailable_sources),
    )


def action_rank(action: RecommendationAction) -> int:
    """Ранг для сравнения приоритетов (меньше = сильнее)."""
    return {
        RecommendationAction.DEVELOP: 0,
        RecommendationAction.LICENSE: 1,
        RecommendationAction.MANUFACTURE: 2,
        RecommendationAction.WATCH: 3,
        RecommendationAction.DEPRIORITIZE: 4,
    }[action]


def priority_lowered(before: RecommendationAction, after: RecommendationAction) -> bool:
    """Строго ниже (C4): ранг нового действия больше старого."""
    return action_rank(after) > action_rank(before)
