"""Загрузчик и структурный валидатор снапшота знаний OncoCore (schema v1).

Без сети, без внешних зависимостей. Строгая проверка конверта и фактов —
по духу LOCKED_DECISIONS LD-12 (артефакты в data/artifacts/) и ADR-0005
(хронология дат провенанса). Сломанный снапшот -> SnapshotError, плагин
деградирует до UNAVAILABLE (правило МП §8), пайплайн радара не валится.
"""
from __future__ import annotations

import json
import os
import re
from datetime import date, datetime
from pathlib import Path

_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_FACT_KEY = re.compile(r"^(target|biomarker|vertical)\.[a-z0-9_]+(\.[a-z0-9_]+)*$")
_GENE = re.compile(r"^[A-Z][A-Z0-9-]{1,14}$")
_STATUSES = {"known", "unknown", "unavailable", "conflict"}
_DEFAULT_PATHS = (
    "data/artifacts/oncocore-snapshot-v1.json",       # LD-12: артефакты здесь
    "oncocore/data/oncocore-snapshot-v1.json",        # dev-режим воркбенча
)


class SnapshotError(RuntimeError):
    """Снапшот отсутствует или не прошёл структурный контракт v1."""


def default_snapshot_path() -> Path | None:
    env = os.environ.get("ONCOCORE_SNAPSHOT_PATH")
    if env:
        return Path(env)
    for p in map(Path, _DEFAULT_PATHS):
        if p.exists():
            return p
    return None


def _parse_date(v: str, where: str) -> date:
    try:
        return date.fromisoformat(v)
    except (TypeError, ValueError) as exc:
        raise SnapshotError(f"{where}: некорректная дата {v!r}") from exc


def _check_provenance(p: dict, where: str, snapshot_id: str) -> None:
    for req in ("source_id", "record_locator", "ingest_date", "raw_sha256",
                "snapshot_id"):
        if not p.get(req):
            raise SnapshotError(f"{where}: provenance.{req} отсутствует")
    if not _SHA256.match(p["raw_sha256"]):
        raise SnapshotError(f"{where}: raw_sha256 не hex-sha256")
    if p["snapshot_id"] != snapshot_id:
        raise SnapshotError(f"{where}: provenance.snapshot_id != конверта")
    ingest = _parse_date(p["ingest_date"], where)
    if p.get("publication_date"):
        pub = _parse_date(p["publication_date"], where)
        if pub > ingest:
            raise SnapshotError(f"{where}: publication_date > ingest_date (ADR-0005)")
    if p.get("event_date"):
        ev = _parse_date(p["event_date"], where)
        if p.get("publication_date") and ev > _parse_date(p["publication_date"], where):
            raise SnapshotError(f"{where}: event_date > publication_date")
        if ev > ingest:
            raise SnapshotError(f"{where}: event_date > ingest_date")


def load_snapshot(path: Path | None = None,
                  strict_provenance: bool = True) -> dict:
    """Загрузить и провалидировать снапшот. Бросает SnapshotError.

    strict_provenance=True (эмиттеры/CI) — факт без provenance валит загрузку;
    False (плагин) — такие факты допускаются в загрузку, а на выдаче их
    отбрасывает сам плагин (канарейка C8, диагностика в `.dropped`)."""

    p = path or default_snapshot_path()
    if p is None or not p.exists():
        raise SnapshotError(
            f"снапшот не найден ({p or _DEFAULT_PATHS[0]}) — rule-only деградация")
    try:
        snap = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SnapshotError(f"снапшот {p} — битый JSON: {exc}") from exc

    if snap.get("schema_version") != "1.0":
        raise SnapshotError(f"schema_version != '1.0' ({snap.get('schema_version')!r})")
    sid = snap.get("snapshot_id", "")
    if not _SHA256.match(sid):
        raise SnapshotError("конверт: snapshot_id не hex-sha256")
    for req in ("generated_at", "tool", "input_hashes", "licenses", "targets",
                "resistance_rules", "counts"):
        if req not in snap:
            raise SnapshotError(f"конверт: отсутствует '{req}'")
    try:
        datetime.fromisoformat(snap["generated_at"])
    except (TypeError, ValueError) as exc:
        raise SnapshotError("generated_at не ISO date-time") from exc
    if snap["tool"].get("name") != "oncocore":
        raise SnapshotError("tool.name != 'oncocore'")

    for gene, rec in snap.get("targets", {}).items():
        if not _GENE.match(gene):
            raise SnapshotError(f"targets/{gene}: символ не HGNC-подобный")
        if not rec.get("facts"):
            raise SnapshotError(f"targets/{gene}: пустой facts")
        for f in rec["facts"]:
            where = f"targets/{gene}/{f.get('key')}"
            if not _FACT_KEY.match(f.get("key", "")):
                raise SnapshotError(f"{where}: ключ вне таксономии v1")
            if f.get("status") not in _STATUSES:
                raise SnapshotError(f"{where}: статус {f.get('status')!r} вне словаря")
            if f["status"] in ("unavailable", "unknown") and f.get("value") is not None:
                raise SnapshotError(f"{where}: недоступный факт несёт value")
            provs = f.get("provenance") or []
            if not provs and strict_provenance:
                raise SnapshotError(f"{where}: факт без provenance (запрещено, C8)")
            for pr in provs:
                _check_provenance(pr, where, sid)

    for rule in snap.get("resistance_rules", []):
        if not rule.get("rule_id") or rule.get("effect") not in ("sensitivity",
                                                                 "resistance"):
            raise SnapshotError(f"resistance_rules: битая запись {rule.get('rule_id')!r}")
    return snap
