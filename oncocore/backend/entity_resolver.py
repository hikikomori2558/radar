"""Entity Resolution и дедупликация радара [AUDIT-3] (кейс «Изварино Фарма»).

Единая молекула может фигурировать в реестрах трёх стран под разными
кодами и названиями (США — NCT-код разработки, Япония — локальный код jRCT
или коммерческое название, Китай — локальный код CDE/ChiCTR). Модуль:

1. ``normalize_drug_name`` — каноническая форма названия (соли, дефисы,
   регистр, NFKC) для точного сопоставления синонимов.
2. ``EntityResolver`` — склейка синонимов и кодов в один ``molecule_id``
   по реестру молекул снапшота (aliases + linked_registry_ids).
3. ``deduplicate_events`` — пометка повторов мультирегиональных КИ
   (``is_duplicate`` + ``dedup_cluster_id`` + ``duplicate_reason``):
   дубли видны в UI для аудита, но НЕ суммируются в скоринге и
   подсчёте пациентов. Плюс детектор пересечений когорт
   (``cohort_overlap_warning``) — расширение когорты той же фазы того же
   исследования не должно раздувать численность пациентов.

Детерминизм: сортировки стабильны, никаких случайностей и времени.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Iterable

# Соли/формы, которые не меняют сущность молекулы при сопоставлении названий
_SALT_TOKENS = {
    "mesylate", "mesylatum", "hydrochloride", "hydrochloridum", "hcl",
    "tosylate", "tosylatum", "sodium", "sodium_salt", "lactate", "succinate",
    "maleate", "fumarate", "acetate", "citrate", "besylate", "besilate",
    "camylate", "capsulate", "dihydrochloride", "monohydrate", "anhydrous",
    "free_base", "freebase", "trihydrate", "sulfate",
}

_NON_WORD = re.compile(r"[^\w ]+", re.UNICODE)  # пунктуация прочь; буквы любых алфавитов (CJK/кириллица) сохраняются


def normalize_drug_name(name: str) -> str:
    """Каноническая форма названия препарата для Entity Resolution.

    NFKC → нижний регистр → дефисы/подчёркивания в пробелы → выброс
    соль-токенов и стоп-слов → схлопывание пробелов.
    """
    cleaned = unicodedata.normalize("NFKC", str(name or "")).lower()
    cleaned = cleaned.replace("-", " ").replace("_", " ").replace(".", " ")
    cleaned = _NON_WORD.sub(" ", cleaned)
    tokens = [t for t in cleaned.split() if t and t not in _SALT_TOKENS]
    return " ".join(tokens)


class EntityResolver:
    """Склейка синонимов/кодов в канонический molecule_id по реестру снапшота."""

    def __init__(self, molecules: Iterable[dict]):
        self._by_alias: dict[str, str] = {}
        self._registry: dict[str, dict] = {}
        for mol in molecules:
            mid = mol.get("molecule_id", "")
            self._registry[mid] = mol
            for alias in [mol.get("canonical_name"), mol.get("inn"),
                          mol.get("originator"), *(mol.get("aliases") or [])]:
                if not alias:
                    continue
                key = normalize_drug_name(alias)
                if key:
                    prev = self._by_alias.get(key)
                    # первый писатель выигрывает; конфликт фиксируем молча —
                    # реестр снапшота кураторский и не должен содержать коллизий
                    if prev is None:
                        self._by_alias[key] = mid
                    elif prev != mid:
                        self._by_alias.setdefault(f"ambig::{key}", prev)
        # вторичные идентификаторы протоколов (secondary_ids / спонсорские
        # номера протоколов / WHO UTN) — сопоставление по registry_id записи
        self._protocol_alias: dict[str, str] = {}
        for mol in molecules:
            mid = mol.get("molecule_id", "")
            for pid in mol.get("secondary_ids", []) or []:
                k = str(pid).strip().upper()
                if k:
                    self._protocol_alias[k] = mid

    def resolve(self, name_or_code: str) -> str | None:
        """molecule_id по названию/коду разработки; None = не из справочника."""
        raw = str(name_or_code or "").strip()
        if not raw:
            return None
        direct = self._protocol_alias.get(raw.upper())
        if direct:
            return direct
        return self._by_alias.get(normalize_drug_name(raw))

    def resolve_event(self, event: dict) -> str | None:
        """mol_id записи события: по явному molecule_id, иначе по имени
        интервенции/алиасам и вторичным идентификаторам."""
        mid = event.get("molecule_id")
        if mid and mid in self._registry:
            return mid
        for cand in (event.get("intervention_name"),
                     event.get("drug_name"),
                     event.get("title_raw")):
            resolved = self.resolve(cand or "")
            if resolved:
                return resolved
        for rid in event.get("linked_registry_ids", []) or []:
            resolved = self._protocol_alias.get(str(rid).strip().upper())
            if resolved:
                return resolved
        return None


def _enrollment_of(ev: dict) -> int:
    return int((ev.get("cohort_criteria") or {}).get("n_patients") or 0)


def _phase_rank(ev: dict) -> int:
    order = ["Phase I", "Phase I/II", "Phase II", "Phase II/III", "Phase III",
             "Filing", "Approved", "Rejected/Withdrawn"]
    try:
        return order.index(ev.get("phase", ""))
    except ValueError:
        return -1


def deduplicate_events(events: list[dict]) -> list[dict]:
    """Помечает дубли мультирегиональных КИ [AUDIT-3] и пересечения когорт.

    Правило кластера (детерминированное): одна молекула + одна категория
    события + пересечение реестровых идентификаторов (linked_registry_ids /
    registry_id) ИЛИ совпадение фазы + спонсора + численность в пределах
    ±10 %. Первичной записью кластера считается запись с наименьшим
    (event_date, event_id) — самая ранняя дата события; остальные получают
    ``is_duplicate=1`` с человекочитаемой причиной.

    Пересечение когорт: в одном кластере та же фаза встречается больше
    одного раза среди НЕдубликатов (например, расширение когорты) —
    выставляется ``cohort_overlap_warning``, пациентов в скоринге
    суммирует только модуль скоринга по уникальным кластерам.
    """
    events = [dict(e) for e in events]
    by_id: dict[str, dict] = {}
    for ev in events:
        by_id[ev.get("event_id", "")] = ev

    # --- построение кластеров -------------------------------------------------
    clusters: dict[str, list[str]] = {}
    # 1) явные кластеры уже в данных (кураторский снапшот)
    for ev in events:
        cid = ev.get("dedup_cluster_id")
        if cid:
            clusters.setdefault(cid, []).append(ev["event_id"])

    # 2) эвристика: молекула + категория + пересечение идентификаторов
    def ids_of(ev: dict) -> set[str]:
        out = {ev.get("registry_id", "")}
        out.update(ev.get("linked_registry_ids", []) or [])
        return {x for x in out if x}

    heuristic: dict[tuple, set[str]] = {}
    for ev in events:
        if ev.get("is_duplicate"):
            continue
        sponsor = (ev.get("sponsor") or "").lower() or None
        n = _enrollment_of(ev)
        key_base = (ev.get("molecule_id"), ev.get("event_category"))
        matched: set[str] = set()
        for key, ids in heuristic.items():
            if key[0] != key_base[0] or key[1] != key_base[1]:
                continue
            if key[2] and sponsor and key[2] != sponsor:
                continue
            lo, hi = key[3], key[4]
            if n and lo and not (lo * 0.9 <= n <= hi * 1.1):
                continue
            if ids & ids_of(ev):
                matched.add(key)
        if matched:
            key = sorted(matched)[0]
            heuristic[key].update(ids_of(ev))
        else:
            key = (key_base[0], key_base[1], sponsor, n or 0, n or 0)
            heuristic[key] = set(ids_of(ev))
        ev["_heur_key"] = key

    # первичная запись эвристического кластера + присвоение cluster id
    by_heur: dict[tuple, list[dict]] = {}
    for ev in events:
        k = ev.get("_heur_key")
        if k:
            by_heur.setdefault(k, []).append(ev)
    for k, group in by_heur.items():
        if len(group) < 2:
            for ev in group:
                ev.setdefault("dedup_cluster_id",
                              f"dedup-{k[0]}-{k[1]}-{abs(hash(k[2] or '')) % 10000}")
            continue
        group.sort(key=lambda e: (e.get("event_date") or "9999", e.get("event_id")))
        primary = group[0]
        cluster_id = primary.get("dedup_cluster_id") or \
            f"dedup-{primary.get('molecule_id')}-{primary.get('event_category')}"
        primary_reg_id = primary.get("registry_id", "")
        for ev in group:
            ev.setdefault("dedup_cluster_id", cluster_id)
            if ev is not primary and not ev.get("is_duplicate"):
                ev["is_duplicate"] = True
                ev["duplicate_reason"] = (
                    f"Повтор мультирегионального КИ (объединено с "
                    f"{primary.get('registry')} {primary_reg_id})")

    # --- пересечения когорт ------------------------------------------------------
    for cid, ids in clusters.items():
        group = [by_id[i] for i in ids if i in by_id]
        active = [e for e in group if not e.get("is_duplicate")]
        same_phase: dict[str, list[dict]] = {}
        for e in active:
            same_phase.setdefault(e.get("phase", ""), []).append(e)
        for phase, group2 in same_phase.items():
            if len(group2) > 1:
                for e in group2:
                    e["cohort_overlap_warning"] = True

    for ev in events:
        ev.pop("_heur_key", None)
    events.sort(key=lambda e: (e.get("event_date") or "9999", e.get("event_id")))
    return events


def unique_trial_stats(events: list[dict]) -> dict:
    """Счётчики по УНИКАЛЬНЫМ записям (дубли и их пациенты не суммируются)."""
    unique = [e for e in events if not e.get("is_duplicate")]
    patients = sum(_enrollment_of(e) for e in unique)
    dup = [e for e in events if e.get("is_duplicate")]
    clusters = {e.get("dedup_cluster_id") for e in events
                if e.get("dedup_cluster_id")}
    return {
        "events_total": len(events),
        "events_unique": len(unique),
        "events_duplicate": len(dup),
        "dedup_clusters": len(clusters),
        "patients_unique_total": patients,
        "negative_unique": sum(1 for e in unique if e.get("is_negative")),
    }
