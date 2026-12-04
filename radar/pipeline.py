"""Единый публичный вход пайплайна (FIX F1): run_pipeline.

- Реально читает указанные снимки (data/snapshots/<id>, data/fixtures/snapshots/<id>
  или путь); понятная ошибка, если снимка нет.
- Шаги DAG в порядке зависимостей; артефакты content-addressed (кэш по ключу шага).
- Пишет в hash-chain: SNAPSHOT (хэши манифестов) + RUN (через manifest) + DECISION.
- RunResult: issue/dossiers/decisions/artifacts/stub_steps/manifest/tip/out_dir.

Подделки запрещены: шаги — реальные функции из radar/pipeline_steps.py; шаги
будущих волн возвращают явный stage="stub" (виден в артефактах и RunResult).
"""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import inspect
import json
import textwrap
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from contracts.enums import ChainRecordType

from radar.mechanism.snapshot import oncocore_snapshot_digest
from radar.orchestrator.cache import ArtifactRef, cache_key, load_artifact, store_artifact
from radar.orchestrator.dag import DEPS, topological_order
from radar.orchestrator.graph import requires
from radar.paths import data_dir, project_root, run_dir, source_root
from radar.pipeline_steps import STEPS, StepContext
from radar.plugins.loader import knowledge_snapshot_digest, plugins_digest
from radar.provenance.atomic import atomic_write_json, atomic_write_text
from radar.provenance.chain import HashChain, canonical_json, sha256_hex
from radar.provenance.manifest import RunManifest, config_hash_for, count_manual_edits, document_hashes, git_sha

PIPELINE_STEPS = [
    "ingest",
    "diff",
    "normalize",
    "resolve",
    "enrich",
    "cohort",
    "mechanism",
    "evidence",
    "competitors",
    "calc",
    "decide",
    "issue",
    "dossier",
]


@dataclass
class RunResult:
    """Результат прогона: всё, что нужно CLI/API и приёмке F1."""

    run_id: str
    issue: dict[str, Any]
    dossiers: dict[str, Any]
    decisions: dict[str, Any]
    artifacts: dict[str, str]  # step → content hash
    stub_steps: list[str]  # шаги Волн 2–4 (честный статус)
    run_manifest_path: str
    chain_tip: str
    out_dir: str
    step_outputs: dict[str, dict[str, Any]] = field(default_factory=dict)
    enrich_status: dict[str, str] = field(default_factory=dict)  # program_key → статус COMPUTED-фактов (W7-1)
    mechanism_status: dict[str, str] = field(default_factory=dict)  # program_key → статус механизма (W2)
    model_status: dict[str, Any] = field(default_factory=dict)  # B4: served|rule_only|unavailable
    recomputed: list[str] = field(default_factory=list)  # шаги, промахнувшие кэш в этом прогоне


class PipelineError(RuntimeError):
    """Понятная ошибка пайплайна (нет снимка, битый артефакт, нет конфига)."""


def resolve_snapshot(spec: str) -> Path:
    """snapshot_id (data/snapshots/<id> или data/fixtures/snapshots/<id>) либо путь."""
    direct = Path(spec)
    if direct.is_dir() and (direct / "manifest.json").exists():
        return direct
    for base in (data_dir() / "snapshots", data_dir() / "fixtures" / "snapshots"):
        candidate = base / spec
        if (candidate / "manifest.json").exists():
            return candidate
    raise PipelineError(f"снимок не найден: {spec!r} (искали {direct}, data/snapshots/, data/fixtures/snapshots/)")


