"""M7: новизна механизма в выпуске — новая мишень и новый класс для РФ-практики.

Сравнение идёт между срезом A (портфель мишеней всех молекул) и механизмом
программ среза B. Ничего не додумываем: нет гена/правил — нет флага.
"""

from __future__ import annotations

from typing import Any


def portfolio_targets(normalize_side: dict[str, Any], molecule_index: Any) -> set[str]:
    """Все гены-мишени молекул среза A (справочник molecules.csv + интервенции)."""
    targets: set[str] = set()
    for record in normalize_side.values():
        fields = (record or {}).get("fields") or {}
        for item in fields.get("interventions") or []:
            name = str(item.get("name") or "") if isinstance(item, dict) else str(item)
            mol_id = molecule_index.lookup(name) if name else None
            if mol_id:
                targets.update(molecule_index.targets_of(mol_id))
    return targets


def program_novelty(mechanism_programs: dict[str, Any], portfolio: set[str]) -> dict[str, Any]:
    """M7: new_targets = гены B, которых не было в портфеле A; new_class — нет правил КР.

    new_class означает: мишень известна, но ни одного правила КР для этой
    нозологии/мишени нет — класс препарата отсутствует в РФ-практике.
    """
    programs: dict[str, dict[str, Any]] = {}
    new_target_programs: list[str] = []
    new_class_programs: list[str] = []
    for program, entry in sorted(mechanism_programs.items()):
        genes = sorted({str(gene) for gene in (entry.get("genes") or []) if gene})
        new_targets = sorted(set(genes) - portfolio) if genes else []
        status = str(entry.get("status") or "")
        new_class = status == "no_rules" and bool(genes)
        if not new_targets and not new_class:
            continue
        programs[program] = {
            "new_targets": new_targets,
            "new_class": new_class,
            "status": status,
            "genes": genes,
            "reason": (
                "мишень известна, но правила КР для нозологии/мишени отсутствуют"
                if new_class
                else "мишень впервые встречается в портфеле реестра"
            ),
        }
        if new_targets:
            new_target_programs.append(program)
        if new_class:
            new_class_programs.append(program)
    return {
        "portfolio_targets": sorted(portfolio),
        "programs": programs,
        "new_target_programs": new_target_programs,
        "new_class_programs": new_class_programs,
    }
