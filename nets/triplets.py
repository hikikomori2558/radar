"""Сборщик троек для дообучения ER-энкодера (МП §S2, §14; Волна 6).

Эталон — ОБЪЕКТИВНЫЙ: anchor = запись реестра A, positive = запись реестра B
ТОГО ЖЕ исследования (вторичный ID в обеих записях — must-link), negative =
запись B ДРУГОГО исследования (hard negative — та же молекула, другая фаза).
Чистая функция пары снимков → список троек; текст — название+спонсор+условия.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from radar.ingest.loader import MappedSnapshot, load_snapshot_mapped
from radar.provenance.chain import sha256_hex


@dataclass
class Triplet:
    anchor_id: str
    anchor_text: str
    positive_id: str
    positive_text: str
    negative_id: str
    negative_text: str

    @property
    def pair_id(self) -> str:
        return sha256_hex(f"{self.anchor_id}|{self.positive_id}")[:16]


def _field_text(value: object) -> str:
    """Строки/списки/списки-словари mapped-полей → компактный текст."""
    if not value:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, (list, tuple)):
        parts: list[str] = []
        for item in value:
            if isinstance(item, dict):
                parts.append(str(item.get("name") or item.get("label") or ""))
            else:
                parts.append(str(item))
        return " ".join(part for part in parts if part)
    if isinstance(value, dict):
        return str(value.get("name") or value.get("label") or "")
    return str(value)


def _text(record: dict[str, Any]) -> str:
    """Текст записи для эмбеддинга: БЕЗ кодов/вторичных ID (иначе утечка метки).

    Используются только семантические поля: название, спонсор, условия,
    вмешательства, критерии (первые 300 символов).
    """
    parts = [
        _field_text(record.get("title")),
        _field_text(record.get("title_official")),
        _field_text(record.get("sponsor")),
        _field_text(record.get("conditions")),
        _field_text(record.get("interventions")),
    ]
    eligibility = _field_text(record.get("eligibility"))
    if eligibility:
        parts.append(eligibility[:300])
    return " | ".join(part for part in parts if part)


def _secondary_ids(record: dict[str, Any]) -> set[str]:
    """Вторичные ID во всех формах: ctgov `secondary_ids` (list) и jRCT/CDE скаляр."""
    found: set[str] = set()
    plural = record.get("secondary_ids")
    if isinstance(plural, (list, tuple)):
        found.update(str(item).strip() for item in plural if item)
    elif plural:
        found.add(str(plural).strip())
    singular = record.get("secondary_id")
    if isinstance(singular, (list, tuple)):
        found.update(str(item).strip() for item in singular if item)
    elif singular:
        found.add(str(singular).strip())
    return {item for item in found if item}


def _molecule_key(record: dict[str, Any]) -> str:
    """Первый токен вмешательства — замена «той же молекулы» для hard negatives."""
    text = _field_text(record.get("interventions"))
    tokens = [token.strip("(),;.").lower() for token in text.split() if len(token) > 2]
    return tokens[0] if tokens else ""


def build_triplets(mapped_a: MappedSnapshot, mapped_b: MappedSnapshot) -> list[Triplet]:
    """Тройки из пары снимков (или одного и того же — cross-registry внутри среза).

    Positive — запись A, чей registry_code входит в secondary ID записи B.
    Negative — другая запись B; предпочтение — та же молекула, другой trial.
    Перебор детерминирован; O(|B| × |secondary|), без квадратичных сканов.
    """
    b_trials = [(rid, record) for rid, record in sorted(mapped_b.mapped.items()) if record.get("kind") == "trial"]
    a_by_code: dict[str, tuple[str, dict[str, Any]]] = {}
    for rid, record in sorted(mapped_a.mapped.items()):
        code = str(record.get("registry_code") or "")
        if record.get("kind") == "trial" and code:
            a_by_code.setdefault(code, (rid, record))
    by_molecule: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    for rid, record in b_trials:
        by_molecule.setdefault(_molecule_key(record), []).append((rid, record))

    triplets: list[Triplet] = []
    for rid_b, record_b in b_trials:
        sec_ids = _secondary_ids(record_b)
        positive = next((a_by_code[code] for code in sorted(sec_ids) if code in a_by_code), None)
        if positive is None:
            continue
        a_rid, record_a = positive
        own_molecule = _molecule_key(record_b)
        candidates = [
            (rid, record)
            for rid, record in by_molecule.get(own_molecule, [])
            if rid != rid_b and str(record.get("registry_code") or "") not in sec_ids
        ]
        if not candidates:  # молекулы не совпали — берём первые детерминированные чужие
            candidates = [(rid, record) for rid, record in b_trials if rid != rid_b][:20]
        if not candidates:
            continue
        anchor_text = _text(record_b)
        negative = candidates[0]
        triplets.append(
            Triplet(
                anchor_id=rid_b,
                anchor_text=anchor_text,
                positive_id=a_rid,
                positive_text=_text(record_a),
                negative_id=negative[0],
                negative_text=_text(negative[1]),
            )
        )
    return triplets


def load_pair(from_dir: str | Path, to_dir: str | Path) -> tuple[MappedSnapshot, MappedSnapshot]:
    return load_snapshot_mapped(str(from_dir)), load_snapshot_mapped(str(to_dir))


_ = random  # зарезервировано: перемешивание батчей — в train-скрипте с фиксированным seed
