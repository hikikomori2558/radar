"""Шаги DAG пайплайна (FIX F1.1): функции с явными входами/выходами.

Каждый шаг получает ТОЛЬКО артефакты прямых зависимостей (deps, см. DEPS в
radar/orchestrator/dag.py) + конфиг путей и возвращает канонический JSON-артефакт
(Decimal строками). Подделки (SimpleNamespace/lambda-подмена моделей) запрещены —
guard-тест.

Волна 1: реальные модули вызываются там, где они уже корректны (ingest, normalize,
resolve, calc, decide). Шаги Волн 2–4 (cohort/evidence/competitors/issue/dossier)
возвращают честный артефакт `stage="stub"` с причиной и пустыми данными — это не
подделка: статус виден в артефакте и в RunResult.stub_steps, тесты его требуют.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from radar.provenance.chain import canonical_json


@dataclass
class StepContext:
    """Контекст шага: снимки + конфиг путей (данные — только через deps)."""

    from_dir: str
    to_dir: str
    assumptions_path: str
    reference_dir: str
    calc_config: dict[str, Any]

    def config_path(self, name: str) -> str:
        """Файл конфига рядом с calc_defaults.yml (не cwd-относительный)."""
        return str(Path(self.assumptions_path).parent / name)


# --- S0..S2: реальные модули ---------------------------------------------


def step_ingest(_deps: dict[str, Any], ctx: StepContext) -> str:
    """S0: загрузка снимков + mappings + point-in-time фильтр (реальный loader)."""
    from radar.ingest.loader import load_snapshot_mapped

    def pack(snapshot_dir: str) -> dict[str, Any]:
        mapped = load_snapshot_mapped(snapshot_dir)
        return {
            "snapshot_id": mapped.snapshot_id,
            "as_of": mapped.manifest.as_of_date.isoformat(),
            "records": dict(sorted(mapped.mapped.items())),
            "dropped_future": sorted(mapped.dropped_future),
            "unavailable_sources": sorted(mapped.unavailable_sources),
        }

    payload = {"from": pack(ctx.from_dir), "to": pack(ctx.to_dir), "stage": "real"}
    return canonical_json(payload)


def step_normalize(deps: dict[str, Any], _ctx: StepContext) -> str:
    """S1: нормализация (реальные таблицы реестров) поверх артефакта ingest."""
    from radar.normalize.engine import normalize_all

    ingest = deps["ingest"]

    def pack(side: str) -> dict[str, Any]:
        normalized = normalize_all(ingest[side]["records"])
        return {
            rid: {
                "source_id": rec.source_id,
                "kind": rec.kind,
                "fields": rec.fields,
                "field_statuses": rec.field_statuses,
                "rule_log": rec.rule_log.entries,
                "provenance": rec.provenance,
                "vocabulary_refs": rec.vocabulary_refs,
                "vocabulary_unverified": sorted(rec.vocabulary_unverified),
            }
            for rid, rec in sorted(normalized.items())
        }

    payload = {"from": pack("from"), "to": pack("to"), "stage": "real"}
    return canonical_json(payload)


def step_resolve(deps: dict[str, Any], _ctx: StepContext) -> str:
    """S2: entity resolution (реальный resolve, rule-only) по целевому снимку."""
    from radar.normalize.engine import NormalizedRecord, RuleLog
    from radar.resolve.engine import resolve

    normalized = {
        rid: NormalizedRecord(
            record_id=rid,
            source_id=payload["source_id"],
            kind=payload["kind"],
            fields=payload["fields"],
            field_statuses=payload["field_statuses"],
            rule_log=RuleLog(entries=list(payload["rule_log"])),
            provenance=payload["provenance"],
            vocabulary_refs=payload.get("vocabulary_refs", {}),
            vocabulary_unverified=list(payload.get("vocabulary_unverified", [])),
        )
        for rid, payload in sorted(deps["normalize"]["to"].items())
    }
    res = resolve(normalized)
    payload = {
        "trial_key": res.trial_key,
        "clusters": res.clusters,
        "program_key": res.program_key,
        "mol_id": res.mol_id,
        "review_queue": [{"a": i.a, "b": i.b, "reason": i.reason} for i in res.review_queue],
        "edges": [{"a": e.a, "b": e.b, "rule_id": e.rule_id} for e in res.edges],
        # права — Волна 3 (F8.3, reference/patents.csv); до тех пор честно unknown
        "rights_status": "unknown",
        "stage": "real",
    }
    return canonical_json(payload)


def step_calc(deps: dict[str, Any], ctx: StepContext) -> str:
    """S7: расчёт по трём сценариям (реальный engine v2)."""
    from contracts.calc import DemandViewKind, ScenarioKind

    from radar.calc.engine import compute
    from radar.calc.inputs import load_assumptions

    values = load_assumptions(ctx.assumptions_path)
    out: dict[str, Any] = {"scenarios": {}, "stage": "real"}
    for scenario in (ScenarioKind.PESSIMISTIC, ScenarioKind.BASE, ScenarioKind.OPTIMISTIC):
        res = compute(values, scenario, DemandViewKind.COHORT, config=ctx.calc_config)
        out["scenarios"][scenario.value] = json.loads(res.result.model_dump_json())
    return canonical_json(out)


def step_decide(deps: dict[str, Any], ctx: StepContext) -> str:
    """S8: решение реальными правилами; числа facts — из calc, ключ — из resolve.

    До F5-C (Волна 2) решение строится для ОДНОЙ программы — основной по числу
    записей (детерминированный выбор); список всех программ сохраняется в артефакте,
    чтобы выпуск Волны 4 (F2) строил решения по кандидатам, а не по этой заглушке.
    """
    from collections import Counter
    from decimal import Decimal

    from contracts.calc import DemandResult
    from contracts.entities import RightsStatus

    from radar.decide.engine import DecisionInput, decide, load_rules_config

    calc = deps["calc"]
    resolve_payload = deps["resolve"]
    program_map: dict[str, str] = resolve_payload["program_key"]  # record_id → program_key
    counts = Counter(program_map.values())
    primary_program = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]

    demand = DemandResult.model_validate(calc["scenarios"]["base"])
    revenues = {
        name: Decimal(str(calc["scenarios"][name]["revenue"])) for name in ("pessimistic", "base", "optimistic")
    }
    evidence = deps["evidence"]
    inp = DecisionInput(
        program_key=primary_program,
        cohort_key=demand.cohort_key,
        demand=demand,
        evidence_comparable=str(evidence["comparable"]),
        evidence_grade=evidence["grade"],
        rights_status=RightsStatus(str(resolve_payload["rights_status"])),
        scenario_revenues=revenues,
    )
    decision = decide(inp, load_rules_config(ctx.config_path("decide_rules.yml")))
    return canonical_json(
        {
            "decision": json.loads(decision.model_dump_json()),
            "program_keys": dict(sorted(counts.items())),
            "stage": "real",
        }
    )


# --- S3..S6, S9, S10: честные заглушки с явным статусом (Волны 2–4) -------


def step_cohort(_deps: dict[str, Any], _ctx: StepContext) -> str:
    """S3/S4: извлечение когорт — Волна 2 (F4). Честный статус stub."""
    return canonical_json(
        {
            "stage": "stub",
            "reason": "F4 (секции/негации/биомаркеры/ECOG) — Волна 2; rule-LF v1 будет подключён",
            "cohorts": {},
        }
    )


def step_evidence(_deps: dict[str, Any], _ctx: StepContext) -> str:
    """S5: comparator — Волна 2 (F5-A). stub."""
    return canonical_json(
        {
            "stage": "stub",
            "reason": "F5-A структурные флаги/грейд — Волна 2",
            "comparable": "unknown",
            "grade": None,
            "comparisons": {},
        }
    )


def step_competitors(_deps: dict[str, Any], _ctx: StepContext) -> str:
    """S6: конкуренты — Волна 2 (F5-B). stub."""
    return canonical_json({"stage": "stub", "reason": "F5-B фильтр по когорте/gaps — Волна 2", "competitors": {}})


def step_issue(_deps: dict[str, Any], _ctx: StepContext) -> str:
    """S9: выпуск — Волна 4 (F2). stub."""
    return canonical_json({"stage": "stub", "reason": "F2 classify_event/содержание/отбор — Волна 4", "issue": {}})


def step_dossier(_deps: dict[str, Any], _ctx: StepContext) -> str:
    """S10: досье — Волна 4 (F2 + number-grounding). stub."""
    return canonical_json({"stage": "stub", "reason": "F2 досье/grounding — Волна 4", "dossiers": {}})


STEPS: dict[str, Any] = {
    "ingest": step_ingest,
    "normalize": step_normalize,
    "resolve": step_resolve,
    "cohort": step_cohort,
    "evidence": step_evidence,
    "competitors": step_competitors,
    "calc": step_calc,
    "decide": step_decide,
    "issue": step_issue,
    "dossier": step_dossier,
}
