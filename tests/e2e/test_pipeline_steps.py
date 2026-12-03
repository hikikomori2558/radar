"""Тесты шагов DAG по отдельности (FIX F1.1): реальные модули и честные stub-статусы.

Проверяют контракт шага: вход — артефакты прямых зависимостей, выход — канонический
JSON со `stage`. Полный прогон — tests/e2e/test_pipeline.py.
"""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest
from radar.ingest.fixtures import SNAPSHOT_A, SNAPSHOT_B, snapshot_a, snapshot_b
from radar.ingest.loader import write_snapshot
from radar.pipeline_steps import STEPS, StepContext


@pytest.fixture
def ctx(tmp_path: Path) -> StepContext:
    write_snapshot(tmp_path / SNAPSHOT_A, *snapshot_a())
    write_snapshot(tmp_path / SNAPSHOT_B, *snapshot_b())
    cfg = Path("config/calc_defaults.yml").resolve()
    return StepContext(
        from_dir=str(tmp_path / SNAPSHOT_A),
        to_dir=str(tmp_path / SNAPSHOT_B),
        assumptions_path=str(cfg),
        # фикстурные справочники — часть исходников; пустой data/reference —
        # спец-случай, проверяется в tests/e2e/test_mechanism_honesty.py
        reference_dir=str(Path("data/fixtures/reference").resolve()),
        calc_config={
            "horizon_start": 2028,
            "horizon_end": 2030,
            "view_year": 2028,
            "ramp_months": 6,
            "survival_kind": "fixed",
        },
        models_registry_path=str(tmp_path / "models-registry.json"),  # нет реестра → rule-only
    )


def test_ingest_normalize_resolve_real(ctx: StepContext) -> None:
    ingest = json.loads(STEPS["ingest"]({}, ctx))
    assert ingest["stage"] == "real"
    assert ingest["to"]["records"] and ingest["from"]["records"]

    normalize = json.loads(STEPS["normalize"]({"ingest": ingest}, ctx))
    assert normalize["stage"] == "real"
    assert all(payload["kind"] for payload in normalize["to"].values())

    resolve = json.loads(STEPS["resolve"]({"normalize": normalize}, ctx))
    assert resolve["stage"] == "real"
    assert resolve["trial_key"] and resolve["program_key"]
    assert resolve["reference_status"] == "ok"  # D-02: справочник есть — не молча
    # B4: без сервисной модели — честный rule-only, рёбра с basis
    assert resolve["model"]["status"] == "rule_only"
    assert all({"basis", "score", "model_version"} <= set(edge) for edge in resolve["edges"])
    # F5.13/W3-5: права — dict mol_id → статус (из справочника патентов)
    assert set(resolve["rights_status"].values()) <= {"known", "unknown", "blocked"}
    assert resolve["rights_gaps"] == [] or all(g["status"] == "ok" for g in resolve["rights_gaps"])


def test_resolve_reports_served_model(ctx: StepContext, monkeypatch: pytest.MonkeyPatch) -> None:
    """B4: сервисный scorer подключён — статус served с версией/порогом (без torch)."""
    from nets import scorer as scorer_mod

    class _FakeScorer:
        version = "v9"
        threshold = 0.7

        def candidates(self, records: dict[str, object]) -> list[object]:
            del records
            return []

    monkeypatch.setattr(scorer_mod, "scorer_for_registry", lambda _path: (_FakeScorer(), "served"))
    ingest = json.loads(STEPS["ingest"]({}, ctx))
    normalize = json.loads(STEPS["normalize"]({"ingest": ingest}, ctx))
    resolve = json.loads(STEPS["resolve"]({"normalize": normalize}, ctx))
    assert resolve["model"] == {"status": "served", "version": "v9", "score_threshold": 0.7}


def test_calc_three_scenarios_distinct(ctx: StepContext) -> None:
    ingest = json.loads(STEPS["ingest"]({}, ctx))
    normalize = json.loads(STEPS["normalize"]({"ingest": ingest}, ctx))
    resolve = json.loads(STEPS["resolve"]({"normalize": normalize}, ctx))
    cohort = json.loads(STEPS["cohort"]({"resolve": resolve, "normalize": normalize}, ctx))
    calc = json.loads(STEPS["calc"]({"cohort": cohort}, ctx))
    assert calc["stage"] == "real"
    # not_defined-программа (нет численности) — честные нули + missing_inputs (ADR-0018)
    not_defined = [pk for pk, d in calc["demands"].items() if d["scenarios"]["base"]["not_defined"]]
    for pk in not_defined:
        assert calc["demands"][pk]["eligible_source"] == "missing"
        assert set(calc["demands"][pk]["scenarios"]["base"]["missing_inputs"]) == {"eligible"}
    # для sized-программ сценарии по исходу различны (Decimal, не копии)
    sized = [pk for pk, d in calc["demands"].items() if not d["scenarios"]["base"]["not_defined"]]
    assert sized, "когорты из cohort_sizes.csv обязаны считаться"
    pk = next(iter(sized))
    revenues = {
        name: calc["demands"][pk]["scenarios"][name]["revenue"] for name in ("pessimistic", "base", "optimistic")
    }
    assert len(set(revenues.values())) == 3  # сценарии по исходу, не копии


