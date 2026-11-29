"""CLI-тесты (FIX F1): run/fixtures/recalc/dossier на реальных артефактах.

Проверяем поведение команд, а не внутренности: коды возврата, честные сообщения,
пересчёт только нужной ветки (C7).
"""

from __future__ import annotations

import json
from pathlib import Path

from radar.cli import app
from radar.ingest.fixtures import SNAPSHOT_A, SNAPSHOT_B, snapshot_a, snapshot_b
from radar.ingest.loader import write_snapshot
from typer.testing import CliRunner

runner = CliRunner()


def _snapshots(tmp_path: Path) -> tuple[str, str]:
    write_snapshot(tmp_path / SNAPSHOT_A, *snapshot_a())
    write_snapshot(tmp_path / SNAPSHOT_B, *snapshot_b())
    return str(tmp_path / SNAPSHOT_A), str(tmp_path / SNAPSHOT_B)


def test_fixtures_build(tmp_path: Path) -> None:
    out = tmp_path / "snaps"
    result = runner.invoke(app, ["fixtures", "--out", str(out)])
    assert result.exit_code == 0, result.output
    assert (out / SNAPSHOT_A / "manifest.json").exists()
    assert (out / SNAPSHOT_B / "manifest.json").exists()


def test_run_ok_and_honest_stubs(tmp_path: Path) -> None:
    a, b = _snapshots(tmp_path)
    result = runner.invoke(app, ["run", "--from", a, "--to", b, "--out", str(tmp_path / "run")])
    assert result.exit_code == 0, result.output
    assert "stub" in result.output
    assert "решение" in result.output
    assert (tmp_path / "run" / "run_result.json").exists()
    assert (tmp_path / "run" / "steps" / "decide.json").exists()


def test_run_missing_snapshot_nonzero_exit(tmp_path: Path) -> None:
    """Приёмка F1: несуществующий --to → код возврата ≠ 0 и понятное сообщение."""
    a, _ = _snapshots(tmp_path)
    result = runner.invoke(app, ["run", "--from", a, "--to", str(tmp_path / "nope")])
    assert result.exit_code == 1
    assert "снимок не найден" in result.output


def test_dossier_from_artifact(tmp_path: Path) -> None:
    """W4-3: досье из артефакта прогона — JSON+MD рендерятся; чужой pk → код 1."""
    a, b = _snapshots(tmp_path)
    run_dir = tmp_path / "run"
    assert runner.invoke(app, ["run", "--from", a, "--to", b, "--out", str(run_dir)]).exit_code == 0
    dossiers = json.loads((run_dir / "steps" / "dossier.json").read_text(encoding="utf-8"))["dossiers"]
    pk = next(iter(sorted(dossiers)))
    ok = runner.invoke(app, ["dossier", pk, "--run", str(run_dir)])
    assert ok.exit_code == 0, ok.output
    assert "досье:" in ok.output
    miss = runner.invoke(app, ["dossier", "p-nope", "--run", str(run_dir)])
    assert miss.exit_code == 1


def test_demo_end_to_end(tmp_path: Path) -> None:
    """F1.2/W7-2: одна команда — фикстуры, снапшот знаний, полный прогон; без сети."""
    result = runner.invoke(app, ["demo"])
    assert result.exit_code == 0, result.output
    assert "заглушек: 0" in result.output
    assert "COMPUTED-факты" in result.output


def test_run_reports_enrich_status(tmp_path: Path) -> None:
    """W7-2: run печатает сводку статусов COMPUTED-фактов (без снапшота — no_snapshot)."""
    a, b = _snapshots(tmp_path)
    result = runner.invoke(app, ["run", "--from", a, "--to", b, "--out", str(tmp_path / "run")])
    assert result.exit_code == 0, result.output
    assert "COMPUTED-факты (плагины): no_snapshot: 10" in result.output


def test_recalc_reruns_pipeline(tmp_path: Path) -> None:
    """F1/D-08: recalc = rerun с НАСЛЕДОВАННЫМИ справочниками; calc/decide меняются, ingest-ветка нет."""
    a, b = _snapshots(tmp_path)
    run_dir = tmp_path / "run"
    assert (
        runner.invoke(
            app, ["run", "--from", a, "--to", b, "--out", str(run_dir), "--reference", "data/fixtures/reference"]
        ).exit_code
        == 0
    )
    result = runner.invoke(app, ["recalc", "--run", str(run_dir), "price_per_pack=50000"])
    assert result.exit_code == 0, result.output
    assert "пересчитано:" in result.output
    recalculated = result.output.split("пересчитано:")[1].splitlines()[0]
    assert "calc" in recalculated and "decide" in recalculated  # цена влияет только на sized
    assert "ingest" not in recalculated and "normalize" not in recalculated
    for step in ("cohort", "competitors", "enrich"):  # D-08: справочники унаследованы
        assert step not in recalculated


def test_recalc_reports_action_change_and_thresholds(tmp_path: Path) -> None:
    """W0-e (D-08): recalc показывает «было → стало» по действию и пересечённые пороги."""
    a, b = _snapshots(tmp_path)
    run_dir = tmp_path / "run"
    assert (
        runner.invoke(
            app, ["run", "--from", a, "--to", b, "--out", str(run_dir), "--reference", "data/fixtures/reference"]
        ).exit_code
        == 0
    )
    # цена 50000×доля 0.9 → выручка растёт; проверяем формы вывода
    result = runner.invoke(app, ["recalc", "--run", str(run_dir), "price_per_pack=50000", "prescribing_share=0.05"])
    assert result.exit_code == 0, result.output
    assert "порог" in result.output
