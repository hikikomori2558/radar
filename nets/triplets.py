"""Сборщик троек для дообучения ER-энкодера (МП §S2, §14; Волна 6).

Эталон — ОБЪЕКТИВНЫЙ: anchor = запись реестра A, positive = запись реестра B
ТОГО ЖЕ исследования (вторичный ID в обеих записях — must-link), negative =
запись B ДРУГОГО исследования (hard negative — та же молекула, другая фаза).
Чистая функция пары снимков → список троек; текст — название+спонсор+условия.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from radar.ingest.loader import MappedSnapshot, load_snapshot_mapped
from radar.provenance.chain import sha256_hex

from nets.text import field_text, record_text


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


CONDITION_STOP = frozenset(
    {"cancer", "carcinoma", "patients", "study", "disease", "advanced", "solid", "tumors", "tumour", "phase"}
)
MOLECULE_STOP = frozenset(
    {
        "the",
        "this",
        "that",
        "with",
        "without",
        "from",
        "study",
        "trial",
        "phase",
        "patients",
        "patient",
        "open",
        "label",
        "multicenter",
        "multicentre",
        "randomized",
        "randomised",
        "double",
        "blind",
        "placebo",
        "controlled",
        "safety",
        "efficacy",
        "dose",
        "oral",
        "human",
        "recombinant",
        "versus",
        "compared",
        "evaluate",
        "evaluation",
        "single",
        "multiple",
        "ascending",
        "advanced",
        "metastatic",
        "cancer",
        "carcinoma",
        "solid",
        "tumors",
        "tumour",
        "disease",
        "researchers",
        "think",
        "better",
        "treat",
        "treatment",
        "therapy",
        "combination",
        "plus",
        "using",
        "after",
        "before",
        "first",
    }
)
CODE_RE = re.compile(r"\b[A-Z]{2,6}-?\d{2,6}[A-Z]?\b")
EUCTR_BASE_RE = re.compile(r"^EUCTR(\d{4}-\d{6}-\d{2})-", re.IGNORECASE)


def _molecule_key(record: dict[str, Any]) -> str:
    """Код/имя препарата из вмешательств (BN83495, pembrolizumab) — hard negatives."""
    text = field_text(record.get("interventions"))
    codes = CODE_RE.findall(text)
    if codes:
        return codes[0].lower()
    words = [word.lower() for word in re.findall(r"[A-Za-z][A-Za-z-]{4,}", text)]
    for word in words:
        if word not in MOLECULE_STOP:
            return word
    return ""


def _condition_tokens(record: dict[str, Any]) -> set[str]:
    """Значимые токены условий: негатив из той же болезни, но другого исследования."""
    text = field_text(record.get("conditions")).lower()
    return {
        token.strip("(),;.") for token in text.split() if len(token) > 4 and token.strip("(),;.") not in CONDITION_STOP
    }


def _components(mapped_a: MappedSnapshot, mapped_b: MappedSnapshot) -> dict[str, str]:
    """Компоненты must-link по вторичным ID (A+B): одна страна/реестр = одно исследование."""
    merged = {**mapped_a.mapped, **mapped_b.mapped}
    by_code = {
        str(record.get("registry_code")): rid
        for rid, record in sorted(merged.items())
        if record.get("kind") == "trial" and record.get("registry_code")
    }
    parent: dict[str, str] = {}

    def find(node: str) -> str:
        parent.setdefault(node, node)
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    bases: dict[str, str] = {}
    for rid, record in sorted(merged.items()):
        if record.get("kind") != "trial":
            continue
        code = str(record.get("registry_code") or "")
        base = EUCTR_BASE_RE.match(code)
        if base:  # страны одного EUCTR-исследования = один trial даже без NCT
            root = bases.setdefault(base.group(1).lower(), rid)
            left, right = find(rid), find(root)
            if left != right:
                parent[right] = left
        for sec in _secondary_ids(record):
            if sec in by_code:
                left, right = find(rid), find(by_code[sec])
                if left != right:
                    parent[right] = left
    return {rid: find(rid) for rid in parent}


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
    components = _components(mapped_a, mapped_b)
    by_condition: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    by_molecule: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    for rid, record in b_trials:
        molecule = _molecule_key(record)
        if molecule:
            by_molecule.setdefault(molecule, []).append((rid, record))
        for token in _condition_tokens(record):
            by_condition.setdefault(token, []).append((rid, record))
    triplets: list[Triplet] = []
    for rid_b, record_b in b_trials:
        sec_ids = _secondary_ids(record_b)
        positive = next((a_by_code[code] for code in sorted(sec_ids) if code in a_by_code), None)
        if positive is None:
            continue
        a_rid, record_a = positive
        anchor_root = components.get(rid_b, rid_b)
        own_molecule = _molecule_key(record_b)
        own_conditions = _condition_tokens(record_b)
        # негатив — ДРУГОЕ исследование (не та же страна/реестр) и, по возможности,
        # та же молекула/болезнь; выбор детерминированно-разнообразный
        same_molecule = (
            [(rid, record) for rid, record in by_molecule.get(own_molecule, []) if rid != rid_b] if own_molecule else []
        )
        condition_candidates: dict[str, tuple[str, dict[str, Any]]] = {}
        for token in own_conditions:
            for rid, record in by_condition.get(token, []):
                condition_candidates.setdefault(rid, (rid, record))
        pool_candidates = same_molecule or list(condition_candidates.values()) or b_trials[:200]
        pool = [
            (rid, record) for rid, record in pool_candidates if rid != rid_b and components.get(rid, rid) != anchor_root
        ]
        if not pool:  # все кандидаты того же исследования — берём детерминированный запас
            pool = [
                (rid, record)
                for rid, record in b_trials[:200]
                if rid != rid_b and components.get(rid, rid) != anchor_root
            ]
        if not pool:
            continue
        negative = min(pool, key=lambda item: sha256_hex(f"{rid_b}|{item[0]}"))
        anchor_text = record_text(record_b)
        triplets.append(
            Triplet(
                anchor_id=rid_b,
                anchor_text=anchor_text,
                positive_id=a_rid,
                positive_text=record_text(record_a),
                negative_id=negative[0],
                negative_text=record_text(negative[1]),
            )
        )
    return triplets


def load_pair(from_dir: str | Path, to_dir: str | Path) -> tuple[MappedSnapshot, MappedSnapshot]:
    return load_snapshot_mapped(str(from_dir)), load_snapshot_mapped(str(to_dir))


_ = random  # зарезервировано: перемешивание батчей — в train-скрипте с фиксированным seed
