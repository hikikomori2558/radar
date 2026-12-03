"""W7-1 (МП §8, ADR-0014): шаг enrich — честные статусы, изоляция, кэш по снапшоту.

Плагины подменяются: проверяется СТЫК — что пайплайн передаёт плагину, что делает
с его ответом и когда пересчитывает. Настоящий oncocore-facts — в W7-3.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from contracts.plugins import EnrichmentFact
from radar.ingest.fixtures import SNAPSHOT_A, SNAPSHOT_B, snapshot_a, snapshot_b
from radar.ingest.loader import write_snapshot
from radar.paths import data_dir
from radar.pipeline import RunResult, run_pipeline
from radar.plugins import loader as loader_module
from radar.plugins.loader import KNOWLEDGE_SNAPSHOT_RELPATH, NoOpEnricher
from radar.provenance.manifest import file_sha256

from tests.conftest import make_provenance

REFERENCE = "data/fixtures/reference"


class _Facts:
    """Плагин, читающий снапшот: значение факта = первые байты файла (нужно тесту кэша)."""

    name = "fake-facts"
    version = "0.0.1"

    def __init__(self, snapshot_path: Path | None = None):
        self.snapshot_path = snapshot_path

    def applicable(self, mol: Any) -> bool:
        return bool(mol.targets)

    def enrich(self, mol: Any) -> list[EnrichmentFact]:
        path = self.snapshot_path
        text = path.read_text(encoding="utf-8") if path and path.is_file() else ""
        return [
            _fact(mol.mol_id, f"{mol.targets[0]}.target.role", text[:8]),
            _fact(mol.mol_id, f"{mol.targets[0]}.target.structure.alphafold", None),
        ]


class _Exploding(_Facts):
    name = "exploding"

    def enrich(self, mol: Any) -> list[EnrichmentFact]:
        raise RuntimeError("плагин сломался")


def _fact(mol_id: str, key: str, value: object) -> EnrichmentFact:
    return EnrichmentFact(
        mol_id=mol_id,
        key=key,
        value=value,
        unit=None,
        method="fake",
        tool_version="0.0.1",
        computed_at=datetime(2026, 11, 29, 12, tzinfo=UTC),
        provenance=[make_provenance()],
        kind="COMPUTED",
    )


@pytest.fixture(scope="module")
def snapshots(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("enrich-snaps")
    write_snapshot(root / SNAPSHOT_A, *snapshot_a())
    write_snapshot(root / SNAPSHOT_B, *snapshot_b())
    return root


def _run(snapshots: Path, out: Path, run_id: str) -> RunResult:
    """Прогон с фикстурными справочниками: без них нет ни mol_id, ни мишеней."""
    return run_pipeline(
        snapshots / SNAPSHOT_A, snapshots / SNAPSHOT_B, reference_dir=REFERENCE, out_dir=out, run_id=run_id
    )


def _write_snapshot(text: str) -> Path:
    path = data_dir() / KNOWLEDGE_SNAPSHOT_RELPATH  # изолирован RADAR_HOME
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _install(monkeypatch: pytest.MonkeyPatch, plugin_class: type, calls: list | None = None) -> None:
    def load(init: dict[str, Any] | None = None) -> list:
        if calls is not None:
            calls.append(init)
        return [plugin_class(**(init or {})), NoOpEnricher()]

    monkeypatch.setattr(loader_module, "load_enrichers", load)


def _enrich(res: RunResult) -> dict[str, Any]:
    payload = json.loads((Path(res.out_dir) / "run_result.json").read_text(encoding="utf-8"))
    assert payload["stub_steps"] == []  # пайплайн цел при любом статусе плагинов
    return json.loads((Path(res.out_dir) / "steps" / "enrich.json").read_text(encoding="utf-8"))


def _recomputed(res: RunResult) -> list[str]:
    return json.loads((Path(res.out_dir) / "run_result.json").read_text(encoding="utf-8"))["recomputed"]


def _by_mol(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {entry["mol_id"]: entry for entry in payload["programs"].values()}


def test_init_kwargs_follow_constructor_signature() -> None:
    """Плагину уходят только аргументы, принятые конструктором; **kwargs — все."""

    class _With:
        def __init__(self, snapshot_path: str = "") -> None:
            self.snapshot_path = snapshot_path

    class _Kwargs:
        def __init__(self, **kw: object) -> None:
            self.kw = kw

    with_path = loader_module._instantiate(_With, {"snapshot_path": "p", "junk": 1})
    assert with_path.snapshot_path == "p"
    assert loader_module._instantiate(_Kwargs, {"a": 1}).kw == {"a": 1}


def test_no_snapshot_is_honest(snapshots: Path, tmp_path: Path) -> None:
    """Снапшота нет → no_snapshot у каждой программы; снапшот ищется от data_dir, не от cwd."""
    res = _run(snapshots, tmp_path / "run", "enrich-missing")
    assert res.enrich_status and set(res.enrich_status.values()) == {"no_snapshot"}
    payload = _enrich(res)
    assert payload["snapshot"] == {"path": KNOWLEDGE_SNAPSHOT_RELPATH, "sha256": "missing", "status": "missing"}
    assert all(entry["blocks"] == [] for entry in payload["programs"].values())


def test_facts_reach_blocks_with_explicit_snapshot_path(
    snapshots: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Плагин получает ЯВНЫЙ путь от data_dir; факты → блоки; мишени — из справочника."""
    calls: list[dict[str, Any] | None] = []
    _install(monkeypatch, _Facts, calls)
    snapshot_file = _write_snapshot('{"fake": "snapshot-v1"}')
    res = _run(snapshots, tmp_path / "run", "enrich-facts")
    assert {"snapshot_path": snapshot_file} in calls
    payload = _enrich(res)
    expected = {"path": KNOWLEDGE_SNAPSHOT_RELPATH, "sha256": file_sha256(snapshot_file), "status": "ok"}
    assert payload["snapshot"] == expected
    assert payload["plugins"] == [{"name": "fake-facts", "version": "0.0.1"}]
    by_mol = _by_mol(payload)
    ar = by_mol["mol-zx1042"]
    assert ar["targets"] == ["AR"] and ar["status"] == "ok"
    assert by_mol["mol-zx1043"]["targets"] == ["ATM"] and by_mol["mol-zx1044"]["status"] == "no_targets"
    assert ar["facts_known"] == 1 and ar["facts_unavailable"] == 1
    assert [block["plugin_name"] for block in ar["blocks"]] == ["fake-facts"]
    assert "AR.target.role" in [fact["key"] for fact in ar["blocks"][0]["facts"]]
    assert "ok" in res.enrich_status.values()


