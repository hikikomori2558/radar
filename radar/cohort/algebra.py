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
    # F6.5: mode = exact (отношения объявлены, листья точны) | upper_bound (пересечения
    # неизвестны — только граница) | undefined (расчёт по листьям не ведётся)
    mode: str = "exact"

    @property
    def defined(self) -> bool:
        return self.leaves_total is not None


@dataclass(frozen=True)
class SubgroupDecl:
    """Объявление отношения подгруппы (F6.5) — ДАННЫЕ из config/cohort_relations.yml.

    relation: subset_of (sg ⊆ parent) | mutually_exclusive_with | overlap_known
    (overlap_n = известное пересечение). Подгруппа БЕЗ объявления → расчёт по
    листьям не ведётся (не тихая сумма).
    """

    node: CohortNode
    relation: str = "unknown"
    overlap_n: int | None = None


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


def disjoint_leaves(
    parent: CohortNode, subgroups: list[CohortNode], declarations: list[SubgroupDecl] | None = None
) -> AlgebraResult:
    r"""Разбиение родителя на НЕПЕРЕСЕКАЮЩИЕСЯ листья (F6.5).

    Отношения подгрупп объявлены ДАННЫМИ (declarations):
    - все отношения объявлены (subset_of / mutually_exclusive_with / overlap_known) →
      листья ТОЧНЫ (включение-исключение);
    - есть подгруппа без объявления → UNKNOWN-пересечение: расчёт по листьям НЕ ведётся,
      доступна только верхняя граница = parent.population (mode=upper_bound);
    - инвариант МП §S4: фактическая сумма листьев ≤ родитель; нарушение → противоречие.
    """
    decls = {d.node.name: d for d in (declarations or [])}
    declared_all = all(sg.name in decls and decls[sg.name].relation != "unknown" for sg in subgroups)
    if not subgroups or not declared_all:
        undeclared = [sg.name for sg in subgroups if sg.name not in decls or decls[sg.name].relation == "unknown"]
        missing = [
            *(f"relation[{name}]" for name in undeclared),
            *([] if parent.population is not None else [f"population[{parent.name}]"]),
        ]
        return AlgebraResult(
            leaves=[parent],
            parent_total=parent.population,
            leaves_total=None,
            undefined_inputs=missing,
            mode="upper_bound" if parent.population is not None else "undefined",
        )

    seen_markers: set[str] = set()
    leaves: list[CohortNode] = []
    undefined_inputs: list[str] = []
    for sg in subgroups:
        if sg.name in seen_markers:
            raise ValueError(f"пересечение листьев: подгруппа {sg.name} дублируется")
        seen_markers.add(sg.name)
        decl = decls[sg.name]
        leaf_features = frozenset(parent.features | {f"⊂{sg.name}"})
        pop: int | None = None
        if decl.relation == "overlap_known" and decl.overlap_n is not None:
            pop = decl.overlap_n  # известное пересечение — точно
        elif decl.relation == "subset_of" and sg.population is not None:
            pop = sg.population  # sg ⊆ parent → пересечение = sg (точно)
        elif decl.relation == "mutually_exclusive_with" and parent.population is not None and sg.population is not None:
            pop = min(parent.population, sg.population)  # непересекающиеся → точно
        if pop is None:
            undefined_inputs.append(f"population[{sg.name}]")
        leaves.append(CohortNode(name=f"{parent.name} ⊂ {sg.name}", features=leaf_features, population=pop))
    # остаток: родитель без подгрупп — точно, если все подгруппы известны
    rest_pop: int | None = None
    if parent.population is not None and all(leaf.population is not None for leaf in leaves):
        known_pops = [int(leaf.population) for leaf in leaves if leaf.population is not None]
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
        # МП §S4: сумма листьев ≤ родитель. Нарушение = противоречие входных данных.
        inconsistent = True
        leaves_total = None
        undefined_inputs.append(
            f"инвариант: сумма подгрупп {sum(known_leaf_pops)} > родителя {parent.population} — противоречие"
        )
    return AlgebraResult(
        leaves=leaves,
        parent_total=parent.population,
        leaves_total=leaves_total,
        undefined_inputs=undefined_inputs,
        inconsistent=inconsistent,
        mode="exact",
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


def eligible_from_leaves(
    parent: CohortNode, subgroups: list[CohortNode], declarations: list[SubgroupDecl] | None = None
) -> tuple[int | None, str]:
    """F6.5/F3.8: eligible целевой когорты из листьев.

    Возвращает (значение, источник):
    - ('leaves', N)      — точная фактическая сумма листьев (отношения объявлены);
    - ('leaves-upper', N) — верхняя граница = родитель (пересечения неизвестны/противоречие);
    - (None, 'missing')  — численности нет ни у листьев, ни у родителя (не 0!).
    Свойство (hypothesis, тест): union ≤ parent всегда, дубль подгруппы не растит.
    """
    if parent.population is None:
        return None, "missing"
    result = disjoint_leaves(parent, subgroups, declarations)
    if result.defined and result.leaves_total is not None:
        return result.leaves_total, "leaves"
    if result.inconsistent or result.mode == "upper_bound":
        return parent.population, "leaves-upper"  # верхняя граница, не точное значение
    return parent.population, "leaves-upper"
