"""S12 Orchestrator — DAG шагов (МП §10): детерминированный граф с зависимостями.

Шаги S0–S10 с зависимостями; ветка чувствительности: смена цены/доли/года касается
ТОЛЬКО calc → decide → issue/dossier (инвалидация частичная, C7).
"""

from __future__ import annotations

from dataclasses import dataclass

from contracts.enums import Capability

# Шаги пайплайна: имя → (зависимости, capabilities, чувствительность к входам)
# inputs_sensitive: "assumptions" — пересчитывается при смене допущений (цена/доля/год);
#                  "snapshots" — пересчитывается при смене снимков.
PIPELINE: dict[str, dict[str, object]] = {
    "ingest": {"requires": ["io"], "inputs": "snapshots"},
    "normalize": {"requires": ["cpu", "io"], "inputs": "snapshots"},
    "resolve": {"requires": ["cpu"], "inputs": "snapshots"},
    "cohort": {"requires": ["cpu"], "inputs": "snapshots"},
    "evidence": {"requires": ["cpu"], "inputs": "snapshots"},
    "competitors": {"requires": ["cpu", "io"], "inputs": "snapshots"},
    "calc": {"requires": ["cpu"], "inputs": "assumptions"},
    "decide": {"requires": ["cpu"], "inputs": "assumptions"},
    "issue": {"requires": ["cpu"], "inputs": "assumptions"},
    "dossier": {"requires": ["cpu"], "inputs": "assumptions"},
    "verify_chain": {"requires": ["verifier"], "inputs": "snapshots"},
    "eval": {"requires": ["full_golden"], "inputs": "snapshots"},
}


def requires(name: str) -> set[Capability]:
    """Возможности воркера шага (роутинг по Capability, не «именам машин»)."""
    spec = PIPELINE.get(name)
    if spec is None:
        raise ValueError(f"неизвестный шаг DAG: {name}")
    raw = spec["requires"]
    if not isinstance(raw, list):
        raise ValueError(f"PIPELINE[{name}].requires обязан быть списком")
    return {Capability(str(r)) for r in raw}


def is_assumption_sensitive(name: str) -> bool:
    """Шаг пересчитывается при смене исходных условий (цена/доля/год) — C7."""
    spec = PIPELINE.get(name)
    if spec is None:
        raise ValueError(f"неизвестный шаг DAG: {name}")
    return bool(spec["inputs"] == "assumptions")


def invalidation_set(changed_inputs: str) -> set[str]:
    """Множество шагов, подлежащих пересчёту при изменении класса входов.

    changed_inputs='assumptions' → только calc→decide→issue→dossier (C7);
    changed_inputs='snapshots' → весь пайплайн.
    """
    out: set[str] = set()
    for name, spec in PIPELINE.items():
        if spec["inputs"] == changed_inputs or changed_inputs == "snapshots":
            out.add(name)
    return out


@dataclass(frozen=True)
class StepNode:
    name: str
    depends_on: tuple[str, ...]


# Зависимости шагов (единственный источник правды для графа; топосорт и кэш — отсюда).
# decide зависит от resolve: program_key и права (права — Волна 3) берутся из резолва,
# а не из литералов; F5-C расширит набор (cohort/evidence/competitors).
DEPS: dict[str, tuple[str, ...]] = {
    "ingest": (),
    "normalize": ("ingest",),
    "resolve": ("normalize",),
    "cohort": ("resolve", "normalize"),
    "evidence": ("cohort", "normalize", "resolve"),
    "competitors": ("evidence", "cohort", "normalize", "resolve"),
    "calc": ("evidence", "competitors"),
    "decide": ("calc", "resolve", "evidence", "cohort", "competitors"),
    "issue": ("decide",),
    "dossier": ("decide",),
    "verify_chain": ("ingest",),
    "eval": ("dossier",),
}


def dependencies(name: str) -> tuple[str, ...]:
    """Прямые зависимости шага (для StepContext.upstream и ключа кэша)."""
    if name not in DEPS:
        raise ValueError(f"неизвестный шаг DAG: {name}")
    return DEPS[name]


def topological_order(steps: list[str]) -> list[str]:
    """Стабильная топологическая сортировка подграфа шагов (детерминизм П9)."""
    deps = DEPS
    unknown = [s for s in steps if s not in deps]
    if unknown:
        raise ValueError(f"шаги вне DAG: {unknown}")
    chosen = set(steps)
    ordered: list[str] = []
    visited: set[str] = set()

    def visit(node: str, stack: set[str]) -> None:
        if node in visited or node not in chosen:
            return
        if node in stack:
            raise ValueError(f"цикл в DAG: {node}")
        stack.add(node)
        for dep in deps[node]:
            visit(dep, stack)
        stack.discard(node)
        visited.add(node)
        ordered.append(node)

    for step in sorted(steps):  # стабильность по имени
        visit(step, set())
    return ordered
