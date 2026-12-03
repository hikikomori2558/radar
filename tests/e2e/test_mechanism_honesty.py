"""Честность расчёта (MECHANISM_PLAN §W0-a/§10; ADR-0018, D-01/D-02/D-03).

Числа не выдумываются: нет численности когорты → not_defined, пороги не
оцениваются; справочник/снапшот отсутствуют → явный статус, не молча.
"""

from __future__ import annotations

import json
from pathlib import Path

from radar.ingest.fixtures import SNAPSHOT_A, SNAPSHOT_B, snapshot_a, snapshot_b
from radar.ingest.loader import write_snapshot
from radar.pipeline import run_pipeline

REFERENCE = "data/fixtures/reference"


def _payload(out: Path, step: str) -> dict:
    return json.loads((Path(out) / "steps" / f"{step}.json").read_text(encoding="utf-8"))


def test_missing_cohort_is_not_defined(tmp_path: Path) -> None:
    """D-01/ADR-0018: нет численности когорты → not_defined, а НЕ учебные 1000.

    Решение такой программы — WATCH по R-not-defined; пороги выручки НЕ
    оцениваются (нет «пороги пройдены» на выдуманном числе).
    """
    root = tmp_path / "snaps"
    write_snapshot(root / SNAPSHOT_A, *snapshot_a())
    write_snapshot(root / SNAPSHOT_B, *snapshot_b())
    res = run_pipeline(
        root / SNAPSHOT_A, root / SNAPSHOT_B, reference_dir=REFERENCE, out_dir=tmp_path / "run", run_id="d01"
    )
    calc = _payload(tmp_path / "run", "calc")
    missing = {pk for pk, d in calc["demands"].items() if d["eligible_source"] == "missing"}
    assert missing, "на фикстурах есть программы без численности когорты"
    assert "assumption" not in {d["eligible_source"] for d in calc["demands"].values()}
    for pk in missing:
        for scenario in calc["demands"][pk]["scenarios"].values():
            assert scenario["not_defined"] is True, "выдуманная численность запрещена (ADR-0018)"
            assert scenario["missing_inputs"] == ["eligible"]
            assert scenario["revenue_horizon_total"] == "0" or float(scenario["revenue_horizon_total"]) == 0
        decision = res.decisions[pk]
        # пороги на выдумке НЕ проходятся; deprioritize — только по ЧЕСТНОЙ причине:
        # негативное событие (факт) или блокированные права; не «пороги»
        assert "пороги пройдены" not in decision["primary_basis"]
        if decision["action"] == "watch":
            # C11 (механизм не подтверждён) может сработать раньше R-not-defined;
            # оба правила честно удерживают WATCH, ни одно не выдумывает числа
            assert {"R-not-defined", "R-mechanism-unavailable"} & set(decision["triggered_rule_ids"])
        else:
            assert decision["action"] == "deprioritize"
            honest = {"R-negative-outcome", "R-rights-blocked"}
            assert honest & set(decision["triggered_rule_ids"]), decision["triggered_rule_ids"]


def test_sized_cohort_still_computes(tmp_path: Path) -> None:
    """Программа с численностью (leaves-upper из cohort_sizes) считает как раньше — демо не пустое."""
    root = tmp_path / "snaps"
    write_snapshot(root / SNAPSHOT_A, *snapshot_a())
    write_snapshot(root / SNAPSHOT_B, *snapshot_b())
    run_pipeline(root / SNAPSHOT_A, root / SNAPSHOT_B, reference_dir=REFERENCE, out_dir=tmp_path / "run", run_id="d01b")
    calc = _payload(tmp_path / "run", "calc")
    sized = [pk for pk, d in calc["demands"].items() if d["eligible_source"] in ("leaves", "leaves-upper")]
    assert sized, "у когорт из cohort_sizes.csv расчёт обязан остаться"
    for pk in sized:
        base = calc["demands"][pk]["scenarios"]["base"]
        assert base["not_defined"] is False and int(base["eligible"]) > 0


def test_reference_missing_is_explicit(tmp_path: Path) -> None:
    """D-02/D-08: пустой reference_dir — явный статус в resolve/enrich, не молча."""
    root = tmp_path / "snaps"
    write_snapshot(root / SNAPSHOT_A, *snapshot_a())
    write_snapshot(root / SNAPSHOT_B, *snapshot_b())
    run_pipeline(root / SNAPSHOT_A, root / SNAPSHOT_B, out_dir=tmp_path / "run", run_id="d02")
    resolve = _payload(tmp_path / "run", "resolve")
    assert resolve.get("reference_status") == "reference_missing", "пустой справочник не должен молчать"
    enrich = _payload(tmp_path / "run", "enrich")
    assert enrich.get("snapshot", {}).get("status") in ("ok", "missing")  # снапшот знаний — отдельная история


def test_recalc_keeps_reference(tmp_path: Path) -> None:
    """D-08: recalc наследует reference_dir базового прогона — cohort/competitors кэш-хит."""
    from radar.cli import app
    from typer.testing import CliRunner

    runner = CliRunner()
    root = tmp_path / "snaps"
    write_snapshot(root / SNAPSHOT_A, *snapshot_a())
    write_snapshot(root / SNAPSHOT_B, *snapshot_b())
    run_dir = tmp_path / "run"
    assert (
        runner.invoke(
            app,
            [
                "run",
                "--from",
                str(root / SNAPSHOT_A),
                "--to",
                str(root / SNAPSHOT_B),
                "--out",
                str(run_dir),
                "--reference",
                REFERENCE,
            ],
        ).exit_code
        == 0
    ), "нужен --reference у run"
    result = runner.invoke(app, ["recalc", "--run", str(run_dir), "price_per_pack=50000"])
    assert result.exit_code == 0, result.output
    recalculated = result.output.split("пересчитано:")[1].splitlines()[0]
    for step in ("cohort", "competitors", "enrich", "ingest", "normalize", "resolve"):
        assert step not in recalculated, f"recalc не должен пересчитывать {step} (справочники те же)"
