"""W7-3: сквозной тест с НАСТОЯЩИМ плагином oncocore-facts и его снапшотом.

Снапшот собирается офлайн-эмиттером oncocore (stdlib, ADR-0012) на гены из
фикстурного справочника молекул (AR/ATM/PIK3CA). Плагин установлен через
uv workspace extra `enrich` (entry-point radar.plugins). Без сети.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from radar.ingest.fixtures import SNAPSHOT_A, SNAPSHOT_B, snapshot_a, snapshot_b
from radar.ingest.loader import write_snapshot
from radar.pipeline import run_pipeline
from radar.plugins.loader import knowledge_snapshot_path

EMITTER = Path("oncocore/scripts/make_snapshot.py")
REFERENCE = "data/fixtures/reference"
NOW = "2026-11-29T12:00:00+00:00"


def _emit(out: Path, genes: str = "AR,ATM,PIK3CA") -> Path:
    subprocess.run(
        [sys.executable, str(EMITTER), "--out", str(out), "--now", NOW, "--genes", genes],
        check=True,
        capture_output=True,
        text=True,
    )
    return out


@pytest.fixture(scope="module")
def snapshots(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("e2e-snaps")
    write_snapshot(root / SNAPSHOT_A, *snapshot_a())
    write_snapshot(root / SNAPSHOT_B, *snapshot_b())
    return root


@pytest.fixture(scope="module")
def knowledge_snapshot(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Настоящий снапшот знаний от эмиттера oncocore — собирается в tmp.

    Ставится в data_dir() ВНУТРИ теста (helper ниже): env RADAR_HOME действует
    только на уровне теста, а module-fixture выполняется до autouse-фикстуры.
    """
    target = tmp_path_factory.mktemp("kb") / "oncocore-snapshot-v1.json"
    _emit(target)
    return target


def _install_snapshot(snapshot: Path) -> Path:
    """Копия снапшота в изолированный data_dir (RADAR_HOME текущего теста)."""
    import shutil

    target = knowledge_snapshot_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(snapshot, target)
    return target


def _run(snapshots: Path, out: Path, run_id: str) -> object:
    return run_pipeline(
        snapshots / SNAPSHOT_A, snapshots / SNAPSHOT_B, reference_dir=REFERENCE, out_dir=out, run_id=run_id
    )


def test_emitter_is_deterministic(tmp_path: Path) -> None:
    """ADR-0012: две сборки с одним --now — байт-в-байт один snapshot_id."""
    a = _emit(tmp_path / "a.json")
    b = _emit(tmp_path / "b.json")
    assert a.read_bytes() == b.read_bytes()


def test_real_snapshot_enriches_dossiers(snapshots: Path, knowledge_snapshot: Path, tmp_path: Path) -> None:
    """Полный прогон с настоящим плагином: ok-программы с фактами, факты видны в MD."""
    _install_snapshot(knowledge_snapshot)
    res = _run(snapshots, tmp_path / "run", "oncocore-e2e")
    assert res.stub_steps == []
    enrich = json_loads(res, "enrich")
    ok = {pk: entry for pk, entry in enrich["programs"].items() if entry["status"] == "ok"}
    assert ok, "программы с мишенями AR/ATM/PIK3CA обязаны получить факты"
    assert {entry["molecule"] for entry in ok.values()} >= {"ZX-1042", "ZX-1043"}
    assert enrich["plugins"] == [{"name": "oncocore-facts", "version": "1.0.0"}]
    # факты в MD и они grounded (рендер сам отклонил бы лишние числа)
    for pk, entry in ok.items():
        if pk not in res.dossiers:  # досье — top-3 выпуска
            continue
        md = (tmp_path / "run" / "dossiers" / f"dossier-{pk}.md").read_text(encoding="utf-8")
        assert "(COMPUTED)" in md and "oncocore-facts" in md
        for fact in entry["blocks"][0]["facts"]:
            assert fact["key"] in md
    assert "AR.target.role" in json.dumps([e["blocks"] for e in ok.values()])


def test_decision_untouched_by_real_snapshot(snapshots: Path, knowledge_snapshot: Path, tmp_path: Path) -> None:
    """Главная гарантия МП §8: decide байт-идентичен со снапшотом и без него."""
    target = _install_snapshot(knowledge_snapshot)
    with_facts = _run(snapshots, tmp_path / "with", "oncocore-with")
    target.unlink()  # снапшот долой
    try:
        without = _run(snapshots, tmp_path / "without", "oncocore-without")
    finally:
        shutil.copyfile(knowledge_snapshot, target)  # вернуть (не обязателен для других тестов)
    assert with_facts.artifacts["decide"] == without.artifacts["decide"]
    assert with_facts.artifacts["calc"] == without.artifacts["calc"]
    # при этом ветка enrichment реально изменилась
    assert with_facts.artifacts["enrich"] != without.artifacts["enrich"]


def json_loads(res: object, step: str) -> dict:
    import json

    return json.loads((Path(str(res.out_dir)) / "steps" / f"{step}.json").read_text(encoding="utf-8"))
