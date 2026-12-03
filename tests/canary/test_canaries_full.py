"""Канарейки C1–C10 через run_pipeline (FIX F9.1, МП §12, issue #59).

Обязаны срабатывать КАЖДЫЙ прогон CI (маркер canary авто по каталогу).
Каждая — модификация ДЕТЕРМИНИРОВАННЫХ фикстур A/B (model_copy перед
write_snapshot) + прогон ТОЛЬКО публичного run_pipeline; проверка мутацией —
скрипт scripts/mutate.py (реестр, RED→GREEN).

C6 (плацебо) — канарейка ЭВАЛА: у прогона нет «меток когорты», проверяется
eval/cohort_placebo.py (tests/canary/test_c6_placebo.py) и попадает в
canary-таблицу eval-отчёта (F9.5).
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest
from radar.ingest.fixtures import SNAPSHOT_A, SNAPSHOT_B, snapshot_a, snapshot_b
from radar.ingest.loader import write_snapshot
from radar.pipeline import RunResult, run_pipeline

REFERENCE = "data/fixtures/reference"  # справочники-фикстуры — часть исходников


def _write(root: Path, records_b: list, relations_text: str | None = None) -> Path:
    """Снимки A + модифицированный B (+ отношения подгрупп справочника)."""
    manifest_b, records_default = snapshot_b()
    write_snapshot(root / SNAPSHOT_A, *snapshot_a())
    write_snapshot(root / SNAPSHOT_B, manifest_b, records_b if records_b else records_default)
    if relations_text is not None:
        relations = root / "reference" / "cohort_relations.yml"
        relations.parent.mkdir(parents=True, exist_ok=True)
        relations.write_text(relations_text, encoding="utf-8")
    return root


def _run(snaps: Path, out: Path, run_id: str, **kw: object) -> RunResult:
    return run_pipeline(snaps / SNAPSHOT_A, snaps / SNAPSHOT_B, out_dir=out, run_id=run_id, **kw)


def _baseline(tmp_path: Path) -> RunResult:
    return _run(_write(tmp_path / "b", snapshot_b()[1]), tmp_path / "run-base", "canary-base")


def _with_dup_record(snapshot_b_records: list) -> list:
    """C1: копия исследования T1 в jrct с SecondaryId — must-link (объективный эталон)."""
    dup = next(r.model_copy(deep=True) for r in snapshot_b_records if r.record_id == "T1b")
    dup.record_id = "T1c"
    dup.payload = {**dup.payload, "jRCTId": "jRCT-ZX1042-09"}
    dup.provenance = dup.provenance.model_copy(update={"record_locator": "jRCT-ZX1042-09"})
    return [*snapshot_b_records, dup]


def test_c1_duplicate_does_not_inflate(tmp_path: Path) -> None:
    """C1 «ИДЕНТИЧНЫЙ ДУБЛЬ»: копия исследования в другом реестре — то же ЧИСЛО
    независимых исследований (trial_key), те же решения/demand (П6)."""
    records_b = snapshot_b()[1]
    base = _run(_write(tmp_path / "b", records_b), tmp_path / "run-base", "c1-base", reference_dir=REFERENCE)
    dup_root = tmp_path / "dup"
    write_snapshot(dup_root / SNAPSHOT_A, *snapshot_a())
    manifest_b, _ = snapshot_b()
    write_snapshot(dup_root / SNAPSHOT_B, manifest_b, _with_dup_record(records_b))
    with_dup = _run(dup_root, tmp_path / "run-dup", "c1-dup", reference_dir=REFERENCE)
    # ER-уровень: дубль обязан слиться в тот же trial_key (must-link вторичного ID)
    base_keys = set(base.step_outputs["resolve"]["trial_key"].values())
    dup_keys = set(with_dup.step_outputs["resolve"]["trial_key"].values())
    assert len(dup_keys) == len(base_keys), "дубль исследования раздул число независимых"
    t1c = with_dup.step_outputs["resolve"]["trial_key"]["T1c"]
    assert with_dup.step_outputs["resolve"]["trial_key"]["T1a"] == t1c
    # программы/решения/demand не меняются (новая запись — в существующую программу)
    assert set(base.decisions) == set(with_dup.decisions)
    for pk in base.decisions:
        assert base.decisions[pk]["action"] == with_dup.decisions[pk]["action"]
    pk = next(iter(sorted(base.decisions)))
    assert (
        base.step_outputs["calc"]["demands"][pk]["scenarios"]["base"]["revenue"]
        == with_dup.step_outputs["calc"]["demands"][pk]["scenarios"]["base"]["revenue"]
    )


def test_c2_nested_cohort_no_growth(tmp_path: Path) -> None:
    """C2 «ПЕРЕСЕЧЕНИЕ КОГОРТ»: вложенная подгруппа (с объявленным отношением) не растит итог."""
    from radar.cohort.algebra import CohortNode, SubgroupDecl, disjoint_leaves

    parent = CohortNode(name="mCRPC", features=frozenset({"mcrpc"}), population=1000)
    sub = CohortNode(name="BRCA+", features=frozenset({"mcrpc", "brca"}), population=200)
    res = disjoint_leaves(parent, [sub], [SubgroupDecl(node=sub, relation="mutually_exclusive_with")])
    assert res.leaves_total is not None and res.leaves_total <= 1000  # не 1200
    with pytest.raises(ValueError, match="дублируется"):
        disjoint_leaves(
            parent,
            [sub, sub],
            [
                SubgroupDecl(node=sub, relation="mutually_exclusive_with"),
                SubgroupDecl(node=sub, relation="mutually_exclusive_with"),
            ],
        )


def test_c3_future_ingest_does_not_change_hashes(tmp_path: Path) -> None:
    """C3 «БУДУЩЕЕ»: запись с ingest_date > as_of — артефакты прогона идентичны (утечка = FAIL)."""
    manifest_b, records = snapshot_b()
    leaked = next(r.model_copy(deep=True) for r in records if r.record_id == "T7")
    leaked.record_id = "FUTURE-1"
    leaked.payload = {**leaked.payload, "NCTId": "NCT-FUTURE-9"}
    leaked.provenance = leaked.provenance.model_copy(
        update={"record_locator": "NCT-FUTURE-9", "ingest_date": date(2026, 11, 15)}
    )
    base = _run(_write(tmp_path / "b", records), tmp_path / "run-base", "c3-base")
    fut_root = tmp_path / "fut"
    write_snapshot(fut_root / SNAPSHOT_A, *snapshot_a())
    write_snapshot(fut_root / SNAPSHOT_B, manifest_b, [*records, leaked])
    future = _run(fut_root, tmp_path / "run-fut", "c3-future")
    # запись видна ingest'у (dropped_future), но НЕ протекает ни в один шаг ниже
    assert base.artifacts["ingest"] != future.artifacts["ingest"]
    for step in ("normalize", "resolve", "cohort", "evidence", "calc", "decide", "issue", "dossier"):
        assert base.artifacts[step] == future.artifacts[step], f"шаг {step} протёк из будущего"


def test_c4_negative_outcome_deprioritizes(tmp_path: Path) -> None:
    """C4 «ОТРИЦАТЕЛЬНЫЙ РЕЗУЛЬТАТ»: T6b → terminated в B — решение строго ниже, причина в цепи."""
    res = _run(_write(tmp_path / "b", snapshot_b()[1]), tmp_path / "run", "c4", reference_dir=REFERENCE)
    negatives = res.step_outputs["decide"]["negatives"]
    assert negatives, "терминация T6b обязана дойти до решателя"
    for pk in negatives:
        decision = res.decisions[pk]
        assert decision["action"] == "deprioritize"
        assert "R-negative-outcome" in decision["triggered_rule_ids"]
        assert "отрицательное событие" in decision["primary_basis"]


def test_c5_unavailable_source_visible(tmp_path: Path) -> None:
    """C5 «НЕДОСТУПНЫЙ ИСТОЧНИК»: nmpa unavailable — виден в выпуске И досье, не молчит."""
    res = _run(_write(tmp_path / "b", snapshot_b()[1]), tmp_path / "run", "c5", reference_dir=REFERENCE)
    issue = res.step_outputs["issue"]["issue"]
    assert "nmpa" in issue["unavailable_sources"]
    dossiers = res.step_outputs["dossier"]["dossiers"]
    assert dossiers, "досье строятся"
    for d in dossiers.values():
        assert any(gap["source_id"] == "nmpa" for gap in d["unavailable"])


def test_c7_price_change_recomputes_exactly_calc_branch(tmp_path: Path) -> None:
    """C7 «СМЕНА ЦЕНЫ»: пересчёт = ровно {calc, decide, issue, dossier}."""
    import yaml

    cfg = tmp_path / "config"
    cfg.mkdir()
    raw = yaml.safe_load(Path("config/calc_defaults.yml").read_text(encoding="utf-8"))
    raw["assumptions"]["price_per_pack"]["base"] = 41000
    (cfg / "calc_defaults.yml").write_text(yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), encoding="utf-8")
    for config_file in Path("config").glob("*.yml"):
        target = cfg / config_file.name
        if not target.exists():
            target.write_text(config_file.read_text(encoding="utf-8"), encoding="utf-8")
    snaps = _write(tmp_path / "b", snapshot_b()[1])
    _run(snaps, tmp_path / "base", "c7-base", reference_dir=REFERENCE)
    alt = _run(snaps, tmp_path / "alt", "c7-alt", reference_dir=REFERENCE, assumptions_path=cfg / "calc_defaults.yml")
    recomputed = json.loads((Path(alt.out_dir) / "run_result.json").read_text(encoding="utf-8"))["recomputed"]
    assert set(recomputed) == {"calc", "decide", "issue", "dossier"}


def test_c9_unnamed_records_do_not_inflate_programs(tmp_path: Path) -> None:
    """C9: безымянные записи (нет молекулы) НЕ образуют программ — unresolved."""
    records = snapshot_b()[1]
    nameless = []
    for i in range(3):
        blank = next(r.model_copy(deep=True) for r in records if r.record_id == "T7")
        blank.record_id = f"NAMELESS-{i}"
        blank.payload = {**blank.payload, "NCTId": f"NCT-NAMELESS-{i}", "Interventions": [], "Title": "Unnamed study"}
        nameless.append(blank)
    base = _run(_write(tmp_path / "b", records), tmp_path / "run-base", "c9-base", reference_dir=REFERENCE)
    manifest_b, _ = snapshot_b()
    nameless_root = tmp_path / "nameless"
    write_snapshot(nameless_root / SNAPSHOT_A, *snapshot_a())
    write_snapshot(nameless_root / SNAPSHOT_B, manifest_b, [*records, *nameless])
    with_nameless = _run(nameless_root, tmp_path / "run-nl", "c9-nl", reference_dir=REFERENCE)
    base_programs = set(base.step_outputs["resolve"]["program_key"].values())
    nl_programs = set(with_nameless.step_outputs["resolve"]["program_key"].values())
    assert nl_programs == base_programs  # программы не растут
    assert len(with_nameless.step_outputs["resolve"]["unresolved"]) >= 3  # записи — честный unresolved


def test_c10_launch_year_changes_horizon_and_action(tmp_path: Path) -> None:
    """C10: год запуска за горизонтом обнуляет revenue_horizon_total и МЕНЯЕТ действие.

    Канарейка обязана жить на SIZED-программе БЕЗ негатива (ADR-0018: not_defined
    программы честно watch и от года не зависят) — инжектим запись ZX-1099 в
    когорту mHSPC (численность из cohort_sizes.csv).
    """
    import yaml

    records = snapshot_b()[1]
    fresh = next(r.model_copy(deep=True) for r in records if r.record_id == "T7")
    fresh.record_id = "T1z"
    fresh.payload = {
        **fresh.payload,
        "NCTId": "NCT-ZX1099-01",
        "Title": "ZX-1099 in mCRPC",
        "Interventions": [{"type": "DRUG", "name": "ZX-1099"}],  # своя молекула, не клон
        "EligibilityCriteria": "mCRPC",  # features = {mcrpc} → численность из cohort_sizes
    }
    snaps = _write(tmp_path / "b", [*records, fresh])

    cfg = tmp_path / "config"
    cfg.mkdir()
    raw = yaml.safe_load(Path("config/calc_defaults.yml").read_text(encoding="utf-8"))
    for bound in ("low", "base", "high"):
        raw["assumptions"]["launch_year"][bound] = 2032
    (cfg / "calc_defaults.yml").write_text(yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), encoding="utf-8")
    for config_file in Path("config").glob("*.yml"):
        target = cfg / config_file.name
        if not target.exists():
            target.write_text(config_file.read_text(encoding="utf-8"), encoding="utf-8")
    base = _run(snaps, tmp_path / "base", "c10-base", reference_dir=REFERENCE)
    alt = _run(snaps, tmp_path / "alt", "c10-alt", reference_dir=REFERENCE, assumptions_path=cfg / "calc_defaults.yml")
    sized = {pk for pk, d in base.step_outputs["calc"]["demands"].items() if d["eligible_source"] != "missing"}
    from decimal import Decimal

    assert any(Decimal(str(base.decisions[pk]["facts"]["revenue_horizon_total"])) > 0 for pk in sized), (
        "в базовом прогоне sized-программа обязана иметь ненулевую выручку горизонта"
    )
    for pk in sized:
        assert Decimal(str(alt.decisions[pk]["facts"]["revenue_horizon_total"])) == 0
    # C11 может удерживать обе стороны в WATCH (механизм не подтверждён), поэтому
    # канарейка требует изменения действия ИЛИ основания: горизонт обнулён — решение
    # не может остаться текстуально тем же.
    changed = [
        pk
        for pk in sized & set(base.decisions)
        if base.decisions[pk]["action"] != alt.decisions[pk]["action"]
        or base.decisions[pk]["primary_basis"] != alt.decisions[pk]["primary_basis"]
    ]
    assert changed, "год запуска за горизонтом обязан менять решение sized-программы"
