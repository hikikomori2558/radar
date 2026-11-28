"""S12 Orchestrator — DAG шагов (МП §10): совместимая обёртка над graph (F7.1).

Единственный источник описания графа — radar/orchestrator/graph.py (StepSpec/STEPS);
этот модуль оставлен для обратной совместимости импортов и НИЧЕГО не описывает сам.
"""

from __future__ import annotations

from dataclasses import dataclass

from radar.orchestrator.graph import (
    DEPS,
    STEPS,
    StepSpec,
    dependencies,
    invalidation_set,
    is_assumption_sensitive,
    requires,
    spec,
    steps_with_input_class,
    topological_order,
)

__all__ = [
    "DEPS",
    "STEPS",
    "StepNode",
    "StepSpec",
    "dependencies",
    "invalidation_set",
    "is_assumption_sensitive",
    "requires",
    "spec",
    "steps_with_input_class",
    "topological_order",
]


@dataclass(frozen=True)
class StepNode:
    name: str
    depends_on: tuple[str, ...]
