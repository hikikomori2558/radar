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
from collections import Counter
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


def step_resolve(deps: dict[str, Any], ctx: StepContext) -> str:
    """S2: entity resolution (реальный resolve, rule-only) по целевому снимку."""
    from radar.normalize.engine import NormalizedRecord, RuleLog
    from radar.resolve.engine import resolve
    from radar.resolve.molecules import MoleculeIndex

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
    res = resolve(normalized, molecule_index=MoleculeIndex.load(ctx.reference_dir))
    from radar.evidence.rights import gaps as rights_gaps
    from radar.evidence.rights import load_rights

    rights = load_rights(ctx.reference_dir)
    trials_total = max(len(res.trial_key), 1)
    payload = {
        "trial_key": res.trial_key,
        "clusters": res.clusters,
        "program_key": res.program_key,
        "mol_id": res.mol_id,
        "unresolved": res.unresolved,
        "share_unresolved": round(len(res.unresolved) / trials_total, 4),
        "trial_key_history": res.trial_key_history,
        "review_queue": [{"a": i.a, "b": i.b, "reason": i.reason} for i in res.review_queue],
        "edges": [{"a": e.a, "b": e.b, "rule_id": e.rule_id} for e in res.edges],
        # F5.13/F5.10: права по справочнику патентов (нет справочника → честно unknown)
        "rights_status": {mol: rights.status_of(mol).value for mol in sorted({res.mol_id[r] for r in res.mol_id})},
        "rights_owner_available": {
            mol: rights.owner_available(mol) for mol in sorted({res.mol_id[r] for r in res.mol_id})
        },
        "rights_gaps": rights_gaps(rights),
        "stage": "real",
    }
    return canonical_json(payload)


def step_calc(deps: dict[str, Any], ctx: StepContext) -> str:
    """S7: расчёт по трём сценариям (реальный engine v2); eligible — из листьев (F3.8)."""
    from contracts.calc import DemandViewKind, ScenarioKind

    from radar.calc.engine import compute
    from radar.calc.inputs import load_assumptions

    values = load_assumptions(ctx.assumptions_path)
    cohort = deps["cohort"]
    eligible: int | None = cohort["eligible"]
    upper = cohort["eligible_source"] == "leaves-upper"
    out: dict[str, Any] = {
        "scenarios": {},
        "eligible_source": cohort["eligible_source"],
        "stage": "real",
    }
    for scenario in (ScenarioKind.PESSIMISTIC, ScenarioKind.BASE, ScenarioKind.OPTIMISTIC):
        res = compute(
            values,
            scenario,
            DemandViewKind.COHORT,
            config=ctx.calc_config,
            eligible_override=eligible,
            eligible_is_upper_bound=upper,
        )
        out["scenarios"][scenario.value] = json.loads(res.result.model_dump_json())
        out["eligible_source"] = res.derived.get("eligible_source", out["eligible_source"])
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
    from contracts.enums import Comparable

    from radar.decide.engine import DecisionInput, decide, load_company_profile, load_rules_config

    calc = deps["calc"]
    resolve_payload = deps["resolve"]
    program_map: dict[str, str] = resolve_payload["program_key"]  # record_id → program_key
    counts = Counter(program_map.values())
    primary_program = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
    # молекула основной программы + права по справочнику (F5.13/W3-5)
    mol_ids = {resolve_payload["mol_id"][rid] for rid, pk in program_map.items() if pk == primary_program}
    primary_mol = sorted(mol_ids)[0] if mol_ids else None
    rights_status = RightsStatus(str(resolve_payload["rights_status"].get(primary_mol, "unknown")))
    owner_available = resolve_payload["rights_owner_available"].get(primary_mol)

    demand = DemandResult.model_validate(calc["scenarios"]["base"])
    revenues = {
        name: Decimal(str(calc["scenarios"][name]["revenue"])) for name in ("pessimistic", "base", "optimistic")
    }
    evidence = deps["evidence"]
    competitors = deps["competitors"]
    cohort_payload = deps["cohort"]
    cohort_key = str(cohort_payload["cohort"]["cohort_key"])
    # База решателя (F5.16) — base-значения допущений; профиль — из записи открытия (W2-4)
    from contracts.calc import ScenarioKind as _Scenario

    from radar.calc.inputs import load_assumptions, value_for

    values = load_assumptions(ctx.assumptions_path)
    inp = DecisionInput(
        program_key=primary_program,
        cohort_key=cohort_key,
        demand=demand,
        evidence_comparable=Comparable(str(evidence["comparable"])),
        evidence_grade=evidence["grade"],
        rights_status=rights_status,
        rights_owner_available=owner_available,
        scenario_revenues=revenues,
        competitor_count=int(competitors["world_programs_count"]),
        company_profile=load_company_profile(),
        price_per_pack_base=value_for(values["price_per_pack"], _Scenario.BASE),
        prescribing_share_base=value_for(values["prescribing_share"], _Scenario.BASE),
    )
    decision = decide(inp, load_rules_config(ctx.config_path("decide_rules.yml")))
    return canonical_json(
        {
            "decision": json.loads(decision.model_dump_json()),
            "program_keys": dict(sorted(counts.items())),
            "stage": "real",
        }
    )


