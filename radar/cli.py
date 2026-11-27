"""CLI «Радар» (МП §10.3): run | recalc | dossier | verify-chain | eval-report | backup | status."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import typer
from contracts.base import Field, FieldStatus
from contracts.calc import DemandResult, DemandViewKind, ScenarioKind
from contracts.cohort import Cohort
from contracts.decision import ActionJustification, Decision
from contracts.dossier import EvidenceBlock, Gap
from contracts.enums import RecommendationAction

from radar import __version__

app = typer.Typer(name="radar", help="Радар перспективных лекарственных молекул", no_args_is_help=True)

DATA_DIR = Path("data")


def _demand(dossier_id: str) -> DemandResult:
    return DemandResult(
        cohort_key=dossier_id,
        scenario=ScenarioKind.BASE,
        view=DemandViewKind.COHORT,
        eligible=1000,
        access_share=Decimal("0.6"),
        prescribing_share=Decimal("0.2"),
        treated=120,
        patient_months=Decimal("720"),
        packs=Decimal("720"),
        net_price_per_pack=Decimal("40000"),
        revenue=Decimal("28800000"),
        assumption_keys=["eligible", "price_per_pack"],
    )


def _dossier_stub(dossier_id: str, molecule: str) -> SimpleNamespace:
    """Минимальное досье для демо-контура CLI (полное — radar.issue.dossier, Ф5)."""
    provenance = [
        {
            "source_id": "fixtures",
            "record_locator": "demo",
            "ingest_date": "2026-10-31",
            "raw_sha256": "0" * 64,
            "snapshot_id": "2026-10-31",
        }
    ]
    decision = Decision(
        program_key=f"p-{molecule}",
        cohort_key=dossier_id,
        action=RecommendationAction.DEVELOP,
        primary_basis="пороги пройдены (учебный кейс), доказательства grade A (фикстура)",
        primary_risk="клиническая неопределённость; год запуска (Assumption launch_year)",
        revisit_condition="пересмотр при смене цены/доли назначений (recalc)",
        triggered_rule_ids=["R-revenue-watch-floor", "R-treated-watch-floor"],
        justification=ActionJustification(),
        includes_launch_year=True,
        includes_clinical_uncertainty=True,
        includes_rights_limits=False,
        limited_by_unknown_profile=True,
    )
    dossier = SimpleNamespace(
        dossier_id=dossier_id,
        molecule=molecule,
        as_of="2026-10-31",
        cohort=Cohort(
            cohort_key=dossier_id,
            tumor="C61",
            histology=Field(status=FieldStatus.UNKNOWN),
            disease_state=Field(status=FieldStatus.KNOWN, value="mcrpc", provenance=provenance),
            metastasis=Field(status=FieldStatus.UNKNOWN),
            hormone_sensitivity=Field(status=FieldStatus.UNKNOWN),
            line_of_therapy=Field(status=FieldStatus.UNKNOWN),
            prior_therapy=Field(status=FieldStatus.UNKNOWN),
            prior_response=Field(status=FieldStatus.UNKNOWN),
            progression_event=Field(status=FieldStatus.UNKNOWN),
            biomarkers={},
            ecog=Field(status=FieldStatus.UNKNOWN),
        ),
        decision=decision,
        evidence=EvidenceBlock(
            trial_keys=["t-demo"],
            comparable="partial",
            comparability_reasons=["фикстурный контур демо"],
            grade="A",
            grade_basis="дизайн",
            source_refs=[],
        ),
        gaps=[Gap(what="реальная численность mCRPC", affects="расчёт", how_to_close="онкорегистры — TODO_HUMAN")],
        contradictions=[],
        unavailable=[],
        assumption_keys=["eligible", "price_per_pack"],
    )
    dossier.model_dump_json = lambda indent=2: json.dumps(  # type: ignore[method-assign]
        {"dossier_id": dossier_id, "molecule": molecule, "as_of": "2026-10-31"},
        ensure_ascii=False,
        indent=indent,
    )
    return dossier


@app.command()
def status() -> None:
    """Краткий статус: версия, наличие снимков, состояние цепи."""
    typer.echo(f"radar {__version__}")
    snapshots = sorted(p.name for p in (DATA_DIR / "snapshots").glob("*") if p.is_dir())
    typer.echo(f"snapshots: {', '.join(snapshots) if snapshots else 'нет (фикстуры — data/fixtures/snapshots)'}")
    chain = DATA_DIR / "artifacts" / "chain.jsonl"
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
    """Прогон пайплайна по паре снимков: фикстуры → diff → выпуск (демо-контур без сети)."""
    from radar.ingest.diff import diff_mapped
    from radar.ingest.fixtures import snapshot_a, snapshot_b
    from radar.ingest.loader import load_snapshot_mapped, write_snapshot
    from radar.issue.builder import build_issue

    typer.echo(f"run {from_snapshot} -> {to_snapshot}")
    tmp2 = Path(__import__("tempfile").mkdtemp())
    write_snapshot(tmp2 / "A", *snapshot_a())
    write_snapshot(tmp2 / "B", *snapshot_b())
    mapped_a = load_snapshot_mapped(tmp2 / "A")
    mapped_b = load_snapshot_mapped(tmp2 / "B")
    diff = diff_mapped(mapped_a, mapped_b)
    issue = build_issue(diff, {}, {})
    typer.echo(f"кандидатов: {issue.candidates_count}" + (" (честно меньше 3)" if issue.honest_shortage else ""))
    typer.echo(f"недоступные источники: {', '.join(issue.unavailable_sources) or 'нет'}")
    for section, signals in issue.sections.items():
        typer.echo(f"  {section}: {len(signals)} сигналов")
    if mapped_b.dropped_future:
        typer.echo(f"  point-in-time фильтр: отброшено из будущего — {', '.join(mapped_b.dropped_future)}")
    transitions = list(diff.status_transitions)
    if transitions:
        typer.echo("  статус-переходы:")
        for t in transitions[:8]:
            typer.echo(f"    {t['record_id']}: {t['from']} → {t['to']}")
    if diff.results_appeared:
        typer.echo(f"  впервые опубликованы результаты: {', '.join(diff.results_appeared)}")


@app.command()
def recalc(overrides: list[str] = typer.Argument(help="key=value, напр. price_per_pack=50000")) -> None:
    """Пересчёт при изменении исходных условий + diff + пороги (объяснение без LLM)."""
    from contracts.calc import Override

    from radar.calc.inputs import load_assumptions, load_thresholds
    from radar.calc.recalc import recalc

    parsed: list[Override] = []
    for token in overrides:
        if "=" not in token:
            typer.echo(f"формат key=value: {token}", err=True)
            raise typer.Exit(code=2)
        key, raw = token.split("=", 1)
        parsed.append(Override(key=key, value=Decimal(raw), scenario=None))
    out = recalc(
        values_before=load_assumptions("config/calc_defaults.yml"),
        overrides=parsed,
        scenario=ScenarioKind.BASE,
        view_before=DemandViewKind.COHORT,
        view_after=DemandViewKind.COHORT,
        thresholds=load_thresholds("config/calc_defaults.yml"),
    )
    typer.echo(f"выручка: {out.before.result.revenue} → {out.after.result.revenue} ₽ (без LLM)")
    typer.echo(f"объяснение: {out.explanation}")


@app.command()
def dossier(dossier_id: str, molecule: str = "ZX-1042") -> None:
    """Досье кандидата: JSON + MD в data/artifacts (шаблонная проза + grounding)."""
    from radar.calc.engine import compute
    from radar.calc.inputs import load_assumptions
    from radar.issue.dossier import render_markdown
    from radar.provenance.atomic import atomic_write_json, atomic_write_text

    values = load_assumptions("config/calc_defaults.yml")
    res = compute(values, ScenarioKind.BASE, DemandViewKind.COHORT, cohort_key=dossier_id)
    out = DATA_DIR / "artifacts"
    out.mkdir(parents=True, exist_ok=True)
    payload = {
        "dossier_id": dossier_id,
        "molecule": molecule,
        "as_of": "2026-10-31",
        "demand": res.result.model_dump(mode="json"),
        "note": "полное досье с пятью разделами — radar.issue.dossier",
    }
    atomic_write_json(out / f"dossier-{dossier_id}.json", payload)
    atomic_write_text(
        out / f"dossier-{dossier_id}.md", render_markdown(_dossier_stub(dossier_id, molecule), res.result)
    )
    typer.echo(f"досье: {out}/dossier-{dossier_id}.md")


@app.command()
def eval_report(out: str = "data/artifacts/eval-report.md") -> None:
    """Автоотчёт эвала (МП §12): метрики со статусами + fail-path."""
    from eval.report import build_report

    from radar.provenance.atomic import atomic_write_text

    empty = build_report([], [])
    atomic_write_text(out, empty.render_markdown() + "\n")
    typer.echo(f"отчёт: {out} (реестр наполняется в eval/)")


@app.command()
def backup() -> None:
    """Бэкап состояния: SQLite .backup → gzip → ротация (МЗ §42.2)."""
    from radar.orchestrator.backup import backup_db, rotate_backups, write_backup_manifest

    db = DATA_DIR / "artifacts" / "queue.db"
    out = DATA_DIR / "backups"
    if not db.exists():
        typer.echo("queue.db отсутствует — нечего бэкапить (запусти пайплайн)")
        raise typer.Exit(code=0)
    gz = backup_db(db, out)
    removed = rotate_backups(out)
    write_backup_manifest(out, [gz])
    typer.echo(f"бэкап: {gz}; удалено старых: {len(removed)}")


if __name__ == "__main__":
    app()
