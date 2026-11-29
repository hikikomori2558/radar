"""Плагины (МП §8): изоляция падений, no-op по умолчанию, COMPUTED отдельно."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from contracts.base import Field, FieldStatus
from contracts.entities import Molecule, NameVariant
from contracts.plugins import EnrichmentFact
from radar.plugins import loader as loader_module
from radar.plugins.loader import NoOpEnricher, load_enrichers, to_computed_blocks

from tests.conftest import make_provenance

PROV = [make_provenance()]


def _mol() -> Molecule:
    return Molecule(
        mol_id="m-ZX1042",
        names=[NameVariant(text="ZX-1042", lang="en", kind="code", provenance=PROV)],
        modality=Field(status=FieldStatus.KNOWN, value="small_molecule", provenance=PROV),
        targets=Field(status=FieldStatus.UNKNOWN),
        merged_from=[],
        resolution_evidence=[],
    )


def test_noop_enricher_returns_no_facts() -> None:
    e = NoOpEnricher()
    assert e.applicable(_mol())
    assert e.enrich(_mol()) == []


def test_load_enrichers_always_has_noop() -> None:
    names = [e.name for e in load_enrichers()]
    assert "noop" in names


def test_failing_plugin_isolated(monkeypatch: pytest.MonkeyPatch) -> None:
    """Упавший плагин → status unavailable, пайплайн жив (МП §8)."""

    class Exploding:
        name = "boom"
        version = "0.1"

        def applicable(self, mol: Molecule) -> bool:
            return True

        def enrich(self, mol: Molecule) -> list:
            raise RuntimeError("модель упала")

    # подмена только на время теста: пайплайн зовёт load_enrichers с init= (W7-1)
    monkeypatch.setattr(loader_module, "load_enrichers", lambda: [Exploding()])
    results2 = loader_module.run_enrichers(_mol())
    assert len(results2) == 1
    assert results2[0].status == "unavailable"
    assert results2[0].error is not None


def test_computed_blocks_only_when_facts(monkeypatch: pytest.MonkeyPatch) -> None:
    class Good:
        name = "good"
        version = "1.0"

        def applicable(self, mol: Molecule) -> bool:
            return True

        def enrich(self, mol: Molecule) -> list[EnrichmentFact]:
            return [
                EnrichmentFact(
                    mol_id="m-ZX1042",
                    key="structure.fold_confidence",
                    value=0.87,
                    unit=None,
                    method="alphafold-like",
                    tool_version="1.0",
                    computed_at=datetime(2026, 11, 28, tzinfo=UTC),
                    provenance=[],
                    kind="COMPUTED",
                )
            ]

    monkeypatch.setattr(loader_module, "load_enrichers", lambda: [Good()])
    blocks = to_computed_blocks(loader_module.run_enrichers(_mol()))
    assert len(blocks) == 1
    assert blocks[0].facts[0]["key"] == "structure.fold_confidence"
    assert blocks[0].facts[0]["kind"] == "COMPUTED"