# --- S3..S6: реальные шаги Волны 2 --------------------------------------


def _primary_program(resolve_payload: dict[str, Any]) -> str:
    """Основная программа прогона: больше всего записей, ничьи — лексикографически."""
    counts: Counter[str] = Counter(resolve_payload["program_key"].values())
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return str(ranked[0][0])


def _program_trials(
    normalize_payload: dict[str, Any], resolve_payload: dict[str, Any], program: str
) -> list[tuple[str, dict[str, Any]]]:
    return [
        (rid, payload)
        for rid, payload in sorted(normalize_payload["to"].items())
        if payload["kind"] == "trial" and resolve_payload["program_key"].get(rid) == program
    ]


def step_cohort(deps: dict[str, Any], ctx: StepContext) -> str:
    """S3: rule-LF извлечение когорты основной программы (F4).

    Текст критериев — самый длинный eligibility среди исследований программы
    (детерминированно; какой record_id выбран — пишется в артефакт). Пустой текст —
    честные UNKNOWN, а не догадка.
    """
    from contracts.base import Provenance

    from radar.cohort.extractor import extract_cohort
    from radar.evidence.competitors import ReferenceUnavailableError

    resolve_payload = deps["resolve"]
    program = _primary_program(resolve_payload)
    trials = _program_trials(deps["normalize"], resolve_payload, program)
    if not trials:
        raise ValueError(f"у программы {program} нет trial-записей — когорта не извлекается")
    rid, record = max(trials, key=lambda item: (len(str(item[1]["fields"].get("eligibility") or "")), item[0]))
    text = str(record["fields"].get("eligibility") or "")
    provenance = [Provenance.model_validate(record["provenance"])]
    ex = extract_cohort(
        text,
        conditions=list(record["fields"].get("conditions") or []),
        provenance=provenance,
        cohort_key_seed=program,
    )
    # F6.5/F3.8: листья когорты + численности из справочника; cohort_key — по ПРИЗНАКАМ
    # (два исследования одной когорты считаются один раз)
    from radar.cohort.algebra import CohortNode, SubgroupDecl, disjoint_leaves, eligible_from_leaves
    from radar.cohort.sizes import feature_key, load_relations, load_sizes, node_population

    sizes = load_sizes(ctx.reference_dir)
    features = frozenset(
        str(field.value)
        for field in (ex.cohort.disease_state, ex.cohort.metastasis, ex.cohort.hormone_sensitivity)
        if field.status is not None and field.status.value == "known" and field.value
    )
    parent = CohortNode(name=program, features=features, population=node_population(features, sizes))
    relations = []
    try:
        relations = load_relations(ctx.reference_dir)
    except ReferenceUnavailableError:
        relations = []  # объявления подгрупп не заданы → upper_bound (честно)
    subgroup_nodes = [
        CohortNode(
            name=str(rel["subgroup"]),
            features=frozenset({*features, str(rel["subgroup"])}),
            population=node_population(frozenset({*features, str(rel["subgroup"])}), sizes),
        )
        for rel in relations
        if rel.get("parent") == program or program in str(rel.get("parent", ""))
    ]
    declarations = [
        SubgroupDecl(
            node=node,
            relation=str(rel["relation"]),
            overlap_n=int(str(rel["overlap_n"])) if rel.get("overlap_n") is not None else None,
        )
        for node, rel in zip(subgroup_nodes, relations, strict=False)
    ]
    algebra = disjoint_leaves(parent, subgroup_nodes, declarations)
    eligible_value, eligible_source = eligible_from_leaves(parent, subgroup_nodes, declarations)
    cohort_doc = json.loads(ex.cohort.model_dump_json())
    cohort_doc["cohort_key"] = "c-" + feature_key(features) if features else f"c-{program}"
    payload = {
        "stage": "real",
        "primary_program": program,
        "source_record_id": rid,
        "trial_keys": [resolve_payload["trial_key"].get(r, r) for r, _p in trials],
        "cohort": cohort_doc,
        "cohort_features": sorted(features),
        "leaves": [
            {"name": leaf.name, "features": sorted(leaf.features), "population": leaf.population}
            for leaf in algebra.leaves
        ],
        "leaves_total": algebra.leaves_total,
        "algebra_mode": algebra.mode,
        "eligible": eligible_value,
        "eligible_source": eligible_source,
        "spans": [span.__dict__ for span in ex.spans],
        "unknown_fields": ex.unknown_fields,
        "conflict_fields": ex.conflict_fields,
        "sections_found": ex.sections_found,
    }
    return canonical_json(payload)


