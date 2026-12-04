"""S9 Issue Builder (FIX F2.1–F2.8): разделы по фазам (совмещённые — в обоих),
типы событий (слайд 10), содержание событий, группировка по программам resolve,
was из лога предыдущего прогона, лог всех кандидатов, отбор 3–5 по конфигу.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from contracts.enums import RecommendationAction

from radar.issue.events import (  # noqa: F401 — ре-экспорт событий выпуска
    SECTION_PHASE1,
    SECTION_PHASE2,
    SECTION_REG,
    SECTIONS,
    STRONG_EVENT_KINDS,
    classify_section,
    event_kind_for,
    load_previous_actions,
    record_content,
)
from radar.provenance.atomic import atomic_write_text, dumps_json

CANDIDATE_LIMIT_MIN = 3
CANDIDATE_LIMIT_MAX = 5


@dataclass
class Signal:
    """Один сигнал = одна программа (program_key), даже если записи из двух реестров."""

    program_key: str
    section: str
    events: list[dict[str, Any]]
    priority_change: dict[str, Any] | None = None  # {was, now, lowered, reason, rules}
    novelty: dict[str, Any] = field(default_factory=dict)  # M7: new_targets/new_class


@dataclass
class RadarIssue:
    from_snapshot: str
    to_snapshot: str
    sections: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    candidates_count: int = 0
    honest_shortage: bool = False
    unavailable_sources: list[str] = field(default_factory=list)
    unresolved_signals: list[dict[str, str]] = field(default_factory=list)
    selected_programs: list[str] = field(default_factory=list)
    priority_changes: list[dict[str, Any]] = field(default_factory=list)
    novelty: dict[str, Any] = field(default_factory=dict)  # M7: новизна механизма
    log_text: str = ""  # F2.6: содержимое лога кандидатов (файл пишет пайплайн из артефакта)

    def to_payload(self) -> dict[str, Any]:
        return {
            "from_snapshot": self.from_snapshot,
            "to_snapshot": self.to_snapshot,
            "sections": {k: [dict(signal) for signal in signals] for k, signals in self.sections.items()},
            "candidates_count": self.candidates_count,
            "honest_shortage": self.honest_shortage,
            "unavailable_sources": sorted(self.unavailable_sources),
            "unresolved_signals": self.unresolved_signals,
            "selected_programs": self.selected_programs,
            "priority_changes": self.priority_changes,
            "novelty": self.novelty,
        }


def build_issue(  # noqa: PLR0912, PLR0915 — проход по типам событий (ветви = правила F2)
    diff_payload: dict[str, Any],
    decisions: dict[str, dict[str, Any]],
    resolve_payload: dict[str, Any],
    normalize_to: dict[str, Any],
    *,
    previous_log_path: str | None = None,
    log_path: str | None = None,  # прямой вызов пишет файл; шаг — только log_text (пайплайн материализует)
    selection: dict[str, Any],
    novelty: dict[str, Any] | None = None,
) -> RadarIssue:
    """F2.4: выпуск = группировка событий по ПРОГРАММАМ из resolve (не пустые словари)."""
    program_of_record: dict[str, str] = resolve_payload["program_key"]
    mol_of_record: dict[str, str] = dict(resolve_payload["mol_id"])
    # mol_id → program_key (первая запись в сортировке — детерминированно): для reg-событий
    mol_program: dict[str, str] = {}
    for rid in sorted(program_of_record):
        mol_program.setdefault(mol_of_record.get(rid, ""), program_of_record[rid])
    mol_id_reg: dict[str, str] = dict(resolve_payload.get("mol_id_reg", {}))
    mol_labels: dict[str, str] = dict(resolve_payload.get("mol_labels", {}))
    prev_actions = load_previous_actions(previous_log_path)

    issue = RadarIssue(from_snapshot=str(diff_payload["from"]), to_snapshot=str(diff_payload["to"]))
    issue.novelty = novelty or {}
    novelty_programs = issue.novelty.get("programs", {}) if issue.novelty else {}
    issue.unavailable_sources = list(diff_payload.get("unavailable_sources", []))
    sections: dict[str, list[dict[str, Any]]] = {name: [] for name in SECTIONS}
    program_events: dict[str, list[dict[str, Any]]] = {}
    unresolved_signals: list[dict[str, str]] = []

    def program_for(rid: str, mol_id: str | None) -> str | None:
        if rid in program_of_record:
            return program_of_record[rid]
        if mol_id is not None:
            return mol_program.get(mol_id)  # рег-событие → программа с той же молекулой
        return None

    def add_event(  # noqa: PLR0917 — параметры события читаются как данные записи
        rid: str, mol_id: str | None, kind: str, event_kind: str, was: Any, now: Any
    ) -> None:
        program = program_for(rid, mol_id)
        record = normalize_to.get(rid)
        content = record_content(record, mol_labels.get(mol_id or ""), mol_id)
        phase = content["phase"]
        event = {"event_kind": event_kind, "record_id": rid, "was": was, "now": now, **content}
        if program is None:
            unresolved_signals.append({"record_id": rid, "reason": f"программа не определена ({event_kind})"})
            return
        program_events.setdefault(program, []).append(event)
        _ = phase  # фаза события уже в content

    # новые записи trials (F2.2: новый протокол)
    for item in diff_payload.get("new", []):
        rid, mol_id = item["record_id"], mol_of_record.get(item["record_id"])
        phase = (normalize_to.get(rid) or {}).get("fields", {}).get("phase")
        add_event(
            rid, mol_id, "trial", event_kind_for("trial", phase, is_new=True, was=None, now=None), None, "новая запись"
        )

    # изменения по полям (статус-переходы, фазы, enrollment…)
    for change in diff_payload.get("changed", []):
        rid = change["record_id"]
        mol_id = mol_of_record.get(rid)
        phase = (normalize_to.get(rid) or {}).get("fields", {}).get("phase")
        for _field_name, values in sorted(change.get("fields", {}).items()):
            event_kind = event_kind_for(
                change.get("kind", "trial"), phase, is_new=False, was=values["a"], now=values["b"]
            )
            add_event(rid, mol_id, change.get("kind", "trial"), event_kind, values["a"], values["b"])

    # впервые опубликованные результаты (F2.2: промежуточные/итоговые)
    for rid in diff_payload.get("results_appeared", []):
        mol_id = mol_of_record.get(rid)
        add_event(rid, mol_id, "trial", "phase2_interim_results", None, "результаты опубликованы")

    # reg-события: новые и изменившие action (F2.8)
    for item in diff_payload.get("reg_events", []):
        rid = item["record_id"]
        mol_id = mol_id_reg.get(rid)
        record = normalize_to.get(rid)
        action = (record or {}).get("fields", {}).get("action")
        add_event(rid, mol_id, "reg_event", str(action or "reg_event"), None, action)

    # группировка: один сигнал = одна программа; раздел = классификация первого события
    signals_by_program: dict[str, Signal] = {}
    for program, events in sorted(program_events.items()):
        first_kind = events[0]["event_kind"]
        is_reg = first_kind.startswith(("approval", "refusal", "withdrawal", "submission", "reg_event"))
        sections_for_event = classify_section("reg_event" if is_reg else "trial", str(events[0]["phase"]))
        signal = Signal(program_key=program, section=sections_for_event[0], events=events)
        signal.novelty = novelty_programs.get(program, {})
        signals_by_program[program] = signal
        decision = decisions.get(program)
        was = prev_actions.get(program)
        now = decision["action"] if decision else None
        lowered = bool(was and now and _rank(now) > _rank(was))
        signal.priority_change = {
            "was": was,
            "now": now,
            "lowered": lowered,
            "first_snapshot": was is None,
            "reason": (decision or {}).get("primary_basis"),
            "rules": (decision or {}).get("triggered_rule_ids", []),
        }
        if lowered:
            issue.priority_changes.append(
                {"program_key": program, "was": was, "now": now, "reason": signal.priority_change["reason"]}
            )
        for section in sections_for_event:
            entries: list[dict[str, Any]] = sections.setdefault(section, [])
            entries.append(
                {
                    "program_key": signal.program_key,
                    "section": signal.section,
                    "events": signal.events,
                    "priority_change": signal.priority_change,
                    "novelty": signal.novelty,
                }
            )

    # F2.7 отбор: score = weights[strong_event|priority_lowered|other], детерминированно
    weights = selection.get("weights", {})
    w_strong = int(weights.get("strong_event", 2))
    w_lowered = int(weights.get("priority_lowered", 3))
    w_other = int(weights.get("other", 1))
    w_novelty = int(weights.get("novelty", 2))
    ranked = []
    for program, signal in signals_by_program.items():
        strong = any(e["event_kind"] in STRONG_EVENT_KINDS for e in signal.events)
        score = w_strong if strong else w_other
        if signal.priority_change and signal.priority_change.get("lowered"):
            score += w_lowered
        if signal.novelty.get("new_targets") or signal.novelty.get("new_class"):
            score += w_novelty
        ranked.append((-score, program))
    ranked.sort()
    max_candidates = int(selection.get("max_candidates", CANDIDATE_LIMIT_MAX))
    min_candidates = int(selection.get("min_candidates", CANDIDATE_LIMIT_MIN))
    selected = [program for _score, program in ranked[:max_candidates]]

    for name in SECTIONS:
        sections[name] = [entry for entry in sections[name] if entry["program_key"] in selected]
    issue.sections = sections
    issue.candidates_count = len(selected)
    issue.honest_shortage = len(selected) < min_candidates
    issue.selected_programs = selected
    issue.unresolved_signals = unresolved_signals

    # F2.6: лог ВСЕХ кандидатов (rank по score), in_issue — реальное попадание
    lines = []
    for rank, (_neg_score, program) in enumerate(sorted(ranked), start=1):
        decision = decisions.get(program)
        lines.append(
            dumps_json(
                {
                    "program_key": program,
                    "as_of": issue.to_snapshot,
                    "action": (decision or {}).get("action"),
                    "in_issue": program in selected,
                    "rank": rank,
                }
            )
        )
    issue.log_text = "\n".join(lines) + ("\n" if lines else "")
    if log_path:
        atomic_write_text(Path(log_path), issue.log_text)
    return issue


def _rank(action: str | None) -> int:
    order = {"develop": 0, "license": 1, "manufacture": 2, "watch": 3, "deprioritize": 4}
    return order.get(action or "", 3)


def action_rank(action: RecommendationAction) -> int:
    return _rank(action.value)


def priority_lowered(before: RecommendationAction, after: RecommendationAction) -> bool:
    return _rank(after.value) > _rank(before.value)
