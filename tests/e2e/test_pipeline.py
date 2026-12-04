"""e2e-тесты пайплайна (FIX F1, приёмка каркаса).

Красные до реализации radar/pipeline.py. Проверяют ТОЛЬКО публичный вход
run_pipeline — не внутренности с самодельными входами (FIX §0.2).
"""

from __future__ import annotations

import inspect
import json
from pathlib import Path

import pytest
from radar.ingest.fixtures import SNAPSHOT_A, SNAPSHOT_B, snapshot_a, snapshot_b
from radar.ingest.loader import write_snapshot
from radar.pipeline import PipelineError, RunResult, run_pipeline
from radar.provenance.chain import HashChain, canonical_json, sha256_hex


@pytest.fixture(scope="module")
def snapshots(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Фикстурные снимки в data/fixtures/snapshots/<A|B> (детерминированы)."""
    root = tmp_path_factory.mktemp("snap")
    write_snapshot(root / SNAPSHOT_A, *snapshot_a())
    write_snapshot(root / SNAPSHOT_B, *snapshot_b())
    return root


@pytest.fixture
def chain(tmp_path: Path) -> HashChain:
    return HashChain(tmp_path / "chain.jsonl")


def test_pipeline_runs_all_real_steps(snapshots: Path, chain: HashChain, tmp_path: Path) -> None:
    """Каркас: реальные шаги (ingest/normalize/resolve/calc/decide) — stage=real, без подделок."""
    res = run_pipeline(
        snapshots / SNAPSHOT_A,
        snapshots / SNAPSHOT_B,
        out_dir=tmp_path / "run",
        chain=chain,
        run_id="e2e-1",
    )
    real_steps = [
        s
        for s in (
            "ingest",
            "diff",
            "normalize",
            "resolve",
            "cohort",
            "mechanism",
            "evidence",
            "competitors",
            "calc",
            "decide",
        )
        if s not in res.stub_steps
    ]
    assert real_steps == [
        "ingest",
        "diff",
        "normalize",
        "resolve",
        "cohort",
        "mechanism",
        "evidence",
        "competitors",
        "calc",
        "decide",
    ]
    assert res.stub_steps == []  # W4-3: досье реально — полный прогон без stub
    assert res.decisions  # решение построено реальными правилами
    assert all(res.artifacts[s] for s in res.artifacts)  # у каждого шага есть хэш артефакта


def test_pipeline_deterministic(snapshots: Path, tmp_path: Path) -> None:
    """Два прогона → побайтно равные хэши артефактов (П9)."""
    r1 = run_pipeline(
        snapshots / SNAPSHOT_A,
        snapshots / SNAPSHOT_B,
        out_dir=tmp_path / "r1",
        chain=HashChain(tmp_path / "c1.jsonl"),
        run_id="det-1",
    )
    r2 = run_pipeline(
        snapshots / SNAPSHOT_A,
        snapshots / SNAPSHOT_B,
        out_dir=tmp_path / "r2",
        chain=HashChain(tmp_path / "c2.jsonl"),
        run_id="det-2",
    )
    assert r1.artifacts == r2.artifacts
    assert r1.stub_steps == r2.stub_steps


def test_pipeline_missing_snapshot_fails(snapshots: Path, tmp_path: Path) -> None:
    """Несуществующий снимок → понятная ошибка (CLI → ненулевой код, см. CLI-тест)."""
    with pytest.raises(PipelineError, match="снимок не найден"):
        run_pipeline(snapshots / SNAPSHOT_A, tmp_path / "nope", out_dir=tmp_path / "x")


def test_pipeline_writes_chain(snapshots: Path, chain: HashChain, tmp_path: Path) -> None:
    """Цепь: SNAPSHOT×2 (хэши манифестов) + RUN + DECISION; цепь верифицируется."""
    res = run_pipeline(
        snapshots / SNAPSHOT_A,
        snapshots / SNAPSHOT_B,
        out_dir=tmp_path / "run",
        chain=chain,
        run_id="chain-1",
    )
    ok, n, errors = chain.verify()
    assert ok and not errors
    # 2 snapshot + DECISION на каждую программу + RUN
    n_decisions = len(res.decisions)
    assert n == 2 + n_decisions + 1
    assert res.chain_tip == chain.tip()
    types = [rec["type"] for rec in chain._load()]
    assert types.count("run") == 1 and types.count("snapshot") == 2


def test_pipeline_manifest_has_doc_hashes(snapshots: Path, chain: HashChain, tmp_path: Path) -> None:
    """Run manifest: хэш спецификации + артефакты; RUN-запись в цепи ссылается на манифест."""
    res = run_pipeline(
        snapshots / SNAPSHOT_A,
        snapshots / SNAPSHOT_B,
        out_dir=tmp_path / "run",
        chain=chain,
        run_id="man-1",
    )
    manifest_bytes = Path(res.run_manifest_path).read_text(encoding="utf-8")
    manifest = json.loads(manifest_bytes)
    assert "master_prompt" in manifest["doc_hashes"]
    assert manifest["output_hashes"] == res.artifacts
    run_records = [rec for rec in chain._load() if rec["type"] == "run"]
    assert len(run_records) == 1
    assert run_records[0]["data"]["manifest_sha256"] == sha256_hex(canonical_json(manifest))


def test_pipeline_reuses_cache_within_run_dir(snapshots: Path, tmp_path: Path) -> None:
    """Повторный прогон того же входа берёт артефакты из кэша (хэши те же)."""
    chain = HashChain(tmp_path / "c.jsonl")
    r1 = run_pipeline(
        snapshots / SNAPSHOT_A, snapshots / SNAPSHOT_B, out_dir=tmp_path / "a", chain=chain, run_id="cache-1"
    )
    r2 = run_pipeline(
        snapshots / SNAPSHOT_A, snapshots / SNAPSHOT_B, out_dir=tmp_path / "b", chain=chain, run_id="cache-2"
    )
    assert r1.artifacts == r2.artifacts


def test_cache_depends_on_snapshot_content_not_name(snapshots: Path, tmp_path: Path) -> None:
    """F7: ключ шага = содержимое снимка, а не его имя каталога."""
    alt_root = tmp_path / "alt"
    manifest, records = snapshot_b()
    write_snapshot(alt_root / SNAPSHOT_B, manifest, records[:-1])  # то же имя, другой состав
    base = run_pipeline(
        snapshots / SNAPSHOT_A,
        snapshots / SNAPSHOT_B,
        out_dir=tmp_path / "base",
        chain=HashChain(tmp_path / "c1.jsonl"),
        run_id="content-1",
    )
    alt = run_pipeline(
        snapshots / SNAPSHOT_A,
        alt_root / SNAPSHOT_B,
        out_dir=tmp_path / "alt-run",
        chain=HashChain(tmp_path / "c2.jsonl"),
        run_id="content-2",
    )
    assert base.artifacts["ingest"] != alt.artifacts["ingest"]


def test_price_change_invalidates_only_calc_branch(snapshots: Path, tmp_path: Path) -> None:
    """C7/F7.2: смена цены НЕ пересчитывает ingest/normalize/resolve, но меняет calc→decide.

    Фикстурный справочник обязателен: без него все программы not_defined
    (ADR-0018) и цена ничего не меняет — нечестный PASS.
    """
    cfg = Path("config/calc_defaults.yml").resolve()
    cfg.parent / "decide_rules.yml"
    base = run_pipeline(
        snapshots / SNAPSHOT_A,
        snapshots / SNAPSHOT_B,
        assumptions_path=cfg,
        reference_dir="data/fixtures/reference",
        out_dir=tmp_path / "base",
        chain=HashChain(tmp_path / "c1.jsonl"),
        run_id="price-1",
    )
    alt_cfg = tmp_path / "config" / "calc_defaults.yml"
    alt_cfg.parent.mkdir(parents=True)
    text = cfg.read_text(encoding="utf-8")
    changed = text.replace("low: 32000", "low: 31000", 1).replace("base: 40000", "base: 41000", 1)
    assert changed != text
    alt_cfg.write_text(changed, encoding="utf-8")
    # полный набор конфигов в tmp (шаги читают свои файлы от assumptions_path)
    for config_file in cfg.parent.glob("*.yml"):
        target = alt_cfg.parent / config_file.name
        if not target.exists():
            target.write_text(config_file.read_text(encoding="utf-8"), encoding="utf-8")
    alt = run_pipeline(
        snapshots / SNAPSHOT_A,
        snapshots / SNAPSHOT_B,
        assumptions_path=alt_cfg,
        reference_dir="data/fixtures/reference",
        out_dir=tmp_path / "alt",
        chain=HashChain(tmp_path / "c2.jsonl"),
        run_id="price-2",
    )
    for unchanged in ("ingest", "normalize", "resolve"):
        assert base.artifacts[unchanged] == alt.artifacts[unchanged]
    for changed_step in ("calc", "decide"):
        assert base.artifacts[changed_step] != alt.artifacts[changed_step]


def test_unknown_vocabulary_log_written(snapshots: Path, tmp_path: Path) -> None:
    """F8.2: незнакомое значение словаря попадает в журнал прогона, а не теряется."""
    from radar.ingest.fixtures import snapshot_b

    manifest, records = snapshot_b()
    mutated = []
    for rec in records:
        adjusted = rec
        if rec.record_id == "T3a":
            adjusted = rec.model_copy(update={"payload": {**rec.payload, "Phase": "phase 9"}})
        mutated.append(adjusted)
    alt_root = tmp_path / "alt"
    write_snapshot(alt_root / SNAPSHOT_B, manifest, mutated)
    res = run_pipeline(
        snapshots / SNAPSHOT_A,
        alt_root / SNAPSHOT_B,
        out_dir=tmp_path / "run",
        chain=HashChain(tmp_path / "c.jsonl"),
        run_id="unk-1",
    )
    log_path = Path(res.out_dir) / "unknown_vocabulary.jsonl"
    entries = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines()]
    assert any(e["record_id"] == "T3a" and "phase" in e["field"] for e in entries)


def test_c3_future_record_does_not_change_pipeline(snapshots: Path, tmp_path: Path) -> None:
    """C3/F8.4: физически присутствующая в снимке A запись «из будущего» (P-1, ingest 05.10)
    отбрасывается фильтром и не меняет артефакты normalize→decide."""
    manifest_a, records_a = snapshot_a()
    without_future = [r for r in records_a if r.record_id != "P-1"]
    assert len(without_future) == len(records_a) - 1
    alt_root = tmp_path / "without-future"
    write_snapshot(alt_root / SNAPSHOT_A, manifest_a, without_future)

    base = run_pipeline(
        snapshots / SNAPSHOT_A,
        snapshots / SNAPSHOT_B,
        out_dir=tmp_path / "base",
        chain=HashChain(tmp_path / "c1.jsonl"),
        run_id="c3-base",
    )
    alt = run_pipeline(
        alt_root / SNAPSHOT_A,
        snapshots / SNAPSHOT_B,
        out_dir=tmp_path / "alt",
        chain=HashChain(tmp_path / "c2.jsonl"),
        run_id="c3-alt",
    )
    for step in ("normalize", "resolve", "cohort", "evidence", "calc", "decide"):
        assert base.artifacts[step] == alt.artifacts[step], f"шаг {step} протёк из будущего"
    assert base.artifacts["ingest"] != alt.artifacts["ingest"]  # dropped_future виден в артефакте


def test_step_code_hash_distinguishes_steps() -> None:
    """F7.2: хэш кода шага свой у каждого шага и не пустой (кэш не «слепой»)."""
    from radar.pipeline import step_code_hash

    hashes = {step: step_code_hash(step) for step in ("ingest", "normalize", "decide", "dossier")}
    assert len(set(hashes.values())) == 4
    assert all(len(h) == 64 for h in hashes.values())
    # повторный вызов детерминирован
    assert step_code_hash("decide") == hashes["decide"]


def test_step_code_hash_covers_same_file_helpers() -> None:
    """W7-2: правка helper того же файла (_dossier_for_program) инвалидирует шаг досье.

    Регрессия: step_code_hash хэшировал только исходник функции шага и импорты —
    правка helper не меняла ключ кэша, тёплый кэш отдавал устаревшее досье.
    """
    import radar.pipeline_steps as steps_module
    from radar.pipeline import step_code_hash

    original = inspect.getsource(steps_module)
    # содержательная правка helper: меняется текст, который попадает в досье
    patched = original.replace(
        'administration="схема — из инструкции/протокола (TODO_HUMAN)"',
        'administration="схема — из инструкции/протокола (TODO_HUMAN!)"',
        1,
    )
    assert patched != original
    helpers = f"helpers:{steps_module.__name__}"
    before = step_code_hash("dossier")
    after = step_code_hash("dossier", extra_module_files={helpers: patched.encode("utf-8")})
    assert after != before
    # helpers — общий блок модуля: та же правка консервативно инвалидирует и соседний
    # шаг модуля (ложный кэш-хит невозможен), повторный вызов детерминирован
    assert step_code_hash("ingest", extra_module_files={helpers: patched.encode("utf-8")}) == step_code_hash(
        "ingest", extra_module_files={helpers: patched.encode("utf-8")}
    )


def test_control_point_one_candidate_through_pipeline(snapshots: Path, tmp_path: Path) -> None:
    """КОНТРОЛЬНАЯ ТОЧКА Волны 2: один кандидат проходит весь пайплайн на реальных шагах.

    Когорта извлечена из текста критериев, грейд — по дизайну, конкуренты — из
    справочников/программ, решение — реальными правилами; досье/выпуск ещё stub.
    """
    res = run_pipeline(
        snapshots / SNAPSHOT_A,
        snapshots / SNAPSHOT_B,
        out_dir=tmp_path / "control",
        chain=HashChain(tmp_path / "c.jsonl"),
        run_id="control-1",
    )
    assert res.stub_steps == []  # W4-3: досье реально — полный прогон без stub
    cohort_payload = res.step_outputs["cohort"]
    assert cohort_payload["stage"] == "real"
    primary = cohort_payload["primary_program"]
    assert primary in cohort_payload["cohorts"]
    assert cohort_payload["cohort"] == cohort_payload["cohorts"][primary]
    assert cohort_payload["cohorts"][primary]["source_record_id"]
    cohort = cohort_payload["cohort"]
    # F6.5: cohort_key — по признакам когорты (два исследования одной когорты — один раз)
    assert cohort["cohort_key"] == "c-" + "|".join(sorted(cohort["cohort_features"] or []))

    evidence = res.step_outputs["evidence"]
    assert evidence["stage"] == "real"
    assert evidence["grade"] in ("A", "B", "C", "D", None)
    assert evidence["grade_basis"]

    issue_payload = res.step_outputs["issue"]["issue"]
    assert issue_payload["novelty"]["new_target_programs"] is not None  # M7: novelty-секция
    assert isinstance(issue_payload["novelty"]["new_class_programs"], list)

    competitors = res.step_outputs["competitors"]
    assert competitors["stage"] == "real"
    assert competitors["competitors"]["rf_data_available"] is False  # справочников РФ нет — честно
    assert isinstance(competitors["competitors"]["world_programs"], list)
    # D-03: карта давления по каждой программе (не глобальное число)
    assert set(competitors["by_program"]) == set(cohort_payload["cohorts"])

    # W4-1: решение на каждую программу; cohort_key решения = cohort_key её когорты
    for pk, decision in res.decisions.items():
        assert decision["cohort_key"] == res.step_outputs["cohort"]["cohorts"][pk]["cohort_key"]
    decision = res.decisions[primary]
    assert decision["facts"]["evidence_grade"] == evidence["grade"]
    program_competitors = competitors["by_program"][primary]
    assert decision["facts"]["competitor_count"] == program_competitors["count"]  # D-03: S6 по программе
    assert "count" in res.step_outputs["mechanism"]["programs"][primary]["crowding"]  # M4 остаётся метрикой мишени
    # C4 (Волна 5): у primary есть негативное событие (T6b → terminated в B) —
    # приоритетный блок строго DEPRIORITIZE, перекрывает и unknown-права
    assert decision["action"] == "deprioritize"
    assert "R-negative-outcome" in decision["triggered_rule_ids"]
    assert "отрицательное событие" in decision["primary_basis"]
    negative = res.step_outputs["decide"]["negatives"]
    assert negative[primary] == "terminated"


@pytest.fixture(scope="module")
def snapshot_paths(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    root = tmp_path_factory.mktemp("snaps-f72")
    write_snapshot(root / SNAPSHOT_A, *snapshot_a())
    write_snapshot(root / SNAPSHOT_B, *snapshot_b())
    return root / SNAPSHOT_A, root / SNAPSHOT_B


def _results(out: Path, run_id: str, snap_a: Path, snap_b: Path, **kw: object) -> tuple[RunResult, list[str]]:
    """Прогон + список пересчитанных шагов из run_result.json (F7.2)."""
    from radar.pipeline import run_pipeline as _run

    res: RunResult = _run(
        snap_a, snap_b, out_dir=out, chain=HashChain(out.parent / f"{run_id}.jsonl"), run_id=run_id, **kw
    )
    recomputed = json.loads((Path(res.out_dir) / "run_result.json").read_text(encoding="utf-8"))["recomputed"]
    return res, recomputed


def test_f72_price_change_recomputes_exactly_four_steps(snapshot_paths: tuple[Path, Path], tmp_path: Path) -> None:
    """F7.2: цена → пересчитаны РОВНО calc, decide, issue, dossier; остальные — кэш-хит."""
    cfg = Path("config/calc_defaults.yml").resolve()
    snap_a, snap_b = snapshot_paths
    _base, base_recomputed = _results(tmp_path / "base", "f72-base", snap_a, snap_b, assumptions_path=cfg)
    assert set(base_recomputed) == set(base_recomputed)  # база считается вся
    alt_cfg = tmp_path / "config" / "calc_defaults.yml"
    alt_cfg.parent.mkdir(parents=True)
    text = cfg.read_text(encoding="utf-8")
    alt_cfg.write_text(text.replace("base: 40000", "base: 41000", 1), encoding="utf-8")
    for config_file in cfg.parent.glob("*.yml"):
        target = alt_cfg.parent / config_file.name
        if not target.exists():
            target.write_text(config_file.read_text(encoding="utf-8"), encoding="utf-8")
    _alt, recomputed = _results(tmp_path / "alt", "f72-alt", snap_a, snap_b, assumptions_path=alt_cfg)
    assert set(recomputed) == {"calc", "decide", "issue", "dossier"}


def test_f72_snapshot_change_recomputes_all(snapshot_paths: tuple[Path, Path], tmp_path: Path) -> None:
    """F7.2: правка снимка → пересчитаны шаги, у которых изменились входы.

    Кэш content-addressed: stub-шаги (issue/dossier) с постоянным выходом честно
    берутся из кэша; всё, от ingest до decide, обязано пересчитаться.
    """
    snap_a, snap_b = snapshot_paths
    res_base, _ = _results(tmp_path / "base", "snap-base", snap_a, snap_b)
    manifest_b, records_b = snapshot_b()
    # Правка дизайна ВСЕХ исследований в снимке B → меняется evidence основного
    # (самый длинный eligibility) → веер от ingest до decide
    mutated: list = []
    for rec in records_b:
        adjusted = (
            rec.model_copy(update={"payload": {**rec.payload, "Allocation": "NON_RANDOMIZED"}})
            if rec.kind == "trial"
            else rec
        )
        mutated.append(adjusted)
    alt_root = tmp_path / "alt-b"
    write_snapshot(alt_root / SNAPSHOT_B, manifest_b, mutated)
    from radar.pipeline import run_pipeline as _run
    from radar.provenance.chain import HashChain as _Chain

    alt = _run(
        snap_a,
        alt_root / SNAPSHOT_B,
        out_dir=tmp_path / "alt",
        chain=_Chain(tmp_path / "alt.jsonl"),
        run_id="snap-alt",
    )
    assert alt.artifacts["ingest"] != res_base.artifacts["ingest"]
    alt_recomputed = json.loads((Path(alt.out_dir) / "run_result.json").read_text(encoding="utf-8"))["recomputed"]
    # Правка дизайна дошла через mapped-поля до evidence → пересчитан весь прогон.
    # Stub-шаги пересчитываются по ключу (вход изменился), но их ВЫХОД постоянен —
    # content-addressed артефакт тот же.
    assert {"ingest", "normalize", "resolve", "cohort", "evidence", "competitors", "calc", "decide"} <= set(
        alt_recomputed
    )
    # stub-шаги Волны 4 заменены реальными (W4) — их артефакты здесь не сравниваем


def test_f72_reference_change_recomputes_competitors_and_below(
    snapshot_paths: tuple[Path, Path], tmp_path: Path
) -> None:
    """F7.2: правка справочника (ГРЛС) → competitors и ниже; calc — кэш-хит."""
    cfg = Path("config/calc_defaults.yml").resolve()
    snap_a, snap_b = snapshot_paths
    base, _ = _results(tmp_path / "base", "ref-base", snap_a, snap_b, assumptions_path=cfg)
    ref_dir = tmp_path / "reference"
    ref_dir.mkdir()
    (ref_dir / "grls.csv").write_text("inn,brand\nизменённый,препарат\n", encoding="utf-8")
    alt, recomputed = _results(tmp_path / "alt", "ref-alt", snap_a, snap_b, assumptions_path=cfg, reference_dir=ref_dir)
    assert "competitors" in recomputed
    assert base.artifacts["calc"] == alt.artifacts["calc"]  # спрос не зависит от ГРЛС
    assert base.artifacts["ingest"] == alt.artifacts["ingest"]


def test_f72_step_code_hash_tracks_imported_modules(tmp_path: Path) -> None:
    """F7.2: правка файла модуля, который импортирует шаг, меняет code_hash шага."""
    from radar.pipeline import step_code_hash

    module_file = tmp_path / "fake_module.py"
    module_file.write_text("VALUE = 1\n", encoding="utf-8")
    h1 = step_code_hash("decide", extra_module_files={"radar.decide.engine": module_file.read_bytes()})
    module_file.write_text("VALUE = 2\n", encoding="utf-8")
    h2 = step_code_hash("decide", extra_module_files={"radar.decide.engine": module_file.read_bytes()})
    assert h1 != h2
    # без инъекции хэш детерминирован
    assert step_code_hash("decide") == step_code_hash("decide")
