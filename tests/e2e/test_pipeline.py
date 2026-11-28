"""e2e-тесты пайплайна (FIX F1, приёмка каркаса).

Красные до реализации radar/pipeline.py. Проверяют ТОЛЬКО публичный вход
run_pipeline — не внутренности с самодельными входами (FIX §0.2).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from radar.ingest.fixtures import SNAPSHOT_A, SNAPSHOT_B, snapshot_a, snapshot_b
from radar.ingest.loader import write_snapshot
from radar.pipeline import PipelineError, run_pipeline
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
        for s in ("ingest", "normalize", "resolve", "cohort", "evidence", "competitors", "calc", "decide")
        if s not in res.stub_steps
    ]
    assert real_steps == ["ingest", "normalize", "resolve", "cohort", "evidence", "competitors", "calc", "decide"]
    assert res.stub_steps == ["dossier", "issue"]  # Волна 4 (F2); остальное — реальные шаги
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
    assert n == 4  # 2 snapshot + run + decision
    assert res.chain_tip == chain.tip()
    types = [rec["type"] for rec in chain._load()]
    assert types == ["snapshot", "snapshot", "decision", "run"] or types.count("run") == 1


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
    """C7/F7.2: смена цены НЕ пересчитывает ingest/normalize/resolve, но меняет calc→decide."""
    cfg = Path("config/calc_defaults.yml").resolve()
    rules = cfg.parent / "decide_rules.yml"
    base = run_pipeline(
        snapshots / SNAPSHOT_A,
        snapshots / SNAPSHOT_B,
        assumptions_path=cfg,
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
    (alt_cfg.parent / "decide_rules.yml").write_text(rules.read_text(encoding="utf-8"), encoding="utf-8")
    alt = run_pipeline(
        snapshots / SNAPSHOT_A,
        snapshots / SNAPSHOT_B,
        assumptions_path=alt_cfg,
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
    assert res.stub_steps == ["dossier", "issue"]
    cohort_payload = res.step_outputs["cohort"]
    assert cohort_payload["stage"] == "real"
    assert cohort_payload["source_record_id"]  # из какого текста извлекли — видно
    cohort = cohort_payload["cohort"]
    assert cohort["cohort_key"] == f"c-{cohort_payload['primary_program']}"

    evidence = res.step_outputs["evidence"]
    assert evidence["stage"] == "real"
    assert evidence["grade"] in ("A", "B", "C", "D", None)
    assert evidence["grade_basis"]

    competitors = res.step_outputs["competitors"]
    assert competitors["stage"] == "real"
    assert competitors["competitors"]["rf_data_available"] is False  # справочников РФ нет — честно
    assert isinstance(competitors["competitors"]["world_programs"], list)

    decision = next(iter(res.decisions.values()))
    assert decision["cohort_key"] == cohort["cohort_key"]
    assert decision["facts"]["evidence_grade"] == evidence["grade"]
    assert decision["facts"]["competitor_count"] == competitors["world_programs_count"]
    # права unknown до Волны 3 → действие не выше WATCH
    assert decision["action"] == "watch"
    assert "R-rights-unknown" in decision["triggered_rule_ids"]
