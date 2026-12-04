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
    """Контекст шага: снимки + конфиг путей + каталог прогона (данные — через deps)."""

    from_dir: str
    to_dir: str
    assumptions_path: str
    reference_dir: str
    calc_config: dict[str, Any]
    out_dir: Path = Path("data/run/current")
    models_registry_path: str = ""  # B4: реестр микросетей; пусто → models/registry.json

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
    molecule_index = MoleculeIndex.load(ctx.reference_dir)
    net_candidates = []
    model_status: dict[str, Any] = {"status": "rule_only", "version": None, "score_threshold": None}
    from nets.scorer import scorer_for_registry

    registry_path = Path(ctx.models_registry_path) if ctx.models_registry_path else None
    scorer, status = scorer_for_registry(registry_path)
    model_status["status"] = status
    if scorer is not None:
        model_status["version"] = scorer.version
        model_status["score_threshold"] = scorer.threshold
        try:
            net_candidates = scorer.candidates(normalized)
        except (ImportError, OSError, RuntimeError, ValueError):
            # сбой весов/зависимостей — честная деградация, шаг не падает
            model_status["status"] = "unavailable"
            net_candidates = []
    res = resolve(normalized, net_candidates=net_candidates, molecule_index=molecule_index)
    from radar.evidence.rights import gaps as rights_gaps
    from radar.evidence.rights import load_rights

    rights = load_rights(ctx.reference_dir)
    trials_total = max(len(res.trial_key), 1)
    payload = {
        "trial_key": res.trial_key,
        "clusters": res.clusters,
        "program_key": res.program_key,
        "mol_id": res.mol_id,
        # D-02: пустой справочник — явный статус, не молчаливые m-хэши
        "reference_status": "ok" if molecule_index.available else "reference_missing",
        "unresolved": res.unresolved,
        "share_unresolved": round(len(res.unresolved) / trials_total, 4),
        "mol_labels": res.mol_labels,
        "mol_id_reg": res.mol_id_reg,
        "trial_key_history": res.trial_key_history,
        "review_queue": [
            {
                "a": i.a,
                "b": i.b,
                "reason": i.reason,
                "score": i.score,
                "model_version": i.model_version,
            }
            for i in res.review_queue
        ],
        "edges": [
            {
                "a": e.a,
                "b": e.b,
                "basis": e.basis,
                "rule_id": e.rule_id,
                "score": e.score,
                "model_version": e.model_version,
            }
            for e in res.edges
        ],
        "veto_pairs": [{"a": a, "b": b, "reason": reason} for a, b, reason in res.veto_pairs],
        "model": model_status,
        # F5.13/F5.10: права по справочнику патентов (нет справочника → честно unknown)
        "rights_status": {mol: rights.status_of(mol).value for mol in sorted({res.mol_id[r] for r in res.mol_id})},
        "rights_owner_available": {
            mol: rights.owner_available(mol) for mol in sorted({res.mol_id[r] for r in res.mol_id})
        },
        "rights_gaps": rights_gaps(rights),
        "stage": "real",
    }
    return canonical_json(payload)


def step_enrich(deps: dict[str, Any], ctx: StepContext) -> str:
    """S15 (W7-1, МП §8): COMPUTED-факты enricher-плагинов по программам resolve.

    Шаг ЧИСТЫЙ и стоит ПОСЛЕ resolve, не являясь входом decide: плагин не может
    изменить решение (структурно + тест). Статусы честные — нет снапшота знаний,
    нет мишеней в справочнике, плагин не применим или упал: всё видно в артефакте,
    пайплайн не валится (упавший плагин → unavailable).
    """
    from radar.paths import data_dir
    from radar.plugins.loader import (
        EnrichTarget,
        NoOpEnricher,
        broken_plugins_report,
        knowledge_snapshot_digest,
        knowledge_snapshot_path,
        load_enrichers,
        run_enrichers,
        to_computed_blocks,
    )
    from radar.resolve.molecules import MoleculeIndex

    resolve_payload = deps["resolve"]
    snapshot_path = knowledge_snapshot_path()
    snapshot_status = "ok" if snapshot_path.is_file() else "missing"
    # путь передаётся ЯВНО: плагин не ищет снапшот по текущему каталогу
    enrichers = load_enrichers(init={"snapshot_path": snapshot_path})
    plugins = [enricher for enricher in enrichers if not isinstance(enricher, NoOpEnricher)]
    targets_of = MoleculeIndex.load(ctx.reference_dir).targets_of
    labels = resolve_payload.get("mol_labels", {})
    mol_of_program: dict[str, str] = {}  # mol_id программы — детерминированно (первый rid в сортировке)
    for rid in sorted(resolve_payload["program_key"]):
        mol_of_program.setdefault(resolve_payload["program_key"][rid], resolve_payload["mol_id"].get(rid, ""))

    programs: dict[str, Any] = {}
    for pk in sorted(mol_of_program):
        mol_id = mol_of_program[pk]
        targets = targets_of(mol_id)
        entry: dict[str, Any] = {
            "mol_id": mol_id,
            "molecule": labels.get(mol_id, mol_id),
            "targets": targets,
            "status": "",
            "errors": [],
            "blocks": [],
            "facts_known": 0,
            "facts_unavailable": 0,
        }
        if snapshot_status != "ok":
            entry["status"] = "no_snapshot"
        elif not targets:
            entry["status"] = "no_targets"
        elif not plugins:
            entry["status"] = "no_plugins"
        else:
            results = run_enrichers(EnrichTarget(mol_id, tuple(targets)), enrichers=plugins)
            entry["errors"] = [f"{res.plugin_name}: {res.error}" for res in results if res.error]
            facts = [fact for res in results for fact in res.facts]
            entry["facts_known"] = sum(1 for fact in facts if fact.value is not None)
            entry["facts_unavailable"] = sum(1 for fact in facts if fact.value is None)
            entry["blocks"] = [block.model_dump() for block in to_computed_blocks(results)]
            if all(res.status != "ok" for res in results):  # results непусто: plugins непустой
                entry["status"] = "unavailable"
            elif not entry["facts_known"]:
                entry["status"] = "not_applicable"
            else:
                entry["status"] = "ok"
        programs[pk] = entry

    return canonical_json(
        {
            "stage": "real",
            "snapshot": {
                "path": str(snapshot_path.relative_to(data_dir())),
                "sha256": knowledge_snapshot_digest(),
                "status": snapshot_status,
            },
            "plugins": [{"name": enricher.name, "version": enricher.version} for enricher in plugins],
            "broken_plugins": broken_plugins_report(),
            "programs": programs,
        }
    )