def _endpoint_type(fields: dict[str, Any]) -> str | None:
    endpoints = fields.get("primary_endpoints") or []
    if not endpoints:
        return None
    measure = str(endpoints[0].get("measure", "")).lower()
    for kind, patterns in (
        ("os", ("overall survival", "общая выживаемость")),
        ("rpfs", ("radiographic", "rpfs", "радиографическ")),
        ("pfs", ("progression-free", "pfs", "выживаемость без прогрессирования")),
        ("orr", ("response rate", "orr", "частота ответа")),
    ):
        if any(pattern in measure for pattern in patterns):
            return kind
    return None


def _control_type(fields: dict[str, Any]) -> str | None:
    arms = " ".join(str(label).lower() for label in (fields.get("arm_labels") or []))
    interventions = " ".join(str(item.get("name", "")).lower() for item in (fields.get("interventions") or []))
    if "placebo" in arms or "плацебо" in arms or "placebo" in interventions:
        return "placebo"
    arms_count = fields.get("arms_count")
    if isinstance(arms_count, int) and arms_count >= 2:
        return "active"
    if arms_count == 1:
        return "none"
    return None


def _randomized(fields: dict[str, Any]) -> bool | None:
    allocation = str(fields.get("allocation") or "").upper()
    if allocation == "RANDOMIZED":
        return True
    if allocation in ("NON_RANDOMIZED", "SINGLE_GROUP"):
        return False
    return None