def snapshot_content_hash(snapshot_dir: Path) -> str:
    """Хэш СОДЕРЖИМОГО снимка (файлы каталога, по байтам) — ключ кэша, не имя.

    Кэш шага обязан зависеть от данных, а не от идентификатора: два снимка с
    одинаковым именем и разными файлами дают разные ключи (F7).
    """
    digest = hashlib.sha256()
    for path in sorted(p for p in snapshot_dir.rglob("*") if p.is_file()):
        rel = path.relative_to(snapshot_dir).as_posix()
        digest.update(rel.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def _calc_config(assumptions: Path) -> dict[str, Any]:
    """Конфиг расчёта читается из ТОГО ЖЕ файла допущений (изоляция состояния в тестах)."""
    from radar.calc.inputs import load_calc_config

    return load_calc_config(assumptions)


def _config_bundle(assumptions: Path, rules: Path, ref_dir: Path) -> dict[str, str]:
    cfg = {
        "calc_defaults": assumptions.read_text(encoding="utf-8"),
        "decide_rules": rules.read_text(encoding="utf-8"),
    }
    if ref_dir.is_dir():
        for ref_file in sorted(ref_dir.glob("*.csv")):
            cfg[f"ref:{ref_file.name}"] = ref_file.read_text(encoding="utf-8")
    return cfg


def _hash_path(path: Path) -> str:
    """Хэш файла по байтам (отсутствующий файл — пустая строка, не ошибка)."""
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else ""


def _reference_hash(ref_dir: Path) -> str:
    """Хэш набора справочников (сортированные файлы, байты) — ГРЛС и др. (F7.2)."""
    digest = hashlib.sha256()
    if ref_dir.is_dir():
        for path in sorted(p for p in ref_dir.rglob("*") if p.is_file()):
            digest.update(path.relative_to(ref_dir).as_posix().encode())
            digest.update(b"\0")
            digest.update(path.read_bytes())
            digest.update(b"\0")
    return digest.hexdigest()


def _step_config_hashes(
    assumptions: Path, rules: Path, ref_dir: Path, lexicon: Path, models: str = ""
) -> dict[str, str]:
    """Хэш конфига ТОЛЬКО шагам, которые его читают (F7.2, input_classes из graph.py).

    Правка допущений не трогает ingest (C7), правка ГРЛС — не трогает calc,
    правка лексикона — не трогает ingest/normalize/resolve.
    """
    from radar.orchestrator.graph import STEPS

    values = {
        "snapshots": "",
        "assumptions": _hash_path(assumptions),
        "reference": _reference_hash(ref_dir),
        "lexicon": _hash_path(lexicon),
        # B4: digest сервисных моделей — вход resolve; смена модели инвалидирует
        # resolve (и потомков), добавление plumbing-кандидата digest не меняет
        "models": models,
        # W7-1 (ADR-0014): снапшот знаний и состав плагинов — входы шага enrich;
        # их смена пересчитывает только enrich → dossier (семантика C7)
        "knowledge_snapshot": knowledge_snapshot_digest(),
        "plugins": plugins_digest(),
        # W2/ADR-0017: снапшот OncoCore v2 — вход шага mechanism; его смена
        # пересчитывает только mechanism → dossier (decide не зависит)
        "oncocore_snapshot": oncocore_snapshot_digest(),
    }
    hashes: dict[str, str] = {}
    for step, step_spec in STEPS.items():
        parts = []
        for input_class in sorted(step_spec.input_classes):
            if input_class.startswith("config:"):
                path = assumptions.parent / input_class.split("config:", 1)[1]
                parts.append(_hash_path(path))
            else:
                parts.append(values[input_class])
        hashes[step] = sha256_hex(canonical_json(parts))
    return hashes


def _imported_project_modules(step_name: str) -> list[str]:
    """Модули проекта, которые шаг импортирует внутри себя (AST по исходнику функции).

    Функция-шаг импортирует реальные модули локально — по этим импортам строится
    «хэш кода шага»: правка модуля шага инвалидирует шаг (и его потомков через
    хэш артефакта), а правка чужого модуля — нет.
    """
    tree = ast.parse(textwrap.dedent(inspect.getsource(STEPS[step_name])))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            if node.module.split(".")[0] in {"radar", "contracts", "eval", "nets"}:
                modules.add(node.module)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] in {"radar", "contracts", "eval", "nets"}:
                    modules.add(alias.name)
    return sorted(modules)