def _verified_by(value: Any) -> str | None:
    """verified_by снапшота: строка или {reviewer,name,date} → строка контракта досье."""
    if value is None:
        return None
    if isinstance(value, str):
        return value or None
    if isinstance(value, dict):
        reviewer = str(value.get("reviewer") or value.get("name") or "").strip()
        date = str(value.get("date") or "").strip()
        if reviewer and date:
            return f"{reviewer} ({date})"
        return reviewer or None
    return str(value)


def _mechanism_rule(rule: dict[str, Any]) -> dict[str, Any]:
    """Правило снапшота → контракт досье (GUIDELINE/KB; verified_by может быть null)."""
    return {
        "rule_id": rule.get("rule_id"),
        "effect": rule.get("effect"),
        "alteration_class": rule.get("alteration_class", "unknown"),
        "gene_set": list(rule.get("gene_set") or []),
        "therapy_class": rule.get("therapy_class"),
        "drugs_ru": list(rule.get("drugs_ru") or []),
        "escat_tier": rule.get("escat_tier"),
        "kr_ref": rule.get("kr_ref"),
        "source_doc": rule.get("source_doc"),
        "source_version": rule.get("source_version"),
        "verified_by": _verified_by(rule.get("verified_by")),
    }


def step_mechanism(deps: dict[str, Any], ctx: StepContext) -> str:
    """S16 (W2): механизм — мишени программы → правила КР по (опухоль, гены).

    Читает снапшот OncoCore НАПРЯМУЮ (ADR-0016/0017), не через плагин: факты
    GUIDELINE/KB легально идут в досье (в решатель — W3/M6). Честные статусы:
    no_snapshot | no_targets | unknown_cancer_type | no_rules | ok. Падение
    загрузчика не валит пайплайн: отсутствие/битый снапшот — no_snapshot.
    """
    from radar.mechanism.crowding import crowding, load_crowding_rules, program_phases
    from radar.mechanism.profile import alteration_frequency, target_profile
    from radar.mechanism.resistance import resistance_coverage, resistance_flags
    from radar.mechanism.rf_practice import rf_practice
    from radar.mechanism.snapshot import (
        default_snapshot_path,
        load_index,
        oncocore_snapshot_digest,
        rules_for,
    )
    from radar.resolve.molecules import MoleculeIndex

    index = load_index()
    path = default_snapshot_path()
    display_path = (
        f"artifacts/{path.name}"
        if path is not None and path.parent.name == "artifacts"
        else (path.name if path is not None else "")
    )
    targets_of = MoleculeIndex.load(ctx.reference_dir).targets_of
    resolve_payload = deps["resolve"]
    labels = resolve_payload.get("mol_labels", {})
    mol_of_program: dict[str, str] = {}
    for rid in sorted(resolve_payload["program_key"]):
        mol_of_program.setdefault(resolve_payload["program_key"][rid], resolve_payload["mol_id"].get(rid, ""))
    cohorts = deps["cohort"]["cohorts"]
    icd10_map: dict[str, str] = (index.vocab or {}).get("icd10_to_oncotree", {}) if index.available else {}
    programs: dict[str, Any] = {}
    phases_by_program = program_phases(resolve_payload, deps.get("normalize", {}).get("to", {}))
    for pk in sorted(mol_of_program):
        mol_id = mol_of_program[pk]
        genes = targets_of(mol_id)
        cohort_payload = cohorts.get(pk) or {}
        icd10 = str((cohort_payload.get("cohort") or {}).get("tumor") or "")
        cancer_type = icd10_map.get(icd10) or None
        entry: dict[str, Any] = {
            "mol_id": mol_id,
            "molecule": labels.get(mol_id, mol_id),
            "genes": genes,
            "icd10": icd10 or None,
            "cancer_type": cancer_type,
            "status": "",
            "rules": [],
            "profile": target_profile(index, genes) if index.available else {},
            "alteration_frequency": alteration_frequency(index, genes) if index.available else [],
            "rf_practice": [],
            "resistance": [],
        }
        if not index.available or index.schema_version != "2.0":
            entry["status"] = "no_snapshot"
        elif not genes:
            entry["status"] = "no_targets"
        elif not cancer_type:
            entry["status"] = "unknown_cancer_type"
        else:
            rules = rules_for(index, cancer_type, genes)
            if not rules:
                entry["status"] = "no_rules"
            else:
                entry["status"] = "ok"
                entry["rules"] = [_mechanism_rule(rule) for rule in rules]
                entry["rf_practice"] = rf_practice(index, cancer_type, genes)
                entry["resistance"] = resistance_flags(index, cancer_type, genes)
                entry["resistance_coverage"] = resistance_coverage(index, cancer_type, genes)
        programs[pk] = entry
    crowd_rules = load_crowding_rules(ctx.config_path("mechanism_rules.yml"))
    crowd = crowding(
        {pk: list(entry["genes"]) for pk, entry in programs.items()},
        phases_by_program,
        crowd_rules,
        cancer_by_program={pk: str(entry.get("cancer_type") or "") for pk, entry in programs.items()},
        cohort_by_program={
            pk: set((deps["cohort"]["cohorts"].get(pk) or {}).get("cohort_features") or []) for pk in programs
        },
    )
    for pk, entry in programs.items():
        entry["crowding"] = crowd[pk]
    snapshot: dict[str, Any] = {
        "path": display_path,
        "sha256": oncocore_snapshot_digest(),
        "schema_version": index.schema_version,
        "status": "ok" if index.available else "missing",
    }
    if index.error:
        snapshot["error"] = index.error
    return canonical_json({"stage": "real", "snapshot": snapshot, "programs": programs})