def step_evidence(deps: dict[str, Any], ctx: StepContext) -> str:
    """S5: грейд дизайна основной программы + флаги сопоставимости (F5-A)."""
    from radar.evidence.comparator import TrialEvidence, compare, grade_single, load_evidence_rules

    rules = load_evidence_rules(ctx.config_path("evidence_rules.yml"))
    cohort_payload = deps["cohort"]
    cohort = cohort_payload["cohort"]
    program = cohort_payload["primary_program"]
    trials = _program_trials(deps["normalize"], deps["resolve"], program)

    def to_evidence(rid_payload: tuple[str, dict[str, Any]]) -> TrialEvidence:
        rid, record = rid_payload
        fields = record["fields"]
        biomarkers = {
            key
            for key, field in (cohort.get("biomarkers") or {}).items()
            if field.get("status") == "known" and field.get("value") == "required_positive"
        }
        prior = set((cohort.get("prior_therapy") or {}).get("value") or [])
        line_field = cohort.get("line_of_therapy") or {}
        return TrialEvidence(
            trial_key=deps["resolve"]["trial_key"].get(rid, rid),
            randomized=_randomized(fields),
            control=_control_type(fields),
            endpoint_type=_endpoint_type(fields),
            primary_completion=fields.get("primary_completion_date"),
            n=fields.get("enrollment"),
            single_arm=(fields.get("arms_count") == 1 if isinstance(fields.get("arms_count"), int) else None),
            biomarkers=biomarkers,
            prior_therapy=prior,
            line=line_field.get("value") if line_field.get("status") == "known" else None,
        )

    def evidence_dict(ev: Any) -> dict[str, Any]:
        return {
            "trial_key": ev.trial_key,
            "randomized": ev.randomized,
            "control": ev.control,
            "endpoint_type": ev.endpoint_type,
            "primary_completion": ev.primary_completion,
            "n": ev.n,
            "single_arm": ev.single_arm,
            "biomarkers": sorted(ev.biomarkers),
            "prior_therapy": sorted(ev.prior_therapy),
            "line": ev.line,
        }

    primary = to_evidence(max(trials, key=lambda item: (len(str(item[1]["fields"].get("eligibility") or "")), item[0])))
    grade, grade_basis = grade_single(primary, rules)
    comparisons = []
    comparable = "unknown"
    for item in trials:
        candidate = to_evidence(item)
        if candidate.trial_key == primary.trial_key:
            continue
        result = compare(primary, candidate, rules)
        comparisons.append(
            {
                "trial_key": candidate.trial_key,
                "comparable": result.comparable,
                "reasons": result.reasons,
                "blocked": result.blocked,
            }
        )
        if result.comparable == "yes":
            comparable = "yes"
        elif result.comparable == "partial" and comparable == "unknown":
            comparable = "partial"
        elif result.comparable == "no" and comparable == "unknown":
            comparable = "no"
    return canonical_json(
        {
            "stage": "real",
            "primary_program": program,
            "grade": grade,
            "grade_basis": grade_basis,
            "comparable": comparable,
            "primary": evidence_dict(primary),
            "comparisons": comparisons,
        }
    )


def step_competitors(deps: dict[str, Any], ctx: StepContext) -> str:
    """S6: карта конкурентов по когорте (F5-B): ГРЛС РФ + мировые программы."""
    from radar.evidence.competitors import build_competitor_map

    cohort = deps["cohort"]["cohort"]
    features = frozenset(
        str(field["value"])
        for field in (cohort.get("disease_state"), cohort.get("metastasis"), cohort.get("hormone_sensitivity"))
        if field and field.get("status") == "known" and field.get("value") is not None
    )
    world_programs = []
    resolve_payload = deps["resolve"]
    clusters = resolve_payload["clusters"]
    for _trial_key, record_ids in sorted(clusters.items()):
        phases = [
            str(deps["normalize"]["to"][rid]["fields"].get("phase") or "")
            for rid in record_ids
            if rid in deps["normalize"]["to"]
        ]
        program = resolve_payload["program_key"].get(record_ids[0], "")
        world_programs.append({"program_key": program, "phase": max(phases) if phases else ""})
    from radar.evidence.rights import gaps as rights_gaps
    from radar.evidence.rights import load_rights

    rights = load_rights(ctx.reference_dir)
    competitor_map = build_competitor_map(
        features, world_programs, reference_dir=Path(ctx.reference_dir), extra_gaps=rights_gaps(rights)
    )
    payload = {
        "stage": "real",
        "cohort_features": sorted(features),
        "competitors": json.loads(competitor_map.to_json()),
        "world_programs_count": len(competitor_map.world_programs),
    }
    return canonical_json(payload)


# --- S9, S10: честные заглушки с явным статусом (Волна 4) -----------------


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