def _same_file_helpers(step_name: str) -> bytes:
    """Исходники top-level функций ТОГО ЖЕ файла, кроме всех функций-шагов.

    step_code_hash хэширует исходник функции шага; но шаг делегирует helpers
    того же модуля (_dossier_for_program, _cohort_payload_for, …) — их правка
    тоже обязана инвалидовать шаг, иначе тёплый кэш отдаёт устаревший результат.
    """
    module = inspect.getmodule(STEPS[step_name])
    assert module is not None
    source = inspect.getsource(module)
    tree = ast.parse(source)
    step_names = {fn.__name__ for fn in STEPS.values()}
    chunks = [
        chunk
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name not in step_names
        and (chunk := ast.get_source_segment(source, node)) is not None
    ]
    return "\n".join(sorted(chunks)).encode("utf-8")


def step_code_hash(step_name: str, extra_module_files: dict[str, bytes] | None = None) -> str:
    """Хэш кода шага: исходник функции + helpers того же файла + импортируемые модули (F7.2).

    extra_module_files — подмена содержимого для тестов: ключ «module» — файл
    импортируемого модуля, ключ «helpers:<module>» — блок helper'ов собственного
    модуля шага. Правка того или другого обязана менять хэш (шаг + потомки).
    """
    digest = hashlib.sha256()
    digest.update(f"step:{step_name}\n".encode())
    digest.update(textwrap.dedent(inspect.getsource(STEPS[step_name])).encode())
    digest.update(b"helpers\0")
    step_module = STEPS[step_name].__module__
    injected_helpers = (extra_module_files or {}).get(f"helpers:{step_module}")
    digest.update(injected_helpers if injected_helpers is not None else _same_file_helpers(step_name))
    for module in _imported_project_modules(step_name):
        injected = (extra_module_files or {}).get(module)
        if injected is not None:
            digest.update(module.encode())
            digest.update(b"\0")
            digest.update(injected)
            digest.update(b"\0")
            continue
        spec = importlib.util.find_spec(module)
        origin = spec.origin if spec is not None else None
        if origin and origin.endswith(".py"):
            digest.update(module.encode())
            digest.update(b"\0")
            digest.update(Path(origin).read_bytes())
            digest.update(b"\0")
    return digest.hexdigest()


@dataclass
class _StepRun:
    """Результат прохода по DAG: хэши, разобранные артефакты, время шагов, cache-miss."""

    artifacts: dict[str, str]
    outputs: dict[str, dict[str, Any]]
    seconds: dict[str, float]
    recomputed: list[str] = field(default_factory=list)


def _execute_steps(
    ctx: StepContext,
    source_inputs: dict[str, str],
    step_config: dict[str, str],
    code_version: str,
    out: Path,
) -> _StepRun:
    """Топологический проход с кэшем по прямым входам (F7.2) и записью steps/*.json."""
    artifacts: dict[str, str] = {}
    outputs: dict[str, dict[str, Any]] = {}
    seconds: dict[str, float] = {}
    recomputed: list[str] = []

    for step in topological_order(PIPELINE_STEPS):
        direct_deps = DEPS[step]
        step_inputs = (
            dict(source_inputs) if not direct_deps else {f"artifact:{dep}": artifacts[dep] for dep in direct_deps}
        )
        step_code = f"{code_version}:{step_code_hash(step)}"
        key = cache_key(step, step_code, step_config.get(step, ""), step_inputs)
        started = time.monotonic()
        hit = load_artifact(key)
        if hit is None:
            content = STEPS[step]({dep: outputs[dep] for dep in direct_deps}, ctx)
            ref: ArtifactRef = store_artifact(key, content, step_name=step)
            recomputed.append(step)
        else:
            content, content_hash = hit
            ref = ArtifactRef(step_name=step, hash=content_hash)
        seconds[step] = round(time.monotonic() - started, 6)
        artifacts[step] = ref.hash
        try:
            outputs[step] = json.loads(content)
        except json.JSONDecodeError as e:
            raise PipelineError(f"артефакт шага {step} не JSON: {e}") from e
        atomic_write_text(out / "steps" / f"{step}.json", content)
        if step == "normalize":
            _write_unknown_vocabulary(out, outputs[step])
    return _StepRun(artifacts=artifacts, outputs=outputs, seconds=seconds, recomputed=recomputed)