def step_calc(deps: dict[str, Any], ctx: StepContext) -> str:
    """S7 (W4-1): расчёт по трём сценариям для КАЖДОЙ программы (F3.8/F2.4)."""
    from contracts.calc import DemandViewKind, ScenarioKind

    from radar.calc.engine import compute
    from radar.calc.inputs import load_assumptions

    values = load_assumptions(ctx.assumptions_path)
    cohorts = deps["cohort"]["cohorts"]
    demands: dict[str, Any] = {}
    for program in sorted(cohorts):
        payload = cohorts[program]
        eligible: int | None = payload["eligible"]
        upper = payload["eligible_source"] == "leaves-upper"
        # ADR-0018/D-01: численности нет (алгебра: missing) → not_defined, БЕЗ
        # подстановки учебного eligible из конфига
        size_missing = eligible is None and payload["eligible_source"] == "missing"
        scenarios: dict[str, Any] = {}
        for scenario in (ScenarioKind.PESSIMISTIC, ScenarioKind.BASE, ScenarioKind.OPTIMISTIC):
            res = compute(
                values,
                scenario,
                DemandViewKind.COHORT,
                cohort_key=program,
                config=ctx.calc_config,
                eligible_override=eligible,
                eligible_is_upper_bound=upper,
                cohort_size_missing=size_missing,
            )
            scenarios[scenario.value] = json.loads(res.result.model_dump_json())
        demands[program] = {
            "scenarios": scenarios,
            "eligible": eligible,
            "eligible_source": "missing" if size_missing else payload["eligible_source"],
        }
    return canonical_json({"stage": "real", "demands": demands})


def _biomarker_share_known(cohort_payload: dict[str, Any]) -> bool | None:
    """M6: все извлечённые биомаркеры KNOWN; нет полей — None (не утверждаем)."""
    fields = (cohort_payload.get("cohort") or {}).get("biomarkers") or {}
    if not fields:
        return None
    return all(field.get("status") == "known" for field in fields.values())


