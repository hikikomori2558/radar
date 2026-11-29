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


def _text(record: dict) -> str:
    """Текст записи для эмбеддинга — по плоской форме mapped-записи (loader).

    В mapped нет title (§S2 тексты — задача следующего прохода парсеров):
    коды/спонсор/условия/вторичный ID — то, что объективно есть.
    """
    parts = [
        str(record.get("registry_code") or ""),
        str(record.get("secondary_id") or ""),
        str(record.get("sponsor") or ""),
        " ".join(str(c) for c in (record.get("conditions") or [])[:3]),
    ]
    return " | ".join(p for p in parts if p)


def _secondary_ids(record: dict) -> set[str]:
    ids = record.get("secondary_id")
    ids = ids if isinstance(ids, list) else [ids]
    return {str(i) for i in ids if i}


def build_triplets(mapped_a: MappedSnapshot, mapped_b: MappedSnapshot) -> list[Triplet]:
    """Тройки из пары снимков: must-link по вторичным ID (объективный эталон §S2).

    Seed не нужен: перебор детерминирован; hard negatives — другие исследования
    той же молекулы (когда различимы), иначе любые другие — сортировка стабильна.
    """
    b_trials = [(rid, record) for rid, record in sorted(mapped_b.mapped.items()) if record.get("kind") == "trial"]
    a_by_code = {
        str(rec.get("registry_code")): rid
        for rid, rec in sorted(mapped_a.mapped.items())
        if rec.get("kind") == "trial" and rec.get("registry_code")
    }
    triplets: list[Triplet] = []
    for rid_b, record_b in b_trials:
        anchor_text = _text(record_b)
        # positive: запись A, чей registry_code упомянут вторичным ID записи B
        sec_ids = _secondary_ids(record_b)
        positive = next(
            ((a_rid, mapped_a.mapped[a_rid]) for code, a_rid in sorted(a_by_code.items()) if code in sec_ids),
            None,
        )
        if positive is None:
            continue
        a_rid, record_a = positive
        # negative: запись B ДРУГОГО исследования (registry_code ≠ свой и не secondary)
        own_code = str(record_b.get("registry_code") or "")
        negatives = [
            (rid, rec)
            for rid, rec in b_trials
            if rid != rid_b
            and str(rec.get("registry_code") or "") not in sec_ids
            and str(rec.get("registry_code") or "") != own_code
        ]
        if not negatives:
            continue
        # hard negative: запись с общим словом молекулы в тексте, иначе первая
        hard = next(
            ((rid, rec) for rid, rec in negatives if _shares_token(anchor_text, _text(rec))),
            negatives[0],
        )
        triplets.append(
            Triplet(
                anchor_id=rid_b,
                anchor_text=anchor_text,
                positive_id=a_rid,
                positive_text=_text(record_a),
                negative_id=hard[0],
                negative_text=_text(hard[1]),
            )
        )
    return triplets


def _shares_token(a: str, b: str) -> bool:
    tokens_a = {token.lower() for token in a.replace("|", " ").split() if len(token) > 3}
    tokens_b = {token.lower() for token in b.replace("|", " ").split() if len(token) > 3}
    return bool(tokens_a & tokens_b)


def load_pair(from_dir: str | Path, to_dir: str | Path) -> tuple[MappedSnapshot, MappedSnapshot]:
    return load_snapshot_mapped(str(from_dir)), load_snapshot_mapped(str(to_dir))


_ = random  # зарезервировано: перемешивание батчей — в train-скрипте с фиксированным seed