def test_failing_plugin_is_unavailable_not_fatal(
    snapshots: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Упавший плагин → unavailable + текст ошибки; пайплайн и досье целы (МП §8)."""
    _install(monkeypatch, _Exploding)
    _write_snapshot('{"fake": "snapshot-v1"}')
    res = _run(snapshots, tmp_path / "run", "enrich-boom")
    assert res.dossiers
    ar = _by_mol(_enrich(res))["mol-zx1042"]
    assert ar["status"] == "unavailable" and ar["blocks"] == []
    assert len(ar["errors"]) == 1 and "плагин сломался" in ar["errors"][0]
    assert set(res.enrich_status.values()) <= {"unavailable", "no_targets"}


def test_snapshot_swap_recomputes_only_enrich_branch(
    snapshots: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ADR-0012/C7: смена снапшота → пересчитаны ровно enrich и dossier; без изменений — кэш-хит."""
    _install(monkeypatch, _Facts)
    _write_snapshot("v1 first")
    first = _run(snapshots, tmp_path / "r1", "swap-1")
    _write_snapshot("v2 other")
    second = _run(snapshots, tmp_path / "r2", "swap-2")
    third = _run(snapshots, tmp_path / "r3", "swap-3")
    assert set(_recomputed(second)) == {"enrich", "dossier"}
    assert _recomputed(third) == []
    # решение не пересчитано и байт-идентично: enrich не входит в deps decide
    assert second.artifacts["decide"] == first.artifacts["decide"]
    assert _by_mol(_enrich(second))["mol-zx1042"]["blocks"] != _by_mol(_enrich(first))["mol-zx1042"]["blocks"]


def test_v2_snapshot_is_preferred_over_v1() -> None:
    """PR14: enrich читает v2, если он есть; v1 остаётся фолбэком."""
    from radar.paths import data_dir
    from radar.plugins.loader import knowledge_snapshot_path

    artifacts = data_dir() / "artifacts"
    artifacts.mkdir(parents=True, exist_ok=True)
    (artifacts / "oncocore-snapshot-v1.json").write_text("{}", encoding="utf-8")
    (artifacts / "oncocore-snapshot-v2.json").write_text("{}", encoding="utf-8")
    assert knowledge_snapshot_path().name == "oncocore-snapshot-v2.json"
