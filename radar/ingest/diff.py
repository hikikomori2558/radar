"""Diff двух снимков (МП §7 п.4, КС слайд 10): события, изменившие картину.

Детерминирован: стабильные сортировки по ключам; JSON-выход байт-в-байт повторяем.
Diff работает на промежуточных записях (после mappings) — сравнение по именованным полям.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from radar.ingest.loader import MappedSnapshot

# Поля, по которым отслеживаются события (маппинг-имена, единые для всех источников).
# F8.2: добавлены eligibility/даты/конечные точки/интервенции/дизайн — правка
# протокола не должна проходить незамеченной.
TRACKED_FIELDS = (
    "phase",
    "status",
    "action",  # F2.8: смена статуса reg-события (submission → approval) — событие
    "status_reason",
    "enrollment",
    "sponsor",
    "conditions",
    "endpoints_text",
    "eligibility",
    "start_date",
    "primary_completion_date",
    "completion_date",
    "primary_endpoints",
    "secondary_endpoints",
    "interventions",
    "allocation",
    "masking",
    "arms_count",
)
STATUS_FIELD = "status"
RESULTS_POSTED_FIELD = "results_posted"
ELIGIBILITY_FIELD = "eligibility"


@dataclass
class RecordChange:
    record_id: str
    source_id: str
    kind: str
    changed_fields: dict[str, dict[str, Any]] = field(default_factory=dict)  # поле: {a, b}


@dataclass
class SnapshotDiff:
    from_snapshot: str
    to_snapshot: str
    new: list[dict[str, Any]] = field(default_factory=list)  # {record_id, source_id, kind}
    disappeared: list[dict[str, Any]] = field(default_factory=list)
    changed: list[RecordChange] = field(default_factory=list)
    status_transitions: list[dict[str, str]] = field(default_factory=list)  # {record_id, from, to}
    reg_events: list[dict[str, Any]] = field(default_factory=list)  # новые kind=reg_event
    results_appeared: list[str] = field(default_factory=list)  # record_id с впервые появившимся результатом
    eligibility_amended: list[str] = field(default_factory=list)  # ELIGIBILITY_AMENDED: правка критериев
    unavailable_sources: list[str] = field(default_factory=list)  # снимок B: недоступные источники

    def to_payload(self) -> dict[str, Any]:
        """Тот же payload, что to_json(), но как dict (для артефакта шага diff)."""
        payload: dict[str, Any] = {
            "from": self.from_snapshot,
            "to": self.to_snapshot,
            "new": sorted(self.new, key=lambda x: (x["kind"], x["record_id"])),
            "disappeared": sorted(self.disappeared, key=lambda x: (x["kind"], x["record_id"])),
            "changed": [
                {
                    "record_id": c.record_id,
                    "source_id": c.source_id,
                    "kind": c.kind,
                    "fields": {k: c.changed_fields[k] for k in sorted(c.changed_fields)},
                }
                for c in sorted(self.changed, key=lambda c: c.record_id)
            ],
            "status_transitions": sorted(self.status_transitions, key=lambda x: x["record_id"]),
            "reg_events": sorted(self.reg_events, key=lambda x: x["record_id"]),
            "results_appeared": sorted(self.results_appeared),
            "eligibility_amended": sorted(self.eligibility_amended),
            "unavailable_sources": sorted(self.unavailable_sources),
        }
        return payload

    def to_json(self) -> str:
        payload = {
            "from": self.from_snapshot,
            "to": self.to_snapshot,
            "new": sorted(self.new, key=lambda x: (x["kind"], x["record_id"])),
            "disappeared": sorted(self.disappeared, key=lambda x: (x["kind"], x["record_id"])),
            "changed": [
                {
                    "record_id": c.record_id,
                    "source_id": c.source_id,
                    "kind": c.kind,
                    "fields": {k: c.changed_fields[k] for k in sorted(c.changed_fields)},
                }
                for c in sorted(self.changed, key=lambda c: c.record_id)
            ],
            "status_transitions": sorted(self.status_transitions, key=lambda x: x["record_id"]),
            "reg_events": sorted(self.reg_events, key=lambda x: x["record_id"]),
            "results_appeared": sorted(self.results_appeared),
            "eligibility_amended": sorted(self.eligibility_amended),
            "unavailable_sources": sorted(self.unavailable_sources),
        }
        return json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2)


def diff_mapped(a: MappedSnapshot, b: MappedSnapshot) -> SnapshotDiff:
    """Diff промежуточных записей двух снимков. Повтор registries обрабатывается в S2 (П6) —
    здесь учитывается каждая ЗАПИСЬ, группировка по программам позже."""
    diff = SnapshotDiff(from_snapshot=a.snapshot_id, to_snapshot=b.snapshot_id)
    diff.unavailable_sources = list(b.unavailable_sources)

    a_ids = set(a.mapped.keys())
    b_ids = set(b.mapped.keys())

    for rid in sorted(b_ids - a_ids):
        rec = b.mapped[rid]
        item = {"record_id": rid, "source_id": rec["source_id"], "kind": rec["kind"]}
        if rec["kind"] == "reg_event":
            diff.reg_events.append(item)
        else:
            diff.new.append(item)

    for rid in sorted(a_ids - b_ids):
        rec = a.mapped[rid]
        diff.disappeared.append({"record_id": rid, "source_id": rec["source_id"], "kind": rec["kind"]})

    for rid in sorted(a_ids & b_ids):
        rec_a, rec_b = a.mapped[rid], b.mapped[rid]
        changed: dict[str, dict[str, Any]] = {}
        for fname in TRACKED_FIELDS:
            va, vb = rec_a.get(fname), rec_b.get(fname)
            # None-переходы фиксируются явно (ревью omni_review Ф1): исчезновение
            # и появление поля — не молчаливая потеря, а изменение.
            if va is None and vb is None:
                continue
            if va == vb:
                continue
            changed[fname] = {"a": va, "b": vb}
        va_res, vb_res = rec_a.get(RESULTS_POSTED_FIELD), rec_b.get(RESULTS_POSTED_FIELD)
        if va_res is None and vb_res is not None:
            diff.results_appeared.append(rid)
        if changed:
            diff.changed.append(
                RecordChange(record_id=rid, source_id=rec_b["source_id"], kind=rec_b["kind"], changed_fields=changed)
            )
        if ELIGIBILITY_FIELD in changed:
            diff.eligibility_amended.append(rid)
        if STATUS_FIELD in changed:
            diff.status_transitions.append(
                {"record_id": rid, "from": str(changed[STATUS_FIELD]["a"]), "to": str(changed[STATUS_FIELD]["b"])}
            )

    return diff