def step_decide(deps: dict[str, Any], ctx: StepContext) -> str:  # noqa: PLR0915
    """S8 (W4-1): решение для КАЖДОЙ программы-кандидата (F2.4).

    Числа facts — из calc программы, права/владелец — по mol_id программы
    (справочник патентов, W3-5), профиль — из записи открытия (W2-4).
    """
    from decimal import Decimal

    from contracts.calc import DemandResult
    from contracts.calc import ScenarioKind as _Scenario
    from contracts.entities import RightsStatus
    from contracts.enums import Comparable

    from radar.calc.inputs import load_assumptions, value_for
    from radar.decide.engine import DecisionInput, decide, load_company_profile, load_rules_config
    from radar.resolve.molecules import MoleculeIndex

    calc = deps["calc"]
    resolve_payload = deps["resolve"]
    cohorts = deps["cohort"]["cohorts"]
    demands: dict[str, dict[str, Any]] = calc["demands"]
    values = load_assumptions(ctx.assumptions_path)
    rules = load_rules_config(ctx.config_path("decide_rules.yml"))
    profile = load_company_profile()
    molecule_index = MoleculeIndex.load(ctx.reference_dir)
    mechanism = deps.get("mechanism", {}).get("programs", {})
    competitor_by_program = deps.get("competitors", {}).get("by_program", {})
    price_base = value_for(values["price_per_pack"], _Scenario.BASE)
    share_base = value_for(values["prescribing_share"], _Scenario.BASE)

    decisions: dict[str, Any] = {}
    # C4-канарейка: негативные события (МП §12) — reg refusal/withdrawal и переход
    # trial в terminated/withdrawn — обязательный вход решателя (R-negative-outcome)
    program_of_record = resolve_payload["program_key"]
    mol_of_record = dict(resolve_payload["mol_id"])
    mol_program: dict[str, str] = {}  # mol_id → программа (для reg-записей), детерминированно
    for rid in sorted(program_of_record):
        mol_program.setdefault(mol_of_record.get(rid, ""), program_of_record[rid])
    negative: dict[str, str] = {}
    for item in deps["diff"].get("reg_events", []):
        rid = item["record_id"]
        action = str((deps["normalize"]["to"].get(rid) or {}).get("fields", {}).get("action") or "")
        if action not in ("refusal", "withdrawal"):
            continue
        program = program_of_record.get(rid) or mol_program.get(resolve_payload.get("mol_id_reg", {}).get(rid, ""), "")
        if program and program not in negative:
            negative[program] = action
    for change in deps["diff"].get("changed", []):
        if change.get("kind") != "trial":
            continue
        status = change.get("fields", {}).get("status") or {}
        new_status = str(status.get("b") or "").lower()
        if new_status not in ("terminated", "withdrawn"):
            continue
        program = program_of_record.get(change["record_id"], "")
        if program and program not in negative:
            negative[program] = new_status
    for program in sorted(demands):
        demand = DemandResult.model_validate(demands[program]["scenarios"]["base"])
        revenues = {
            name: Decimal(str(demands[program]["scenarios"][name]["revenue"]))
            for name in ("pessimistic", "base", "optimistic")
        }
        mol_ids = sorted(
            {resolve_payload["mol_id"][rid] for rid, pk in resolve_payload["program_key"].items() if pk == program}
        )
        primary_mol = mol_ids[0] if mol_ids else None
        # W0-g/D-03a: грейд и сопоставимость — СВОЕЙ программы (не глобальные)
        program_evidence = deps["evidence"]["programs"].get(program, {})
        mech = mechanism.get(program, {})
        program_competitors = competitor_by_program.get(program) or {}
        mech_rules = list(mech.get("rules") or [])
        rf_rules = list(mech.get("rf_practice") or [])
        tiers = sorted({str(rule.get("escat_tier")) for rule in rf_rules if rule.get("escat_tier")})
        inp = DecisionInput(
            program_key=program,
            cohort_key=str(cohorts[program]["cohort_key"]),
            demand=demand,
            evidence_comparable=Comparable(str(program_evidence.get("comparable") or "unknown")),
            evidence_grade=program_evidence.get("grade"),
            rights_status=RightsStatus(str(resolve_payload["rights_status"].get(primary_mol, "unknown"))),
            rights_owner_available=resolve_payload["rights_owner_available"].get(primary_mol),
            scenario_revenues=revenues,
            # D-03: давление конкурентов — из карты S6 по программам; crowding (M4)
            # остаётся метрикой мишени и передаётся отдельно как target_crowding.
            competitor_count=program_competitors.get("count"),
            modality=molecule_index.modality_of(primary_mol) if primary_mol else None,
            mechanism_status=mech.get("status"),
            company_profile=profile,
            price_per_pack_base=price_base,
            prescribing_share_base=share_base,
            reg_event_negative=negative.get(program),
            guideline_alternatives_count=len(rf_rules) if mech.get("status") == "ok" else None,
            guideline_best_tier=tiers[0] if tiers else None,
            target_crowding=(mech.get("crowding") or {}).get("level"),
            resistance_flag=(bool(mech.get("resistance")) if mech.get("resistance_coverage") else None),
            biomarker_share_known=_biomarker_share_known(cohorts.get(program) or {}),
            rules_verified=(all(rule.get("verified_by") for rule in mech_rules) if mech_rules else None),
        )
        decision = decide(inp, rules)
        decisions[program] = json.loads(decision.model_dump_json())
    return canonical_json(
        {
            "decisions": dict(sorted(decisions.items())),
            "program_keys": dict(sorted(Counter(resolve_payload["program_key"].values()).items())),
            "negatives": dict(sorted(negative.items())),  # C4: какой негатив у какой программы
            "stage": "real",
        }
    )


