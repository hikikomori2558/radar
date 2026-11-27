"""Интерфейс стыка с белковым модулем (МП §8) — только контракт, реализация не наша."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict

from contracts.base import Provenance
from contracts.entities import Molecule


class EnrichmentFact(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mol_id: str
    key: str  # напр. "structure.predicted_fold_confidence"
    value: Any
    unit: str | None
    method: str
    tool_version: str
    computed_at: datetime
    provenance: list[Provenance]
    kind: Literal["COMPUTED", "EXTERNAL"]  # вычислено моделью ≠ факт из реестра


@runtime_checkable
class CandidateEnricher(Protocol):
    """Точка подключения белковой части. По умолчанию — no-op (radar.plugins).

    Правила (МП §8): загрузка через entry-points `radar.plugins`; факты COMPUTED
    показываются отдельно от клинических доказательств; плагин не меняет
    решение рекомендации; упавший плагин не валит пайплайн (status=UNAVAILABLE).
    """

    name: str
    version: str

    def applicable(self, mol: Molecule) -> bool: ...

    def enrich(self, mol: Molecule) -> list[EnrichmentFact]: ...
