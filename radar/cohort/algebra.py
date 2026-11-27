"""S4 Cohort Algebra (МП §S4): непересекающиеся листья, сумма ≤ родитель (hypothesis).

- Когорты — множества признаков; операции: пересечение, вычитание.
- Расчёт ведётся ТОЛЬКО по непересекающимся листьям; сумма листьев ≤ родитель (проверка).
- Когорта без численности → UNKNOWN и «не определено» с перечнем входов, не 0 (П/§S4).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from radar.provenance.chain import sha256_hex


@dataclass(frozen=True)
class CohortNode:
    """Когорта как frozen-множество признаков (хэшируемая, для алгебры множеств)."""

    name: str
    features: frozenset[str]
    population: int | None  # численность из справочников; None = UNKNOWN (не 0)

    @property
    def key(self) -> str:
        return "leaf-" + sha256_hex("|".join(sorted(self.features)))[:16] if self.features else "leaf-empty"

    def is_unknown_population(self) -> bool:
        return self.population is None


@dataclass
class AlgebraResult:
    leaves: list[CohortNode]
    parent_total: int | None  # None = у родителя UNKNOWN
    leaves_total: int | None  # None = хотя бы один лист UNKNOWN или противоречие
    undefined_inputs: list[str]  # перечень недостающих входов (МП §S4)
    inconsistent: bool = False  # сумма подгрупп > родителя — противоречие данных (C2-родня)

    @property
    def defined(self) -> bool:
        return self.leaves_total is not None


def intersect(a: CohortNode, b: CohortNode) -> CohortNode:
    """Пересечение когорт: признаки объединяются; численность — только если ОБА известны."""
    if a.population is None or b.population is None:
        pop = None
    else:
        # пересечение ≤ min(a, b); точное значение — из справочника листа, не вычисляется
        pop = min(a.population, b.population) if a.name != b.name else a.population
    return CohortNode(name=f"{a.name} ∩ {b.name}", features=a.features | b.features, population=pop)


def subtract(a: CohortNode, b: CohortNode) -> CohortNode:
    r"""Вычитание b из a: дополнение В РАМКАХ родителя (mCRPC \ BRCA+).

    Когорта-риск — не множество пересечений: признаки родителя сохраняются,
    добавляется маркер исключения; численность — разность, если обе известны."""
    return CohortNode(
        name=f"{a.name} \\ {b.name}",
        features=frozenset(a.features | {f"−{b.name}"}),
        population=_diff_population(a, b),
    )


def _diff_population(a: CohortNode, b: CohortNode) -> int | None:
    if a.population is None or b.population is None:
        return None
    return max(a.population - b.population, 0)


def disjoint_leaves(parent: CohortNode, subgroups: list[CohortNode]) -> AlgebraResult:
    r"""Разбиение родителя на НЕПЕРЕСЕКАЮЩИЕСЯ листья по вложенным подгруппам.

    Лист k = (родитель ∩ подгруппа k) и «родитель \ все подгруппы».
    Признаки листьев попарно различаются добавленным признаком подгруппы (проверка).
    """
    if not subgroups:
        return AlgebraResult(
            leaves=[parent],
            parent_total=parent.population,
            leaves_total=parent.population,
            undefined_inputs=[] if parent.population is not None else [f"population[{parent.name}]"],
        )
    seen_markers: set[str] = set()
    leaves: list[CohortNode] = []
    undefined_inputs: list[str] = []
    for sg in subgroups:
        if sg.name in seen_markers:
            raise ValueError(f"пересечение листьев: подгруппа {sg.name} дублируется")
        seen_markers.add(sg.name)
        leaf_features = frozenset(parent.features | {f"⊂{sg.name}"})
        pop = None
        if parent.population is not None and sg.population is not None:
            pop = min(parent.population, sg.population)
        else:
            undefined_inputs.append(f"population[{sg.name}]")
        leaves.append(CohortNode(name=f"{parent.name} ⊂ {sg.name}", features=leaf_features, population=pop))
    # остаток: родитель без подгрупп — число как «прочее» известно только если все подгруппы известны
    rest_pop: int | None = None
    if parent.population is not None and all(sg.population is not None for sg in subgroups):
        known_pops = [int(sg.population) for sg in subgroups if sg.population is not None]
        rest_pop = max(parent.population - sum(known_pops), 0)
    else:
        undefined_inputs.append(f"population[{parent.name} \\ others]")
    rest = CohortNode(
        name=f"{parent.name} \\ others", features=frozenset(parent.features | {"−others"}), population=rest_pop
    )
    leaves.append(rest)

    known_leaf_pops = [int(leaf.population) for leaf in leaves if leaf.population is not None]
    leaves_total = None if len(known_leaf_pops) != len(leaves) else sum(known_leaf_pops)
    inconsistent = False
    if parent.population is not None and leaves_total is not None and leaves_total > parent.population:
        # МП §S4: сумма листьев ≤ родитель. Нарушение = противоречие входных данных:
        # помечаем, «не определено» и не валим расчёт исключением.
        inconsistent = True
        leaves_total = None
        undefined_inputs.append(
            f"инвариант: сумма подгрупп {leaves_total or 'Σ'} > родителя {parent.population} — противоречие"
        )
    return AlgebraResult(
        leaves=leaves,
        parent_total=parent.population,
        leaves_total=leaves_total,
        undefined_inputs=undefined_inputs,
        inconsistent=inconsistent,
    )


def demand_inputs(algebra: AlgebraResult) -> dict[str, Any]:
    """Входы расчёта по листьям; нет численности → «не определено» + перечень (не 0!)."""
    if not algebra.defined:
        return {
            "defined": False,
            "missing": algebra.undefined_inputs,
            "note": "расчёт возвращает «не определено» с перечнем недостающих входов, а не ноль (МП §S4)",
        }
    return {
        "defined": True,
        "leaves_total": algebra.leaves_total,
        "parent_total": algebra.parent_total,
    }


def leaf_share(leaf: CohortNode, parent_total: int) -> Decimal:
    """Доля листа в родителе (Decimal; ноль разрешён только при нулевом листе)."""
    if leaf.population is None:
        raise ValueError("доля не определена: численность листа UNKNOWN")
    if parent_total == 0:
        return Decimal(0)
    return Decimal(leaf.population) / Decimal(parent_total)
