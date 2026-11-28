"""CLI «Радар» (МП §10.3): run | recalc | dossier | verify-chain | eval-report | backup | status.

FIX F0.2/F0.3/F0.4: пути через radar.paths (cwd-независимость), без tempfile и
SimpleNamespace; демо-досье собирается из реальных контрактов и provenance фикстур.
Полный пайплайн — Волна 1 (radar/pipeline.py).
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import typer
from contracts.base import Field, FieldStatus, Provenance
from contracts.calc import DemandResult, DemandViewKind, ScenarioKind
from contracts.cohort import Cohort
from contracts.decision import ActionJustification, Decision, DecisionFacts
from contracts.dossier import (
    CompetitorMap,
    Dossier,
    EvidenceBlock,
    Gap,
    MarketPotential,
    ProductHypothesis,
    Regimen,
)
from contracts.entities import RightsRecord
from contracts.enums import RecommendationAction

from radar import __version__
from radar.paths import data_dir

app = typer.Typer(name="radar", help="Радар перспективных лекарственных молекул", no_args_is_help=True)


def _fixture_provenance() -> Provenance:
    """Provenance первой trial-записи фикстуры A (реальный raw_sha256 записи)."""
    from radar.ingest.fixtures import snapshot_a

    _, records = snapshot_a()
    trial = next(r for r in records if r.kind == "trial")
    return trial.provenance


def _demo_cohort(dossier_id: str, provenance: Provenance) -> Cohort:
    return Cohort(
        cohort_key=dossier_id,
        tumor="C61",
        histology=Field(status=FieldStatus.UNKNOWN),
        disease_state=Field(status=FieldStatus.KNOWN, value="mcrpc", provenance=[provenance]),
        metastasis=Field(status=FieldStatus.UNKNOWN),
        hormone_sensitivity=Field(status=FieldStatus.UNKNOWN),
        line_of_therapy=Field(status=FieldStatus.UNKNOWN),
        prior_therapy=Field(status=FieldStatus.UNKNOWN),
        prior_response=Field(status=FieldStatus.UNKNOWN),
        progression_event=Field(status=FieldStatus.UNKNOWN),
        biomarkers={},
        ecog=Field(status=FieldStatus.UNKNOWN),
    )


def _demo_dossier(dossier_id: str, molecule: str, demand: DemandResult) -> Dossier:
    """Демо-досье из РЕАЛЬНЫХ контрактов (FIX F1.3-preview): числа — из compute(config),
    провенанс — из записи фикстуры; никакой инъекции литералов."""
    provenance = _fixture_provenance()
    decision = Decision(
        program_key=f"p-{molecule}",
        cohort_key=dossier_id,
        action=RecommendationAction.DEVELOP,
        primary_basis=(
            f"пороги пройдены (учебный кейс config/calc_defaults.yml), "
            f"доказательства grade A (фикстура); выручка {demand.revenue} ₽"
        ),
        primary_risk="клиническая неопределённость; год запуска (Assumption launch_year)",
        revisit_condition="пересмотр при смене цены/доли назначений (recalc)",
        triggered_rule_ids=["R-revenue-watch-floor", "R-treated-watch-floor"],
        justification=ActionJustification(),
        includes_launch_year=True,
        includes_clinical_uncertainty=True,
        includes_rights_limits=False,
        limited_by_unknown_profile=True,
        facts=DecisionFacts(
            launch_year=int(demand.launch_year),
            revenue_pessimistic=demand.revenue,
            revenue_base=demand.revenue,
            revenue_optimistic=demand.revenue,
            revenue_horizon_total=demand.revenue_horizon_total,
            thresholds={},
            evidence_grade="A",
            comparable="partial",
        ),
    )
    return Dossier(
        dossier_id=dossier_id,
        molecule=molecule,
        as_of="2026-10-31",
        cohort=_demo_cohort(dossier_id, provenance),
        regimen=Regimen(
            molecule=molecule,
            administration="схема — из инструкции/протокола (TODO_HUMAN)",
            comparator_regimens=[],
            provenance=[provenance],
        ),
        evidence=EvidenceBlock(
            trial_keys=["t-demo"],
            comparable="partial",
            comparability_reasons=["фикстурный контур демо"],
            grade="A",
            grade_basis="дизайн",
            source_refs=[],
        ),
        competitors=CompetitorMap(
            cohort_key=dossier_id,
            line_of_therapy="unknown",
            rf_registered=[],
            rf_data_available=False,
            world_programs=[],
            guidelines=[],
            source_refs=[],
        ),
        market_potential=MarketPotential(
            rf_difference_vs_available="данных нет — TODO_HUMAN",
            patent_protection="данных нет — TODO_HUMAN (RightsRecord.unknown)",
            world_market="данных нет — TODO_HUMAN",
            rf_market="данных нет — TODO_HUMAN",
            source_ids=[],
        ),
        rights=RightsRecord(
            molecule=molecule,
            status=Field(status=FieldStatus.UNKNOWN),  # UNKNOWN не несёт значения (МП П3)
            holder=Field(status=FieldStatus.UNKNOWN),
            territory=Field(status=FieldStatus.UNKNOWN),
            rospatent_numbers=Field(status=FieldStatus.UNKNOWN),
            eapv_numbers=Field(status=FieldStatus.UNKNOWN),
            expiry_date=Field(status=FieldStatus.UNKNOWN),
            provenance=[provenance],
        ),
        ru_demand=demand,
        decision=decision,
        product_hypothesis=ProductHypothesis(
            statement="учебная гипотеза демо-контура",
            next_step="прогнать пайплайн на реальных срезах (после парсеров)",
            revisit_condition="пересмотр при смене цены/доли назначений (recalc)",
            source_ids=[],
        ),
        gaps=[Gap(what="реальная численность mCRPC", affects="расчёт", how_to_close="онкорегистры — TODO_HUMAN")],
        contradictions=[],
        unavailable=[],
        assumption_keys=list(demand.assumption_keys),
    )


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
def run(
    from_snapshot: str = typer.Option(..., "--from", help="snapshot_id начала периода"),
    to_snapshot: str = typer.Option(..., "--to", help="snapshot_id конца периода"),
) -> None:
    """Прогон пайплайна по паре снимков: фикстуры → diff → выпуск (демо-контур без сети).

    FIX F0.4: временные файлы — data/run/<run_id>/, не /tmp.
    Полный пайплайн — Волна 1 (radar.pipeline.run_pipeline).
    """
    from radar.ingest.diff import diff_mapped
    from radar.ingest.fixtures import snapshot_a, snapshot_b
    from radar.ingest.loader import load_snapshot_mapped, write_snapshot
    from radar.issue.builder import build_issue
    from radar.paths import run_dir

    typer.echo(f"run {from_snapshot} -> {to_snapshot}")
    run_path = run_dir(f"demo-{from_snapshot}-{to_snapshot}")
    write_snapshot(run_path / "A", *snapshot_a())
    write_snapshot(run_path / "B", *snapshot_b())
    mapped_a = load_snapshot_mapped(run_path / "A")
    mapped_b = load_snapshot_mapped(run_path / "B")
    diff = diff_mapped(mapped_a, mapped_b)
    issue = build_issue(diff, {}, {}, candidates_log_path=str(run_path / "radar_candidates_log.jsonl"))
    typer.echo(f"кандидатов: {issue.candidates_count}" + (" (честно меньше 3)" if issue.honest_shortage else ""))
    typer.echo(f"недоступные источники: {', '.join(issue.unavailable_sources) or 'нет'}")
    for section, signals in issue.sections.items():
        typer.echo(f"  {section}: {len(signals)} сигналов")
    if mapped_b.dropped_future:
        typer.echo(f"  point-in-time фильтр: отброшено из будущего — {', '.join(mapped_b.dropped_future)}")
    for t in list(diff.status_transitions)[:8]:
        typer.echo(f"  {t['record_id']}: {t['from']} → {t['to']}")
    if diff.results_appeared:
        typer.echo(f"  впервые опубликованы результаты: {', '.join(diff.results_appeared)}")
    typer.echo(f"артефакты прогона: {run_path}")


@app.command()
def recalc(overrides: list[str] = typer.Argument(help="key=value, напр. price_per_pack=50000")) -> None:
    """Пересчёт при изменении исходных условий + diff + пороги (объяснение без LLM)."""
    from contracts.calc import Override

    from radar.calc.inputs import load_assumptions, load_calc_config, load_thresholds
    from radar.calc.recalc import recalc
    from radar.paths import config_dir

    parsed: list[Override] = []
    for token in overrides:
        if "=" not in token:
            typer.echo(f"формат key=value: {token}", err=True)
            raise typer.Exit(code=2)
        key, raw = token.split("=", 1)
        parsed.append(Override(key=key, value=Decimal(raw), scenario=None))
    out = recalc(
        values_before=load_assumptions(config_dir() / "calc_defaults.yml"),
        overrides=parsed,
        scenario=ScenarioKind.BASE,
        view_before=DemandViewKind.COHORT,
        view_after=DemandViewKind.COHORT,
        thresholds=load_thresholds(config_dir() / "calc_defaults.yml"),
        config=load_calc_config(config_dir() / "calc_defaults.yml"),
    )
    typer.echo(f"выручка: {out.before.result.revenue} → {out.after.result.revenue} ₽ (без LLM)")
    typer.echo(f"объяснение: {out.explanation}")


@app.command()
def dossier(dossier_id: str, molecule: str = "ZX-1042") -> None:
    """Досье кандидата: JSON + MD (реальные контракты, шаблонная проза + grounding)."""
    from radar.calc.engine import compute
    from radar.calc.inputs import load_assumptions
    from radar.issue.dossier import render_markdown
    from radar.paths import config_dir, data_dir
    from radar.provenance.atomic import atomic_write_json, atomic_write_text

    values = load_assumptions(config_dir() / "calc_defaults.yml")
    res = compute(values, ScenarioKind.BASE, DemandViewKind.COHORT, cohort_key=dossier_id)
    out = data_dir() / "artifacts"
    out.mkdir(parents=True, exist_ok=True)
    demo = _demo_dossier(dossier_id, molecule, res.result)
    atomic_write_json(out / f"dossier-{dossier_id}.json", demo.model_dump(mode="json"))
    atomic_write_text(out / f"dossier-{dossier_id}.md", render_markdown(demo, res.result))
    typer.echo(f"досье: {out}/dossier-{dossier_id}.md")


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
