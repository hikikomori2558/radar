"""Справочник молекул (F6.1): MoleculeIndex — точное совпадение имён интервенций.

data/reference/molecules.csv: name, kind[inn|code|brand|cas|unii|chembl], mol_id
(+ .meta.yml: source, as_of); необязательная колонка targets — гены-мишени через
«;» (символы, например AR;BRCA1) — вход enricher-плагинов (МП §8).
Реальный справочник — TODO_HUMAN (открытые источники
с проверкой лицензий); фикстурный — data/fixtures/reference/molecules.csv.

Правила:
- молекулы идентифицируются по ТОЧНОМУ (NFKC/lower) имени интервенции или
  molecule_code рег-события; справочник только канонизирует синонимы
  (Zexenol → mol-zx1042);
- без записи в справочнике имя само становится стабильной идентичностью
  (m-hash(name)) — записи с одним именем сливаются, разные не путаются;
- regex кодов разработки по заголовку — ТОЛЬКО генератор кандидатов в
  review_queue (stoplist.py); автослияние по заголовку запрещено.
"""

from __future__ import annotations

import csv
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

EMPTY: dict[str, str] = {}


def normalize_name(name: str) -> str:
    """NFKC + lower + схлопывание пробелов/дефисов — каноническая форма имени."""
    cleaned = unicodedata.normalize("NFKC", str(name)).lower()
    cleaned = cleaned.replace("_", " ").replace("-", " ")
    return " ".join(cleaned.split())


@dataclass
class MoleculeIndex:
    """Справочник молекул: точное совпадение имён → mol_id; необязательные мишени-гены."""

    names: dict[str, str]  # нормализованное имя → mol_id
    available: bool  # справочник прочитан (нет файла → все имена сами себе identity)
    targets: dict[str, list[str]] = field(default_factory=dict)  # mol_id → гены-мишени (символы)
    modalities: dict[str, str] = field(default_factory=dict)  # mol_id → модальность (если колонка есть)

    @classmethod
    def load(cls, reference_dir: str | Path) -> MoleculeIndex:
        path = Path(reference_dir) / "molecules.csv"
        if not path.exists():
            return MoleculeIndex(names=EMPTY, available=False)  # «данных нет» — не выдумываем
        names: dict[str, str] = {}
        genes: dict[str, set[str]] = {}
        modalities: dict[str, str] = {}
        with path.open("r", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                name = normalize_name(row.get("name", ""))
                mol = str(row.get("mol_id", "")).strip()
                if not (name and mol):
                    continue
                names[name] = mol
                modality = str(row.get("modality") or "").strip()
                if modality:
                    modalities[mol] = modality
                # колонка targets необязательна: нет колонки/значения → «данных нет», не выдумываем
                genes.setdefault(mol, set()).update(
                    gene
                    for gene in (
                        unicodedata.normalize("NFKC", token).strip().upper()
                        for token in (row.get("targets") or "").split(";")
                    )
                    if gene
                )
        return MoleculeIndex(
            names=names,
            available=True,
            targets={mol: sorted(found) for mol, found in genes.items() if found},
            modalities=modalities,
        )

    def lookup(self, name: str) -> str | None:
        """Канонический mol_id по имени; None = имя не из справочника."""
        return self.names.get(normalize_name(name))

    def targets_of(self, mol_id: str) -> list[str]:
        """Гены-мишени молекулы (символы, верхний регистр, сортировка); [] = в справочнике их нет."""
        return self.targets.get(mol_id, [])

    def modality_of(self, mol_id: str) -> str | None:
        """Модальность из необязательной колонки modality; None — не выдумываем."""
        return self.modalities.get(mol_id)


def mol_identity(name: str, index: MoleculeIndex) -> str:
    """Стабильная идентичность молекулы: справочник → mol_id, иначе hash имени."""
    canonical = index.lookup(name)
    if canonical:
        return canonical
    from radar.provenance.chain import sha256_hex

    return "m-" + sha256_hex(normalize_name(name))[:16]