def _ctx_payload(ctx: StepContext) -> dict[str, Any]:
    return {
        "from_dir": ctx.from_dir,
        "to_dir": ctx.to_dir,
        "assumptions_path": ctx.assumptions_path,
        "reference_dir": ctx.reference_dir,
        "calc_config": ctx.calc_config,
        "models_registry_path": ctx.models_registry_path,
    }


def _execute_steps_remote(
    ctx: StepContext,
    source_inputs: dict[str, str],
    step_config: dict[str, str],
    code_version: str,
    out: Path,
    *,
    client: Any,
    run_id: str,
    timeout: float = 120.0,
) -> _StepRun:
    """Тот же DAG, но шаги исполняет HTTP-воркер; артефакты приходят по HTTP."""
    from radar.orchestrator.remote_protocol import JobSpec

    artifacts: dict[str, str] = {}
    outputs: dict[str, dict[str, Any]] = {}
    seconds: dict[str, float] = {}
    recomputed: list[str] = []
    for step in topological_order(PIPELINE_STEPS):
        direct_deps = DEPS[step]
        step_inputs = (
            dict(source_inputs) if not direct_deps else {f"artifact:{dep}": artifacts[dep] for dep in direct_deps}
        )
        step_code = f"{code_version}:{step_code_hash(step)}"
        key = cache_key(step, step_code, step_config.get(step, ""), step_inputs)
        started = time.monotonic()
        hit = load_artifact(key)
        if hit is not None:
            content, content_hash = hit
        else:
            remote_content = client.artifact(key)
            if remote_content is not None:
                content = remote_content
            else:
                spec = JobSpec(
                    job_id=f"job-{step}-{key[:12]}-{run_id}",
                    run_id=run_id,
                    step=step,
                    cache_key=key,
                    deps={dep: outputs[dep] for dep in direct_deps},
                    ctx=_ctx_payload(ctx),
                    requires=sorted(requires(step)),
                )
                job_id = client.enqueue(spec)
                client.wait(job_id, timeout)
                remote_content = client.artifact(key)
                if remote_content is None:
                    raise PipelineError(f"remote: артефакт шага {step} не найден после job {job_id}")
                content = remote_content
            content_hash = store_artifact(key, content, step_name=step).hash
            recomputed.append(step)
        seconds[step] = round(time.monotonic() - started, 6)
        artifacts[step] = content_hash
        try:
            outputs[step] = json.loads(content)
        except json.JSONDecodeError as e:
            raise PipelineError(f"артефакт шага {step} не JSON: {e}") from e
        atomic_write_text(out / "steps" / f"{step}.json", content)
        if step == "normalize":
            _write_unknown_vocabulary(out, outputs[step])
    return _StepRun(artifacts=artifacts, outputs=outputs, seconds=seconds, recomputed=recomputed)


def _write_unknown_vocabulary(out: Path, normalize_payload: dict[str, Any]) -> None:
    """Журнал незнакомых значений словарей (F8.2): что не распознано — видно, не спрятано.

    Строки детерминированы (сортировка по record_id, rule_id, raw), файл лежит в
    каталоге прогона: data/run/<run_id>/unknown_vocabulary.jsonl.
    """
    entries: list[dict[str, str]] = []
    for side in ("from", "to"):
        for rid, payload in sorted(normalize_payload[side].items()):
            entries.extend(
                {
                    "record_id": rid,
                    "source_id": payload["source_id"],
                    "field": entry["rule_id"],
                    "raw": entry["input"],
                    "snapshot_side": side,
                }
                for entry in payload["rule_log"]
                if entry["rule_id"].endswith(".unknown")
            )
    entries.sort(key=lambda e: (e["snapshot_side"], e["record_id"], e["field"], e["raw"]))
    lines = [canonical_json(e) for e in entries]
    atomic_write_text(out / "unknown_vocabulary.jsonl", "\n".join(lines) + ("\n" if lines else ""))