def step_diff(deps: dict[str, Any], _ctx: StepContext) -> str:
    """S0.5 (W4-1): SnapshotDiff двух снимков из артефакта ingest (для выпуска F2)."""
    from contracts.snapshot import SnapshotManifest

    from radar.ingest.diff import diff_mapped
    from radar.ingest.loader import MappedSnapshot

    ingest = deps["ingest"]

    def to_mapped(side: dict[str, Any]) -> MappedSnapshot:
        # C5-канарейка: статусы источников — ИЗ артефакта ingest (манифест снимка),
        # не «все ok»: недоступный источник обязан дойти до выпуска/досье
        manifest = SnapshotManifest.model_validate(
            {
                "schema_version": "2.0",
                "snapshot_id": side["snapshot_id"],
                "created_at": side["as_of"] + "T00:00:00+00:00",
                "as_of_date": side["as_of"],
                "sources": [
                    {
                        "source_id": source,
                        "coverage_from": None,
                        "coverage_to": None,
                        "status": "unavailable" if source in side["unavailable_sources"] else "ok",
                        "record_count": 0 if source in side["unavailable_sources"] else len(side["records"]),
                        "file_sha256": "0" * 64,
                        "how_obtained": "артефакт ingest прогона",
                        "tool_version": "pipeline",
                    }
                    for source in sorted(
                        {payload["source_id"] for payload in side["records"].values()}
                        | set(side["unavailable_sources"])
                    )
                ],
                "backfilled": False,
            }
        )
        return MappedSnapshot(
            manifest=manifest, mapped=dict(side["records"]), unavailable_sources=list(side["unavailable_sources"])
        )

    diff = diff_mapped(to_mapped(ingest["from"]), to_mapped(ingest["to"]))
    return canonical_json(diff.to_payload())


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
    """S3 (F4, W4-1): rule-LF когорты для КАЖДОЙ программы-кандидата.

    Текст критериев — самый длинный eligibility среди исследований программы
    (детерминированно; какой record_id выбран — пишется в артефакт). Пустой текст —
    честные UNKNOWN, а не догадка.
    """
    resolve_payload = deps["resolve"]
    primary = _primary_program(resolve_payload)
    programs = sorted(set(resolve_payload["program_key"].values()))
    cohorts = {pk: _cohort_payload_for(pk, deps, ctx) for pk in programs}
    return canonical_json(
        {
            "stage": "real",
            "primary_program": primary,
            "cohorts": cohorts,
            # совместимость с потребителями (evidence/competitors/decide читают primary)
            "cohort": cohorts[primary],
            "cohort_doc": cohorts[primary]["cohort"],
            "trial_keys": cohorts[primary]["trial_keys"],
            "eligible": cohorts[primary]["eligible"],
            "eligible_source": cohorts[primary]["eligible_source"],
        }
    )


