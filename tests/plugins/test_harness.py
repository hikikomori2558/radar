"""Харнесс плагинов (issue #61, МП §8): падение изолировано, факты → блоки и в MD,
решение не тронуто. Плагины подменяются; настоящий oncocore-facts — в W7-3."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from contracts.plugins import EnrichmentFact
from radar.ingest.fixtures import SNAPSHOT_A, SNAPSHOT_B, snapshot_a, snapshot_b
from radar.ingest.loader import write_snapshot
from radar.pipeline import run_pipeline
from radar.plugins import loader as loader_module
from radar.plugins.loader import NoOpEnricher

from tests.conftest import make_provenance

REFERENCE = "data/fixtures/reference"


class _Good:
    name = "good-facts"
    version = "2.0"

    def __init__(self, snapshot_path: Path | None = None):
        self.snapshot_path = snapshot_path

    def applicable(self, mol: Any) -> bool:
        return bool(mol.targets)

    def enrich(self, mol: Any) -> list[EnrichmentFact]:
        return [
            EnrichmentFact(
                mol_id=mol.mol_id,
                key=f"{mol.targets[0]}.target.role",
                value="oncogene",
                unit=None,
                method="kb",
                tool_version="2.0",
                computed_at=datetime(2026, 11, 29, 12, tzinfo=UTC),
                provenance=[make_provenance()],
                kind="COMPUTED",
            )
        ]


class _Exploding(_Good):
    name = "exploding"

    def enrich(self, mol: Any) -> list[EnrichmentFact]:
        raise RuntimeError("модель недоступна")


@pytest.fixture(scope="module")
def snapshots(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("harness-snaps")
    write_snapshot(root / SNAPSHOT_A, *snapshot_a())
    write_snapshot(root / SNAPSHOT_B, *snapshot_b())
    return root


def _run(snapshots: Path, out: Path, run_id: str) -> Any:
    return run_pipeline(
        snapshots / SNAPSHOT_A, snapshots / SNAPSHOT_B, reference_dir=REFERENCE, out_dir=out, run_id=run_id
    )


def _install(monkeypatch: pytest.MonkeyPatch, plugin_class: type) -> None:
    monkeypatch.setattr(
        loader_module, "load_enrichers", lambda init=None: [plugin_class(**(init or {})), NoOpEnricher()]
    )


def _write_snapshot() -> None:
    """Файл снапшота от data_dir: без него шаг честно ставит no_snapshot всем."""
    from radar.plugins.loader import knowledge_snapshot_path

    path = knowledge_snapshot_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"fake": true}', encoding="utf-8")


def _dossier_artifact(out: Path, pk: str) -> dict[str, Any]:
    payload = json.loads((out / "steps" / "dossier.json").read_text(encoding="utf-8"))
    return payload["dossiers"][pk]


def _enriched_pk(out: Path) -> str:
    """Программа со статусом ok (мишени + факты), попавшая в досье — её MD и проверяем."""
    payload = json.loads((out / "steps" / "enrich.json").read_text(encoding="utf-8"))
    ok = {pk for pk, entry in payload["programs"].items() if entry["status"] == "ok"}
    dossiers = json.loads((out / "steps" / "dossier.json").read_text(encoding="utf-8"))["dossiers"]
    chosen = sorted(ok & dossiers.keys())
    assert chosen, f"в досье нет программ с фактами: ok={sorted(ok)}, dossiers={sorted(dossiers)}"
    return chosen[0]


def test_failing_plugin_does_not_crash_pipeline(
    snapshots: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Падение плагина изолировано в пайплайне: прогон реален, досье строятся."""
    _install(monkeypatch, _Exploding)
    res = _run(snapshots, tmp_path / "run", "harness-boom")
    assert res.stub_steps == [] and res.dossiers


def test_computed_facts_reach_blocks_and_markdown(
    snapshots: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Факты → ComputedFactsBlock (список — JSON, не repr) и видны в MD (FIX_PASS_PLAN §9)."""
    _install(monkeypatch, _Good)
    _write_snapshot()
    res = _run(snapshots, tmp_path / "run", "harness-md")
    pk = _enriched_pk(Path(res.out_dir))
    dossier = _dossier_artifact(Path(res.out_dir), pk)
    assert dossier["computed_facts"], "у программы с мишенью из справочника есть COMPUTED-блок"
    block = dossier["computed_facts"][0]
    assert block["plugin_name"] == "good-facts" and block["plugin_version"] == "2.0"
    fact = block["facts"][0]
    assert fact["kind"] == "COMPUTED" and fact["method"] == "kb"
    md = next((Path(res.out_dir) / "dossiers").glob(f"dossier-{pk}.md")).read_text(encoding="utf-8")
    assert "(COMPUTED)" in md and "не влияют" in md  # блок отдельный + явная оговорка
    assert fact["key"] in md and fact["value"] in md  # факт виден


def test_markdown_without_facts_is_explicit(snapshots: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Без фактов MD не молчит: явная причина недоступности COMPUTED-блока."""
    monkeypatch.setattr(loader_module, "load_enrichers", lambda init=None: [NoOpEnricher()])
    res = _run(snapshots, tmp_path / "run", "harness-empty")
    pk = next(iter(sorted(res.dossiers)))
    md = next((Path(res.out_dir) / "dossiers").glob(f"dossier-{pk}.md")).read_text(encoding="utf-8")
    assert "COMPUTED-факты недоступны" in md


def test_decision_untouched_by_plugin(snapshots: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Главная гарантия МП §8: хэш артефакта decide идентичен с плагином и без него."""
    _install(monkeypatch, _Good)
    _write_snapshot()
    with_facts = _run(snapshots, tmp_path / "with", "harness-with")
    monkeypatch.setattr(loader_module, "load_enrichers", lambda init=None: [NoOpEnricher()])
    without = _run(snapshots, tmp_path / "without", "harness-without")
    assert with_facts.artifacts["decide"] == without.artifacts["decide"]
    assert with_facts.artifacts["calc"] == without.artifacts["calc"]
    with_plugin = json.loads((Path(with_facts.out_dir) / "run_result.json").read_text(encoding="utf-8"))
    assert any(status == "ok" for status in with_plugin["enrich_status"].values())  # факты действительно были