def _materialize_run_files(out: Path, outputs: dict[str, dict[str, Any]], assumptions_path: str) -> None:
    """Файлы прогона из артефактов — КАЖДЫЙ прогон (кэш-hit не выполняет функцию шага).

    Шаги чистые: лог кандидатов и досье лежат В артефактах, файлы json/md/xlsx —
    их детерминированные производные; материализация байт-идентична (П9).
    """
    log_text = outputs.get("issue", {}).get("candidates_log", "")
    if log_text:
        atomic_write_text(out / "radar_candidates_log.jsonl", log_text)
    dossier_payload = outputs.get("dossier", {})
    if dossier_payload.get("stage") == "real" and dossier_payload.get("dossiers"):
        from radar.issue.dossier import materialize_dossiers

        materialize_dossiers(
            dossier_payload["dossiers"], outputs["calc"]["demands"], str(out / "dossiers"), assumptions_path
        )


def run_pipeline(
    snapshot_from: str | Path,
    snapshot_to: str | Path,
    *,
    assumptions_path: Path | str | None = None,
    reference_dir: Path | str | None = None,
    out_dir: Path | str | None = None,
    chain: HashChain | None = None,
    run_id: str | None = None,
    code_version: str = "v2",
    models_registry: Path | str | None = None,
    executor: str = "local",
    remote_client: Any | None = None,
    remote_timeout: float = 120.0,
) -> RunResult:
    """Прогон DAG по паре снимков. Без сети; детерминирован (тот же вход → те же хэши)."""
    from_dir = resolve_snapshot(str(snapshot_from))
    to_dir = resolve_snapshot(str(snapshot_to))
    assumptions = Path(assumptions_path or (source_root() / "config" / "calc_defaults.yml")).resolve()
    ref_dir = Path(reference_dir or (data_dir() / "reference")).resolve()
    rules = Path(assumptions.parent / "decide_rules.yml").resolve()
    models_path = Path(models_registry).resolve() if models_registry else project_root() / "models" / "registry.json"
    from nets.registry import models_digest

    models_hash = models_digest(models_path)
    if not assumptions.exists():
        raise PipelineError(f"конфиг допущений не найден: {assumptions}")
    if not rules.exists():
        raise PipelineError(f"конфиг правил решения не найден: {rules}")

    rid = run_id or f"run-{from_dir.name}-{to_dir.name}"
    out = Path(out_dir) if out_dir else run_dir(rid)
    out.mkdir(parents=True, exist_ok=True)

    snapshot_ids = [from_dir.name, to_dir.name]
    config_hash = config_hash_for(_config_bundle(assumptions, rules, ref_dir))
    lexicon = source_root() / "verticals" / "prostate" / "lexicon.yml"
    step_config = _step_config_hashes(assumptions, rules, ref_dir, lexicon, models_hash)
    chain = chain or HashChain(data_dir() / "artifacts" / "chain.jsonl")

    for path in (from_dir, to_dir):
        chain.append(
            ChainRecordType.SNAPSHOT,
            {
                "snapshot_id": path.name,
                "manifest_sha256": sha256_hex((path / "manifest.json").read_text(encoding="utf-8")),
            },
        )

    ctx = StepContext(
        from_dir=str(from_dir),
        to_dir=str(to_dir),
        assumptions_path=str(assumptions),
        reference_dir=str(ref_dir),
        calc_config=_calc_config(assumptions),
        out_dir=out,
        models_registry_path=str(models_path),
    )
    # Прямые входы шагов-источников: содержимое снимков (не имена!)
    source_inputs = {
        f"snapshot:{from_dir.name}": snapshot_content_hash(from_dir),
        f"snapshot:{to_dir.name}": snapshot_content_hash(to_dir),
    }
    if executor == "remote":
        if remote_client is None:
            raise PipelineError("executor=remote требует remote_client")
        run = _execute_steps_remote(
            ctx,
            source_inputs,
            step_config,
            code_version,
            out,
            client=remote_client,
            run_id=rid,
            timeout=remote_timeout,
        )
    else:
        run = _execute_steps(ctx, source_inputs, step_config, code_version, out)
    _materialize_run_files(out, run.outputs, str(assumptions))

    # W4-1: решение на КАЖДУЮ программу-кандидата
    decisions = {str(pk): dec for pk, dec in sorted(run.outputs["decide"]["decisions"].items())}
    for pk, dec in decisions.items():
        chain.append(
            ChainRecordType.DECISION,
            {
                "program_key": pk,
                "action": dec["action"],
                "basis": dec["primary_basis"],
                "rules": dec["triggered_rule_ids"],
            },
        )

    # F2.5: PRIORITY_CHANGE — только реальные снижения приоритета из выпуска
    for change in run.outputs["issue"].get("priority_changes", []):
        chain.append(
            ChainRecordType.PRIORITY_CHANGE,
            {
                "program_key": change["program_key"],
                "was": change["was"],
                "now": change["now"],
                "reason": change.get("reason", ""),
            },
        )

    stub_steps = sorted(step for step, payload in run.outputs.items() if payload.get("stage") == "stub")
    run_inputs = dict(source_inputs)
    run_inputs["assumptions"] = step_config["calc"]
    run_inputs["decide_rules"] = step_config["decide"]

    manifest = RunManifest(
        run_id=rid,
        started_at=datetime.now(UTC).isoformat(),
        git_sha=git_sha(source_root()),
        config_hash=config_hash,
        snapshot_ids=snapshot_ids,
        step_timings=run.seconds,
        doc_hashes=document_hashes(source_root()),
        input_hashes=run_inputs,
        output_hashes=dict(sorted(run.artifacts.items())),
        cost_cents=None,
        manual_edits=count_manual_edits(chain),
        extra={"stub_steps": ",".join(stub_steps)},
    )
    manifest_path = data_dir() / "artifacts" / f"{rid}.manifest.json"
    atomic_write_json(manifest_path, manifest.__dict__)
    # RUN пишется ПОСЛЕ файла манифеста: хэш связывает цепь с точным содержимым манифеста
    chain.append(
        ChainRecordType.RUN,
        {
            "run_id": rid,
            "manifest_sha256": sha256_hex(canonical_json(manifest.__dict__)),
            "config_hash": config_hash,
            "snapshot_ids": snapshot_ids,
            "stub_steps": stub_steps,
        },
    )

    enrich_status = {pk: entry["status"] for pk, entry in sorted(run.outputs["enrich"]["programs"].items())}
    mechanism_status = {pk: entry["status"] for pk, entry in sorted(run.outputs["mechanism"]["programs"].items())}
    result_payload = {
        "run_id": rid,
        "snapshot_ids": snapshot_ids,
        "snapshot_dirs": [str(from_dir), str(to_dir)],
        "reference_dir": str(ref_dir),  # recalc наследует справочники базы (D-02/D-08)
        "assumptions_path": str(assumptions),
        "artifacts": dict(sorted(run.artifacts.items())),
        "recomputed": sorted(run.recomputed),
        "stub_steps": stub_steps,
        "chain_tip": chain.tip(),
        "decisions": decisions,
        "enrich_status": enrich_status,
        "mechanism_status": mechanism_status,
        "models_registry": str(models_path),
        "model_status": run.outputs["resolve"].get("model", {}),
    }
    atomic_write_text(out / "run_result.json", canonical_json(result_payload))

    return RunResult(
        run_id=rid,
        issue=run.outputs["issue"]["issue"],
        dossiers=run.outputs["dossier"]["dossiers"],
        decisions=decisions,
        artifacts=run.artifacts,
        stub_steps=stub_steps,
        run_manifest_path=str(manifest_path),
        chain_tip=chain.tip(),
        out_dir=str(out),
        step_outputs=run.outputs,
        enrich_status=enrich_status,
        mechanism_status=mechanism_status,
        model_status=run.outputs["resolve"].get("model", {}),
        recomputed=sorted(run.recomputed),
    )
