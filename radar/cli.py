"""CLI «Радар» (МП §10.3): run | fixtures | recalc | dossier | verify-chain | eval-report | backup | status.

FIX F0.2/F0.3/F0.4: пути через radar.paths (cwd-независимость), без tempfile и
подделок; все команды работают с артефактами реального пайплайна (radar.pipeline),
а не с демо-объектами.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from decimal import Decimal
from pathlib import Path
from typing import Any

import typer
import yaml
from contracts.calc import DemandResult

from radar import __version__
from radar.paths import data_dir, run_dir, source_root

app = typer.Typer(name="radar", help="Радар перспективных лекарственных молекул", no_args_is_help=True)


def _run_path(run_ref: str) -> Path:
    """Прогон по id (data/run/<id>) или прямому пути; обязателен run_result.json."""
    direct = Path(run_ref)
    candidates = [direct, data_dir() / "run" / run_ref]
    for cand in candidates:
        if (cand / "run_result.json").exists():
            return cand
    typer.echo(f"прогон не найден: {run_ref} (нет run_result.json)", err=True)
    raise typer.Exit(code=2)


def _step_payload(run_path: Path, step: str) -> dict[str, Any]:
    path = run_path / "steps" / f"{step}.json"
    if not path.exists():
        typer.echo(f"в прогоне нет артефакта шага {step}: {path}", err=True)
        raise typer.Exit(code=2)
    payload: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return payload


@app.command()
def status() -> None:
    """Краткий статус: версия, наличие снимков, состояние цепи."""
    typer.echo(f"radar {__version__}")
    snapshots = sorted(p.name for p in (data_dir() / "snapshots").glob("*") if p.is_dir())
    typer.echo(f"snapshots: {', '.join(snapshots) if snapshots else 'нет (фикстуры — data/fixtures/snapshots)'}")
    chain = data_dir() / "artifacts" / "chain.jsonl"
    typer.echo(f"chain: {'есть' if chain.exists() else 'нет'}")


@app.command()
def verify_chain() -> None:
    """Независимая верификация hash-chain от genesis (МП §11)."""
    from radar.provenance.verify import verify_chain

    result = verify_chain()
    for line in result.lines:
        typer.echo(line)
    raise typer.Exit(code=0 if result.ok else 1)


@app.command()
def run(  # noqa: PLR0917 — CLI-опции
    from_snapshot: str = typer.Option(..., "--from", help="snapshot_id начала периода"),
    to_snapshot: str = typer.Option(..., "--to", help="snapshot_id конца периода"),
    out: str = typer.Option("", "--out", help="каталог прогона (по умолчанию data/run/<run_id>)"),
    reference: str = typer.Option("", "--reference", help="каталог справочников (иначе data/reference)"),
    models_registry: str = typer.Option("", "--models-registry", help="реестр микросетей (иначе models/registry.json)"),
    executor: str = typer.Option("local", "--executor", help="local | remote"),
    remote_url: str = typer.Option("", "--remote-url", help="URL координатора для executor=remote"),
    remote_token: str = typer.Option("", "--remote-token", envvar="RADAR_REMOTE_TOKEN"),
    run_id: str = typer.Option("", "--run-id", help="явный run_id (для remote worker)"),
) -> None:
    """Прогон пайплайна по паре снимков: реальные шаги DAG + честные stub-статусы."""
    from radar.pipeline import PipelineError, run_pipeline

    typer.echo(f"run {from_snapshot} -> {to_snapshot}")
    client = None
    if executor == "remote":
        from radar.orchestrator.remote_client import RemoteClient

        if not remote_url:
            typer.echo("executor=remote требует --remote-url", err=True)
            raise typer.Exit(code=2)
        client = RemoteClient(base_url=remote_url, token=remote_token)
    try:
        res = run_pipeline(
            from_snapshot,
            to_snapshot,
            out_dir=out or None,
            reference_dir=Path(reference) if reference else None,
            models_registry=models_registry or None,
            run_id=run_id or None,
            executor=executor,
            remote_client=client,
        )
    except PipelineError as e:
        typer.echo(f"ошибка: {e}", err=True)
        raise typer.Exit(code=1) from e
    for step, artifact_hash in res.artifacts.items():
        mark = " (stub)" if step in res.stub_steps else ""
        typer.echo(f"  {step}: {artifact_hash[:12]}{mark}")
    for program_key, decision in res.decisions.items():
        typer.echo(f"решение {program_key}: {decision['action']} — {decision['primary_basis']}")
    statuses = Counter(res.enrich_status.values())
    summary = ", ".join(f"{name}: {count}" for name, count in sorted(statuses.items()))
    typer.echo(f"COMPUTED-факты (плагины): {summary or 'программ нет'}")
    if res.stub_steps:
        typer.echo(f"не реализовано (честно): {', '.join(res.stub_steps)} — Волны 2–4")
    typer.echo(f"артефакты прогона: {res.out_dir}")
    typer.echo(f"run manifest: {res.run_manifest_path}")


@app.command("fixtures")
def fixtures_build(
    out: str = typer.Option("", "--out", help="каталог для снимков A/B (по умолчанию data/fixtures/snapshots)"),
) -> None:
    """Построить детерминированные снимки A/B (для e2e и демонстрации без сети)."""
    from radar.ingest.fixtures import SNAPSHOT_A, SNAPSHOT_B, snapshot_a, snapshot_b
    from radar.ingest.loader import write_snapshot

    target = Path(out) if out else data_dir() / "fixtures" / "snapshots"
    write_snapshot(target / SNAPSHOT_A, *snapshot_a())
    write_snapshot(target / SNAPSHOT_B, *snapshot_b())
    typer.echo(f"снимки: {target}/{SNAPSHOT_A}, {target}/{SNAPSHOT_B}")


@app.command()
def demo() -> None:
    """Демонстрация без сети (F1.2): фикстуры → снапшот знаний → полный прогон → досье."""
    from radar.ingest.fixtures import SNAPSHOT_A, SNAPSHOT_B, snapshot_a, snapshot_b
    from radar.ingest.loader import write_snapshot
    from radar.pipeline import PipelineError, run_pipeline

    snap_dir = data_dir() / "fixtures" / "snapshots"
    write_snapshot(snap_dir / SNAPSHOT_A, *snapshot_a())
    write_snapshot(snap_dir / SNAPSHOT_B, *snapshot_b())
    typer.echo(f"снимки-фикстуры: {snap_dir}")
    knowledge = data_dir() / "artifacts" / "oncocore-snapshot-v1.json"
    mechanism = data_dir() / "artifacts" / "oncocore-snapshot-v2.json"
    emitter = source_root() / "oncocore" / "scripts" / "make_snapshot.py"
    if emitter.exists():  # ADR-0012/0017: эмиттер oncocore офлайн (stdlib)
        import subprocess
        import sys

        knowledge.parent.mkdir(parents=True, exist_ok=True)
        if not knowledge.exists():
            subprocess.run(  # noqa: S603
                [sys.executable, str(emitter), "--now", f"{SNAPSHOT_B}T00:00:00+00:00", "--out", str(knowledge)],
                check=False,
                capture_output=True,
                text=True,
            )
        if not mechanism.exists():
            subprocess.run(  # noqa: S603
                [
                    sys.executable,
                    str(emitter),
                    "--schema",
                    "2",
                    "--now",
                    f"{SNAPSHOT_B}T00:00:00+00:00",
                    "--out",
                    str(mechanism),
                ],
                check=False,
                capture_output=True,
                text=True,
            )
    typer.echo(f"снапшот знаний v1: {knowledge}{' (есть)' if knowledge.exists() else ' (нет — rule-only)'}")
    typer.echo(f"снапшот механизма v2: {mechanism}{' (есть)' if mechanism.exists() else ' (нет — rule-only)'}")
    # справочники-фикстуры — ЧАСТЬ ИСХОДНИКОВ (git-tracked), а не состояния
    fixtures_reference = source_root() / "data" / "fixtures" / "reference"
    try:
        res = run_pipeline(SNAPSHOT_A, SNAPSHOT_B, run_id="demo", reference_dir=fixtures_reference)
    except PipelineError as e:
        typer.echo(f"ошибка: {e}", err=True)
        raise typer.Exit(code=1) from e
    typer.echo(f"прогон: {res.out_dir} (шаги: {len(res.artifacts)}, заглушек: {len(res.stub_steps)})")
    statuses = Counter(res.enrich_status.values())
    summary = ", ".join(f"{name}: {count}" for name, count in sorted(statuses.items()))
    typer.echo(f"COMPUTED-факты (плагины): {summary or 'программ нет'}")
    mbe = Counter(res.mechanism_status.values())
    mbe_summary = ", ".join(f"{name}: {count}" for name, count in sorted(mbe.items()))
    typer.echo(f"Механизм и практика РФ (снапшот v2): {mbe_summary or 'программ нет'}")
    typer.echo("пересчёт: uv run radar recalc --run demo price_per_pack=50000")


@app.command()
def recalc(
    run_ref: str = typer.Option(..., "--run", help="прогон, чьи снимки пересчитываем"),
    overrides: list[str] = typer.Argument(help="key=value, напр. price_per_pack=50000"),
) -> None:
    """Полный повторный прогон с изменёнными допущениями (F1: recalc = rerun, не partial)."""
    from radar.pipeline import PipelineError, run_pipeline

    previous = _run_path(run_ref)
    prev_result = json.loads((previous / "run_result.json").read_text(encoding="utf-8"))
    prev_artifacts: dict[str, str] = prev_result["artifacts"]
    snapshot_ids: list[str] = prev_result["snapshot_ids"]
    saved_dirs = [Path(p) for p in prev_result["snapshot_dirs"]]
    # Пересчёт идёт по тем же снимкам: сначала сохранённые пути прогона, иначе — по id
    snapshot_specs = [
        str(path) if (path / "manifest.json").exists() else sid
        for path, sid in zip(saved_dirs, snapshot_ids, strict=True)
    ]

    base_cfg = source_root() / "config" / "calc_defaults.yml"
    raw: dict[str, Any] = yaml.safe_load(base_cfg.read_text(encoding="utf-8"))
    for token in overrides:
        if "=" not in token:
            typer.echo(f"формат key=value: {token}", err=True)
            raise typer.Exit(code=2)
        key, value = token.split("=", 1)
        if key not in raw["assumptions"]:
            typer.echo(f"нет такого допущения: {key}", err=True)
            raise typer.Exit(code=2)
        for bound in ("low", "base", "high"):
            raw["assumptions"][key][bound] = float(Decimal(value))

    digest = hashlib.sha256(
        json.dumps({"run": snapshot_ids, "overrides": sorted(overrides)}, sort_keys=True).encode()
    ).hexdigest()[:12]
    out = run_dir(f"recalc-{digest}")
    cfg_dir = out / "config"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    (cfg_dir / "calc_defaults.yml").write_text(
        yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    # Полный альтернативный набор конфигов: шаги читают свои файлы из этого каталога
    for config_file in (source_root() / "config").glob("*.yml"):
        target = cfg_dir / config_file.name
        if not target.exists():
            target.write_text(config_file.read_text(encoding="utf-8"), encoding="utf-8")
    try:
        # D-02/D-08: справочники НАСЛЕДУЮТСЯ у базового прогона — иначе recalc
        # молча терял их и пересчитывал cohort/competitors
        res = run_pipeline(
            snapshot_specs[0],
            snapshot_specs[1],
            assumptions_path=cfg_dir / "calc_defaults.yml",
            reference_dir=prev_result.get("reference_dir") or None,
            out_dir=out,
            models_registry=prev_result.get("models_registry") or None,
        )
    except PipelineError as e:
        typer.echo(f"ошибка: {e}", err=True)
        raise typer.Exit(code=1) from e

    recomputed = [step for step, h in res.artifacts.items() if prev_artifacts.get(step) != h]
    _print_recalc_report(previous, Path(res.out_dir), prev_result, res.decisions)
    typer.echo(f"пересчитано: {', '.join(recomputed) or 'ничего'}")
    typer.echo(f"артефакты прогона: {res.out_dir}")


def _print_recalc_report(
    previous: Path, new_out: Path, prev_result: dict[str, Any], new_decisions: dict[str, Any]
) -> None:
    """W0-e (D-08): «было → стало» по каждой программе — сценарии/действие/пороги."""
    from radar.format import format_money

    prev_calc = json.loads((previous / "steps" / "calc.json").read_text(encoding="utf-8"))
    calc_payload = _step_payload(new_out, "calc")
    prev_decisions = prev_result.get("decisions", {})
    for pk in sorted(calc_payload["demands"]):
        if pk not in prev_calc["demands"]:
            continue
        demand = DemandResult.model_validate(calc_payload["demands"][pk]["scenarios"]["base"])
        prev_demand = DemandResult.model_validate(prev_calc["demands"][pk]["scenarios"]["base"])
        if demand.not_defined:
            typer.echo(f"{pk}: расчёт не определён (нет численности когорты)")
            continue
        for scenario in ("pessimistic", "base", "optimistic"):
            was = Decimal(prev_calc["demands"][pk]["scenarios"][scenario]["revenue"])
            now = Decimal(calc_payload["demands"][pk]["scenarios"][scenario]["revenue"])
            if was != now:
                typer.echo(f"выручка {pk} [{scenario}]: {format_money(was)} → {format_money(now)} ₽")
        was_action = prev_decisions.get(pk, {}).get("action")
        now_action = new_decisions.get(pk, {}).get("action")
        if was_action != now_action:
            typer.echo(f"действие {pk}: {was_action} → {now_action}")
        thresholds = prev_decisions.get(pk, {}).get("facts", {}).get("thresholds", {})
        rev_watch = Decimal(str(thresholds.get("revenue_watch", "10000000")))
        treated_watch = int(thresholds.get("treated_watch", 100))
        if (prev_demand.revenue_horizon_total >= rev_watch) != (demand.revenue_horizon_total >= rev_watch):
            typer.echo(
                f"порог пересечён {pk} [revenue_watch]: "
                f"{format_money(prev_demand.revenue_horizon_total)} → {format_money(demand.revenue_horizon_total)}"
            )
        if (prev_demand.treated >= treated_watch) != (demand.treated >= treated_watch):
            typer.echo(f"порог пересечён {pk} [treated_watch]: {prev_demand.treated} → {demand.treated}")


@app.command()
def dossier(
    program_key: str,
    run_ref: str = typer.Option(..., "--run", help="прогон, из которого берём досье"),
) -> None:
    """Досье программы из артефакта прогона (JSON + MD); stub — честный отказ."""
    from contracts.dossier import Dossier

    from radar.issue.dossier import render_markdown
    from radar.provenance.atomic import atomic_write_json, atomic_write_text

    run_path = _run_path(run_ref)
    payload = _step_payload(run_path, "dossier")
    if payload.get("stage") == "stub":
        typer.echo(f"досье ещё не строится: {payload['reason']}", err=True)
        raise typer.Exit(code=1)
    if program_key not in payload["dossiers"]:
        typer.echo(f"в прогоне нет досье для {program_key}", err=True)
        raise typer.Exit(code=1)
    dossier_doc = Dossier.model_validate(payload["dossiers"][program_key])
    calc_payload = _step_payload(run_path, "calc")
    demand = DemandResult.model_validate(calc_payload["demands"][program_key]["scenarios"]["base"])
    out = run_path / "dossiers"
    atomic_write_json(out / f"{program_key}.json", dossier_doc.model_dump(mode="json"))
    atomic_write_text(out / f"{program_key}.md", render_markdown(dossier_doc, demand))
    typer.echo(f"досье: {out}/{program_key}.md")
    xlsx = out / f"dossier-{program_key}.xlsx"
    if xlsx.exists():
        typer.echo(f"модель XLSX: {xlsx}")


@app.command()
def eval_report(out: str = "") -> None:
    """Автоотчёт эвала (МП §12): метрики со статусами + fail-path."""
    from eval.report import build_report

    from radar.provenance.atomic import atomic_write_text

    target = Path(out) if out else data_dir() / "artifacts" / "eval-report.md"
    empty = build_report([], [])
    atomic_write_text(target, empty.render_markdown() + "\n")
    typer.echo(f"отчёт: {target} (реестр наполняется в eval/)")


@app.command()
def worker(
    coordinator: str = typer.Option(..., help="URL координатора, напр. http://127.0.0.1:8080"),
    token: str = typer.Option("", envvar="RADAR_REMOTE_TOKEN"),
    capabilities: str = typer.Option("cpu,io", help="capabilities через запятую"),
    run_id: str | None = typer.Option(None, help="ограничить задачи одним run_id"),
    once: bool = typer.Option(False, help="взять один job и выйти"),
) -> None:
    """HTTP-воркер RemoteExecutor: pull задач по lease, исполнение allowlist-шагов."""
    from radar.orchestrator.remote_client import RemoteClient
    from radar.orchestrator.worker import RemoteWorker

    caps = [item.strip() for item in capabilities.split(",") if item.strip()]
    client = RemoteClient(base_url=coordinator, token=token)
    remote = RemoteWorker(client, f"worker-{__import__('os').getpid()}", caps)
    if once:
        worked = remote.run_once(run_id)
        typer.echo("job выполнен" if worked else "очередь пуста")
        return
    typer.echo(f"worker: {coordinator} capabilities={caps}")
    remote.run_forever(run_id)


@app.command()
def backup() -> None:
    """Бэкап состояния: SQLite .backup → gzip → ротация (МЗ §42.2)."""
    from radar.orchestrator.backup import backup_db, rotate_backups, write_backup_manifest

    db = data_dir() / "artifacts" / "queue.db"
    out = data_dir() / "backups"
    if not db.exists():
        typer.echo("queue.db отсутствует — нечего бэкапить (запусти пайплайн)")
        raise typer.Exit(code=0)
    gz = backup_db(db, out)
    removed = rotate_backups(out)
    write_backup_manifest(out, [gz])
    typer.echo(f"бэкап: {gz}; удалено старых: {len(removed)}")


if __name__ == "__main__":
    app()