def _cohort_payload_for(program: str, deps: dict[str, Any], ctx: StepContext) -> dict[str, Any]:
    """Когорта ОДНОЙ программы: извлечение + алгебра листьев + eligible (F4/F6.5)."""
    from contracts.base import Provenance

    from radar.cohort.extractor import extract_cohort
    from radar.evidence.competitors import ReferenceUnavailableError

    resolve_payload = deps["resolve"]
    trials = _program_trials(deps["normalize"], resolve_payload, program)
    if not trials:
        raise ValueError(f"у программы {program} нет trial-записей — когорта не извлекается")
    rid, record = max(trials, key=lambda item: (len(str(item[1]["fields"].get("eligibility") or "")), item[0]))
    text = str(record["fields"].get("eligibility") or "")
    provenance = [Provenance.model_validate(record["provenance"])]
    from radar.mechanism.snapshot import load_index

    index = load_index()
    ex = extract_cohort(
        text,
        conditions=list(record["fields"].get("conditions") or []),
        provenance=provenance,
        cohort_key_seed=program,
        vocab=index.vocab if index.available else None,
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
    # F6.5: relations объявляют parent как ПРИЗНАК когорты (mcrpc), не program_key;
    # совпадение по признакам, не по идентификатору программы
    matched = [rel for rel in relations if str(rel.get("parent")) in features]
    from radar.mechanism.biomarkers import biomarker_positive, midpoint_population, prevalence_entry, token_for_subgroup

    icd10 = str(ex.cohort.tumor or "")
    cancer_type = (index.vocab or {}).get("icd10_to_oncotree", {}).get(icd10) if index.available else None
    prevalence_leaves: list[dict[str, Any]] = []
    for rel in matched:
        node_features = frozenset({*features, str(rel["subgroup"])})
        if node_population(node_features, sizes) is not None or parent.population is None:
            continue
        token = token_for_subgroup(str(rel["subgroup"]))
        entry = prevalence_entry(index, cancer_type, token) if token else None
        if entry is None or not token or not biomarker_positive(ex.cohort.biomarkers, token):
            continue  # C15: нет известного ПОЛОЖИТЕЛЬНОГО биомаркера — лист не выдумываем
        sizes[feature_key(node_features)] = midpoint_population(parent.population, entry)
        prevalence_leaves.append(
            {"features": sorted(node_features), "token": token, "source": entry["source"].get("citation")}
        )
    subgroup_nodes = [
        CohortNode(
            name=str(rel["subgroup"]),
            features=frozenset({*features, str(rel["subgroup"])}),
            population=node_population(frozenset({*features, str(rel["subgroup"])}), sizes),
        )
        for rel in matched
    ]
    declarations = [
        SubgroupDecl(
            node=node,
            relation=str(rel["relation"]),
            overlap_n=int(str(rel["overlap_n"])) if rel.get("overlap_n") is not None else None,
        )
        for node, rel in zip(subgroup_nodes, matched, strict=True)
    ]
    algebra = disjoint_leaves(parent, subgroup_nodes, declarations)
    eligible_value, eligible_source = eligible_from_leaves(parent, subgroup_nodes, declarations)
    cohort_doc = json.loads(ex.cohort.model_dump_json())
    cohort_doc["cohort_key"] = "c-" + feature_key(features) if features else f"c-{program}"
    return {
        "stage": "real",
        "primary_program": program,
        "cohort_key": cohort_doc["cohort_key"],
        "source_record_id": rid,
        "trial_keys": [resolve_payload["trial_key"].get(r, r) for r, _p in trials],
        "cohort": cohort_doc,
        "prevalence_leaves": prevalence_leaves,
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
    # interventions: [{name: …}] ИЛИ строки-имена (разные mappings) — не падаем
    interventions = " ".join(
        str(item.get("name", "")).lower() if isinstance(item, dict) else str(item).lower()
        for item in (fields.get("interventions") or [])
    )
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
    """S5 (W0-g/D-03a): грейд и сопоставимость для КАЖДОЙ программы (D-03).

    Раньше грейд считался только у primary-программы — остальные решения
    получали evidence_grade=null («конвейер не различает программы»).
    """
    from radar.evidence.comparator import TrialEvidence, compare, grade_single, load_evidence_rules

    rules = load_evidence_rules(ctx.config_path("evidence_rules.yml"))
    cohort_payload = deps["cohort"]
    cohorts = cohort_payload["cohorts"]
    program_key_of = deps["resolve"]["program_key"]

    def to_evidence(rid_payload: tuple[str, dict[str, Any]], cohort: dict[str, Any]) -> TrialEvidence:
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
            single_arm=(
                True
                if str(fields.get("intervention_model") or "").upper() == "SINGLE_GROUP"
                else (fields.get("arms_count") == 1 if isinstance(fields.get("arms_count"), int) else None)
            ),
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

    # грейд + сопоставимость ДЛЯ КАЖДОЙ программы (внутри — как раньше)
    programs: dict[str, Any] = {}
    for program in sorted(cohorts):
        cohort = cohorts[program].get("cohort", {})
        trials = _program_trials(deps["normalize"], deps["resolve"], program)
        if not trials:
            continue
        primary = to_evidence(
            max(trials, key=lambda item: (len(str(item[1]["fields"].get("eligibility") or "")), item[0])), cohort
        )
        grade, grade_basis = grade_single(primary, rules)
        comparisons: list[dict[str, Any]] = []
        comparable = "unknown"
        for item in trials:
            candidate = to_evidence(item, cohort)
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
        programs[program] = {
            "grade": grade,
            "grade_basis": grade_basis,
            "comparable": comparable,
            "primary": evidence_dict(primary),
            "comparisons": comparisons,
        }

    # primary-программа — legacy-поле (совместимость досье/API)
    primary_program = cohort_payload["primary_program"]
    legacy = programs.get(
        primary_program,
        {
            "grade": None,
            "grade_basis": "дизайн неизвестен",
            "comparable": "unknown",
            "primary": None,
            "comparisons": [],
        },
    )
    return canonical_json(
        {
            "stage": "real",
            "primary_program": primary_program,
            "grade": legacy["grade"],
            "grade_basis": legacy["grade_basis"],
            "comparable": legacy["comparable"],
            "primary": legacy["primary"],
            "comparisons": legacy["comparisons"],
            # W0-g: грейды по программам — решатель читает отсюда
            "programs": programs,
            "program_key_of": program_key_of,
        }
    )


def step_competitors(deps: dict[str, Any], ctx: StepContext) -> str:
    """S6: карта конкурентов по когорте (F5-B): ГРЛС РФ + мировые программы."""
    from radar.evidence.competitors import build_competitor_map

    cohort = deps["cohort"]["cohort_doc"]
    features = frozenset(
        str(field["value"])
        for field in (cohort.get("disease_state"), cohort.get("metastasis"), cohort.get("hormone_sensitivity"))
        if field and field.get("status") == "known" and field.get("value") is not None
    )
    from radar.evidence.competitors import per_program_pressure
    from radar.evidence.rights import gaps as rights_gaps
    from radar.evidence.rights import load_rights

    resolve_payload = deps["resolve"]
    cohorts = deps["cohort"]["cohorts"]
    phases_by_program: dict[str, set[str]] = {}
    for _trial_key, record_ids in sorted(resolve_payload["clusters"].items()):
        phases = {
            str(deps["normalize"]["to"][rid]["fields"].get("phase") or "")
            for rid in record_ids
            if rid in deps["normalize"]["to"]
        }
        program = resolve_payload["program_key"].get(record_ids[0], "")
        if program:
            phases_by_program.setdefault(program, set()).update(phases - {""})
    world_programs = [
        {
            "program_key": program,
            "phase": max(phases) if phases else "",
            "cohort_features": sorted(str(value) for value in cohorts.get(program, {}).get("cohort_features") or []),
        }
        for program, phases in sorted(phases_by_program.items())
    ]
    rights = load_rights(ctx.reference_dir)
    competitor_map = build_competitor_map(
        features, world_programs, reference_dir=Path(ctx.reference_dir), extra_gaps=rights_gaps(rights)
    )
    payload = {
        "stage": "real",
        "cohort_features": sorted(features),
        "competitors": json.loads(competitor_map.to_json()),
        "world_programs_count": len(competitor_map.world_programs),
        # D-03: давление по КАЖДОЙ программе (не глобальный competitor_count)
        "by_program": per_program_pressure(cohorts, world_programs),
    }
    return canonical_json(payload)


# --- S9, S10: честные заглушки с явным статусом (Волна 4) -----------------


def step_issue(deps: dict[str, Any], ctx: StepContext) -> str:
    """S9 (F2.1–F2.8): выпуск — группировка событий по программам, отбор 3–5."""
    from radar.issue.builder import build_issue
    from radar.issue.novelty import portfolio_targets, program_novelty
    from radar.issue.selection import load_selection
    from radar.paths import data_dir
    from radar.resolve.molecules import MoleculeIndex

    diff_payload = deps["diff"]
    decide_payload = deps["decide"]
    resolve_payload = deps["resolve"]
    normalize_to = deps["normalize"]["to"]
    normalize_from = deps["normalize"]["from"]
    mechanism_programs = (deps.get("mechanism") or {}).get("programs", {})
    molecule_index = MoleculeIndex.load(ctx.reference_dir)
    novelty = program_novelty(mechanism_programs, portfolio_targets(normalize_from, molecule_index))

    previous_log = data_dir() / "artifacts" / "radar_candidates_log.jsonl"
    selection = load_selection(ctx.config_path("issue_selection.yml"))
    issue = build_issue(
        diff_payload,
        decide_payload["decisions"],
        resolve_payload,
        normalize_to,
        previous_log_path=str(previous_log),
        selection=selection or {},
        novelty=novelty,
    )
    return canonical_json(
        {
            "stage": "real",
            "issue": issue.to_payload(),
            "priority_changes": issue.priority_changes,
            # лог кандидатов — В артефакте: шаг чистый, файл материализует пайплайн
            # (кэш-hit не выполняет функцию шага, а файл нужен в каждом прогоне)
            "candidates_log": issue.log_text,
        }
    )


def step_dossier(deps: dict[str, Any], ctx: StepContext) -> str:
    """S10 (W4-3): досье top-dossier_count кандидатов выпуска (контракт Dossier).

    Шаг ЧИСТЫЙ: возвращает только структурные досье; файлы json/md/xlsx
    материализует пайплайн из артефакта (кэш-hit не выполняет функцию шага).
    """
    from radar.evidence.rights import load_rights
    from radar.issue.selection import load_selection

    issue = deps["issue"]["issue"]
    selection = load_selection(ctx.config_path("issue_selection.yml"))
    dossier_count = int(str(selection["dossier_count"]))
    rights = load_rights(ctx.reference_dir)
    unavailable = [
        {"source_id": source, "region": "RU", "status": "unavailable", "note": "источник недоступен на срезе"}
        for source in deps["diff"].get("unavailable_sources", [])
    ]
    dossiers: dict[str, Any] = {}
    for pk in issue["selected_programs"][:dossier_count]:
        built = _dossier_for_program(pk, deps=deps, ctx=ctx, rights=rights, unavailable=unavailable)
        if built is None:
            continue
        dossier_obj, _demand_obj = built
        dossiers[pk] = json.loads(dossier_obj.model_dump_json())
    return canonical_json({"stage": "real", "dossiers": dossiers})


def _dossier_for_program(
    pk: str,
    *,
    deps: dict[str, Any],
    ctx: StepContext,
    rights: Any,
    unavailable: list[dict[str, str]],
) -> tuple[Any, Any] | None:
    """Досье ОДНОЙ программы: разделы контракта Dossier из артефактов прогона."""
    from contracts.base import Field, FieldStatus
    from contracts.calc import DemandResult
    from contracts.cohort import Cohort
    from contracts.decision import Decision
    from contracts.dossier import (
        CompetitorMap as CompetitorMapContract,
    )
    from contracts.dossier import (
        ComputedFactsBlock,
        Conflict,
        Dossier,
        EvidenceBlock,
        Gap,
        MarketPotential,
        MechanismBlock,
        ProductHypothesis,
        Regimen,
        SourceGap,
    )
    from contracts.entities import RightsRecord
    from contracts.enums import Region

    decision = deps["decide"]["decisions"].get(pk)
    if decision is None:
        return None
    # COMPUTED-факты программы (W7-2): блоки из артефакта enrich — уже списком,
    # пустые у программ без фактов (статус причины — в артефакте enrich)
    enrich_program = deps["enrich"]["programs"].get(pk, {})
    computed_blocks = enrich_program.get("blocks", [])
    # W2: механизм/практика по программе (GUIDELINE/KB) — справка RUO, не вход решения
    mechanism_program = (deps.get("mechanism") or {}).get("programs", {}).get(pk)
    mechanism_block = None
    if mechanism_program is not None:
        mechanism_snapshot = (deps.get("mechanism") or {}).get("snapshot", {})
        mechanism_block = MechanismBlock(
            status=str(mechanism_program.get("status", "no_snapshot")),
            cancer_type=mechanism_program.get("cancer_type"),
            icd10=mechanism_program.get("icd10"),
            genes=list(mechanism_program.get("genes") or []),
            rules=list(mechanism_program.get("rules") or []),
            alteration_frequency=list(mechanism_program.get("alteration_frequency") or []),
            snapshot_schema=mechanism_snapshot.get("schema_version"),
            snapshot_sha256=str(mechanism_snapshot.get("sha256") or ""),
            note="GUIDELINE/KB, RUO; правила без экспертного ревью — справка, не рекомендация",
        )
    cohort_payload = deps["cohort"]["cohorts"][pk]
    cohort = Cohort.model_validate(cohort_payload["cohort"])
    demand = DemandResult.model_validate(deps["calc"]["demands"][pk]["scenarios"]["base"])
    resolve_payload = deps["resolve"]
    deps["normalize"]["to"]
    mol_id = sorted({resolve_payload["mol_id"][rid] for rid, p in resolve_payload["program_key"].items() if p == pk})[0]
    mol_label = resolve_payload["mol_labels"].get(mol_id, mol_id)
    as_of = str(deps["diff"]["to"])
    evidence_payload = deps["evidence"]
    competitor_payload = deps["competitors"]["competitors"]
    rights_record = rights.records.get(mol_id) or RightsRecord(
        molecule=mol_id,
        status=Field(status=FieldStatus.UNKNOWN),
        holder=Field(status=FieldStatus.UNKNOWN),
        territory=Field(status=FieldStatus.UNKNOWN),
        rospatent_numbers=Field(status=FieldStatus.UNKNOWN),
        eapv_numbers=Field(status=FieldStatus.UNKNOWN),
        expiry_date=Field(status=FieldStatus.UNKNOWN),
        provenance=[],
    )
    dossier_obj = Dossier(
        dossier_id=pk,
        molecule=mol_label,
        as_of=as_of,
        cohort=cohort,
        regimen=Regimen(
            molecule=mol_id,
            administration="схема — из инструкции/протокола (TODO_HUMAN)",
            comparator_regimens=[],
            provenance=[],
        ),
        evidence=EvidenceBlock(
            trial_keys=list(cohort_payload["trial_keys"]),
            comparable=str(evidence_payload["comparable"]),
            comparability_reasons=[c["reason"] for c in evidence_payload.get("comparisons", []) if c.get("reason")],
            grade=evidence_payload.get("grade"),
            grade_basis=evidence_payload.get("grade_basis"),
            source_refs=[],
        ),
        competitors=CompetitorMapContract(
            cohort_key=str(cohort.cohort_key),
            line_of_therapy=str(cohort.line_of_therapy.value or "unknown")
            if cohort.line_of_therapy.status is not None and cohort.line_of_therapy.value
            else "unknown",
            rf_registered=[row.get("inn", "") for row in competitor_payload.get("rf_registered", [])],
            rf_data_available=bool(competitor_payload.get("rf_data_available")),
            rf_cost_per_course=competitor_payload.get("rf_cost_per_course"),
            rf_financing=competitor_payload.get("rf_financing"),
            world_programs=list(competitor_payload.get("world_programs", [])),
            guidelines=[g.get("regimen", "") for g in competitor_payload.get("guidelines", [])],
            source_refs=[],
            gaps=[dict(g) for g in competitor_payload.get("gaps", [])],
        ),
        market_potential=MarketPotential(
            rf_difference_vs_available="данных нет — TODO_HUMAN",
            patent_protection=f"права: {rights_record.status.value or 'unknown'} (справочник прав)",
            world_market="данных нет — TODO_HUMAN",
            rf_market="данных нет — TODO_HUMAN",
            source_ids=[],
        ),
        rights=rights_record,
        ru_demand=demand,
        decision=Decision.model_validate(decision),
        product_hypothesis=ProductHypothesis(
            statement=f"гипотеза по основанию решения: {decision['primary_basis'][:120]}",
            next_step="проверка на реальных срезах (парсеры) — TODO_HUMAN",
            revisit_condition=decision["revisit_condition"],
            source_ids=[],
        ),
        gaps=[
            Gap(
                what=f"поле когорты не распознано: {name}",
                affects="когорта",
                how_to_close="правила/эксперт — TODO_HUMAN",
            )
            for name in cohort_payload["unknown_fields"]
        ],
        contradictions=[Conflict(field=name, values=[], source_refs=[]) for name in cohort_payload["conflict_fields"]],
        unavailable=[
            SourceGap(source_id=gap["source_id"], region=Region.RU, status=gap["status"], note=gap["note"])
            for gap in unavailable
        ],
        assumption_keys=list(deps["calc"]["demands"][pk]["scenarios"]["base"].get("assumption_keys", [])),
        computed_facts=[ComputedFactsBlock.model_validate(block) for block in computed_blocks],
        mechanism=mechanism_block,
    )
    _ = ctx
    return dossier_obj, demand


STEPS: dict[str, Any] = {
    "ingest": step_ingest,
    "diff": step_diff,
    "normalize": step_normalize,
    "resolve": step_resolve,
    "enrich": step_enrich,
    "cohort": step_cohort,
    "mechanism": step_mechanism,
    "evidence": step_evidence,
    "competitors": step_competitors,
    "calc": step_calc,
    "decide": step_decide,
    "issue": step_issue,
    "dossier": step_dossier,
}