def test_decide_uses_resolve_and_calc(ctx: StepContext) -> None:
    ingest = json.loads(STEPS["ingest"]({}, ctx))
    normalize = json.loads(STEPS["normalize"]({"ingest": ingest}, ctx))
    resolve = json.loads(STEPS["resolve"]({"normalize": normalize}, ctx))
    cohort = json.loads(STEPS["cohort"]({"resolve": resolve, "normalize": normalize}, ctx))
    calc = json.loads(STEPS["calc"]({"cohort": cohort}, ctx))
    cohort = json.loads(STEPS["cohort"]({"resolve": resolve, "normalize": normalize}, ctx))
    evidence = json.loads(STEPS["evidence"]({"cohort": cohort, "normalize": normalize, "resolve": resolve}, ctx))
    competitors = json.loads(STEPS["competitors"]({"cohort": cohort, "normalize": normalize, "resolve": resolve}, ctx))
    diff = json.loads(STEPS["diff"]({"ingest": ingest}, ctx))

    decide = json.loads(
        STEPS["decide"](
            {
                "calc": calc,
                "resolve": resolve,
                "evidence": evidence,
                "cohort": cohort,
                "competitors": competitors,
                "diff": diff,
                "normalize": normalize,
            },
            ctx,
        )
    )
    # сценарии по исходу сравниваем на sized-программе (not_defined — нули, ADR-0018)
    sized = [pk for pk, d in calc["demands"].items() if not d["scenarios"]["base"]["not_defined"]]
    pk = next(iter(sized))
    decision = decide["decisions"][pk]
    assert decide["stage"] == "real"
    assert decision["program_key"] in decide["decisions"]
    facts = decision["facts"]
    pess = Decimal(facts["revenue_pessimistic"])
    base = Decimal(facts["revenue_base"])
    opt = Decimal(facts["revenue_optimistic"])
    assert pess < base < opt  # сценарии по исходу, числа из calc (Decimal, не строки)


def test_stub_steps_are_explicit(ctx: StepContext) -> None:
    """W4-3: stub-шагов не осталось — все шаги реальные."""
    ingest = json.loads(STEPS["ingest"]({}, ctx))
    normalize = json.loads(STEPS["normalize"]({"ingest": ingest}, ctx))
    resolve = json.loads(STEPS["resolve"]({"normalize": normalize}, ctx))
    enrich = json.loads(STEPS["enrich"]({"resolve": resolve}, ctx))
    cohort = json.loads(STEPS["cohort"]({"resolve": resolve, "normalize": normalize}, ctx))
    calc = json.loads(STEPS["calc"]({"cohort": cohort}, ctx))
    evidence = json.loads(STEPS["evidence"]({"cohort": cohort, "normalize": normalize, "resolve": resolve}, ctx))
    competitors = json.loads(STEPS["competitors"]({"cohort": cohort, "normalize": normalize, "resolve": resolve}, ctx))
    diff = json.loads(STEPS["diff"]({"ingest": ingest}, ctx))
    decide = json.loads(
        STEPS["decide"](
            {
                "calc": calc,
                "resolve": resolve,
                "evidence": evidence,
                "cohort": cohort,
                "competitors": competitors,
                "diff": diff,
                "normalize": normalize,
            },
            ctx,
        )
    )
    issue = json.loads(
        STEPS["issue"]({"diff": diff, "decide": decide, "resolve": resolve, "normalize": normalize}, ctx)
    )
    dossier = json.loads(
        STEPS["dossier"](
            {
                "decide": decide,
                "issue": issue,
                "diff": diff,
                "resolve": resolve,
                "normalize": normalize,
                "cohort": cohort,
                "evidence": evidence,
                "competitors": competitors,
                "calc": calc,
                "enrich": {"stage": "real", "programs": {}},
            },
            ctx,
        )
    )
    assert issue["stage"] == "real" and dossier["stage"] == "real" and enrich["stage"] == "real"
    assert dossier["dossiers"]
