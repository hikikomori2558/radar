"""Справочник молекул (F6.1): MoleculeIndex — точное совпадение имён интервенций.

data/reference/molecules.csv: name, kind[inn|code|brand|cas|unii|chembl], mol_id
(+ .meta.yml: source, as_of). Реальный справочник — TODO_HUMAN (открытые источники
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
from dataclasses import dataclass
from pathlib import Path

EMPTY: dict[str, str] = {}


def normalize_name(name: str) -> str:
    """NFKC + lower + схлопывание пробелов/дефисов — каноническая форма имени."""
    cleaned = unicodedata.normalize("NFKC", str(name)).lower()
    cleaned = cleaned.replace("_", " ").replace("-", " ")
    return " ".join(cleaned.split())


@dataclass
class MoleculeIndex:
    """Справочник имён молекул: точное совпадение → канонический mol_id."""

    names: dict[str, str]  # нормализованное имя → mol_id
    available: bool  # справочник прочитан (нет файла → все имена сами себе identity)

    @classmethod
    def load(cls, reference_dir: str | Path) -> MoleculeIndex:
        path = Path(reference_dir) / "molecules.csv"
        if not path.exists():
            return MoleculeIndex(names=EMPTY, available=False)  # «данных нет» — не выдумываем
        names: dict[str, str] = {}
        with path.open("r", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                name = normalize_name(row.get("name", ""))
                mol = str(row.get("mol_id", "")).strip()
                if name and mol:
                    names[name] = mol
        return MoleculeIndex(names=names, available=True)

    def lookup(self, name: str) -> str | None:
        """Канонический mol_id по имени; None = имя не из справочника."""
        return self.names.get(normalize_name(name))


def mol_identity(name: str, index: MoleculeIndex) -> str:
    """Стабильная идентичность молекулы: справочник → mol_id, иначе hash имени."""
    canonical = index.lookup(name)
    if canonical:
        return canonical
    from radar.provenance.chain import sha256_hex

    return "m-" + sha256_hex(normalize_name(name))[:16]
