"""CLI «Радар» (МП §10.3). Команды Фаз 1–7 подключаются по мере реализации."""

from __future__ import annotations

from pathlib import Path

import typer

from radar import __version__

app = typer.Typer(
    name="radar", help="Радар перспективных лекарственных молекул", no_args_is_help=True
)

DATA_DIR = Path("data")


@app.command()
def status() -> None:
    """Краткий статус: версия, наличие снимков, состояние цепи."""
    typer.echo(f"radar {__version__}")
    snapshots = sorted(p.name for p in (DATA_DIR / "snapshots").glob("*") if p.is_dir())
    typer.echo(f"snapshots: {', '.join(snapshots) if snapshots else 'нет'}")


@app.command()
def verify_chain() -> None:
    """Независимая верификация hash-chain от genesis (МП §11)."""
    from radar.provenance.verify import verify_chain  # noqa: PLC0415 — быстрый старт CLI

    result = verify_chain()
    for line in result.lines:
        typer.echo(line)
    raise typer.Exit(code=0 if result.ok else 1)


@app.command()
def run(
    from_snapshot: str = typer.Option(..., "--from", help="snapshot_id начала периода"),
    to_snapshot: str = typer.Option(..., "--to", help="snapshot_id конца периода"),
) -> None:
    """Прогон пайплайна по паре снимков (Фазы 1–5; каркас печатает план шагов)."""
    typer.echo(f"run {from_snapshot} -> {to_snapshot}: шаги DAG ещё не подключены (Ф0)")


@app.command()
def recalc(overrides: list[str] = typer.Argument(help="override price=40000 и т.п.")) -> None:
    """Пересчёт при изменении исходных условий (Фаза 4)."""
    typer.echo(f"recalc {overrides}: реализуется в Фазе 4")


if __name__ == "__main__":
    app()
