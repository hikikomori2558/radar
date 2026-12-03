"""ЕДИНСТВЕННАЯ точка чтения снапшота знаний OncoCore (ADR-0016/0017).

v1 (плагин ADR-0012) и v2 (MBE: rule_index с match, drug_index_ru,
biomarker_vocab, prevalence). ТОЛЬКО stdlib — файл используется и плагином
oncocore-facts (dependencies=[]), и шагами радара (ADR-0016).
Отсутствие файла — деградация (available=False); сломанный — SnapshotError.
"""

from __future__ import annotations

import copy
import json
import os
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
GENE_RE = re.compile(r"^[A-Z][A-Z0-9-]{1,14}$")
FACT_KEY_RE = re.compile(r"^(target|biomarker|vertical)\.[a-z0-9_]+(\.[a-z0-9_]+)*$")
STATUSES = {"known", "unknown", "unavailable", "conflict"}
EFFECTS = {"sensitivity", "resistance"}
SCHEMA_VERSIONS = ("1.0", "2.0")
KNOWN_SCHEMA_SECTIONS = {
    "1.0": (),
    "2.0": ("rule_index", "drug_index_ru", "biomarker_vocab", "prevalence"),
}

V1_RELPATH = "artifacts/oncocore-snapshot-v1.json"
V2_RELPATH = "artifacts/oncocore-snapshot-v2.json"


class SnapshotError(RuntimeError):
    """Снапшот отсутствует или не прошёл структурный контракт."""


def default_snapshot_path() -> Path | None:
    """Явный env-путь → v2 → v1 → None (никогда не ищем по текущему каталогу)."""
    env = os.environ.get("ONCOCORE_SNAPSHOT_PATH")
    if env:
        return Path(env)
    root = _state_root()
    for rel in (V2_RELPATH, V1_RELPATH):
        candidate = root / rel
        if candidate.exists():
            return candidate
    return None


def _state_root() -> Path:
    """Корень состояния (RADAR_HOME/data) без импорта radar.paths (stdlib-режим)."""
    env = os.environ.get("RADAR_HOME")
    if env:
        root = Path(env).resolve()
        if (root / "radar").is_dir() or (root / "pyproject.toml").exists():
            return root / "data"
        raise SnapshotError(f"RADAR_HOME указывает не на корень проекта: {root}")
    return Path(__file__).resolve().parents[2] / "data"


def oncocore_snapshot_digest() -> str:
    """sha256 v2-снапшота или 'missing' (класс входов oncocore_snapshot)."""
    path = _state_root() / V2_RELPATH
    if not path.exists():
        return "missing"
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()


def knowledge_digest_both() -> str:
    """Хэш ПАРЫ (v1+v2) — ключ кэша enrich: смена любого инвалидирует."""
    import hashlib

    digest = hashlib.sha256()
    for rel in (V1_RELPATH, V2_RELPATH):
        path = _state_root() / rel
        if path.exists():
            digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def _parse_date(value: str, where: str) -> date:
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise SnapshotError(f"{where}: некорректная дата {value!r}") from exc


def _check_provenance(prov: dict[str, Any], where: str, snapshot_id: str) -> None:
    for req in ("source_id", "record_locator", "ingest_date", "raw_sha256", "snapshot_id"):
        if not prov.get(req):
            raise SnapshotError(f"{where}: provenance.{req} отсутствует")
    if not SHA256_RE.match(prov["raw_sha256"]):
        raise SnapshotError(f"{where}: raw_sha256 не hex-sha256")
    if prov["snapshot_id"] != snapshot_id:
        raise SnapshotError(f"{where}: provenance.snapshot_id != конверта")
    ingest = _parse_date(prov["ingest_date"], where)
    if prov.get("publication_date"):
        publication = _parse_date(prov["publication_date"], where)
        if publication > ingest:
            raise SnapshotError(f"{where}: publication_date > ingest_date (ADR-0005)")
        if prov.get("event_date"):
            event = _parse_date(prov["event_date"], where)
            if event > publication:
                raise SnapshotError(f"{where}: event_date > publication_date")
    elif prov.get("event_date"):
        event = _parse_date(prov["event_date"], where)
        if event > ingest:
            raise SnapshotError(f"{where}: event_date > ingest_date")


def _check_rule(rule: dict[str, Any], where: str) -> None:
    if not rule.get("rule_id"):
        raise SnapshotError(f"{where}: rule_id отсутствует")
    if rule.get("effect") not in EFFECTS:
        raise SnapshotError(f"{where}: effect {rule.get('effect')!r} вне словаря")


def _validate_envelope(snap: dict[str, Any]) -> str:
    """Конверт: версия/хэш/ключи/время/инструмент → schema_version."""
    schema_version = snap.get("schema_version")
    if schema_version not in SCHEMA_VERSIONS:
        raise SnapshotError(f"schema_version {schema_version!r} вне поддерживаемых {SCHEMA_VERSIONS}")
    snapshot_id = snap.get("snapshot_id", "")
    if not SHA256_RE.match(snapshot_id):
        raise SnapshotError("конверт: snapshot_id не hex-sha256")
    for req in ("generated_at", "tool", "input_hashes", "licenses", "targets", "resistance_rules", "counts"):
        if req not in snap:
            raise SnapshotError(f"конверт: отсутствует '{req}'")
    try:
        datetime.fromisoformat(snap["generated_at"])
    except (TypeError, ValueError) as exc:
        raise SnapshotError("generated_at не ISO date-time") from exc
    if snap["tool"].get("name") != "oncocore":
        raise SnapshotError("tool.name != 'oncocore'")
    return str(schema_version)


def _validate_targets(snap: dict[str, Any], strict_provenance: bool) -> None:
    """Факты мишеней: символы, ключи, статусы, провенанс."""
    snapshot_id = snap["snapshot_id"]
    for gene, record in snap.get("targets", {}).items():
        if not GENE_RE.match(gene):
            raise SnapshotError(f"targets/{gene}: символ не HGNC-подобный")
        if not record.get("facts"):
            raise SnapshotError(f"targets/{gene}: пустой facts")
        for fact in record["facts"]:
            where = f"targets/{gene}/{fact.get('key')}"
            if not FACT_KEY_RE.match(fact.get("key", "")):
                raise SnapshotError(f"{where}: ключ вне таксономии")
            if fact.get("status") not in STATUSES:
                raise SnapshotError(f"{where}: статус {fact.get('status')!r} вне словаря")
            if fact["status"] in ("unavailable", "unknown") and fact.get("value") is not None:
                raise SnapshotError(f"{where}: недоступный факт несёт value")
            provs = fact.get("provenance") or []
            if not provs and strict_provenance:
                raise SnapshotError(f"{where}: факт без provenance (запрещено, C8)")
            for prov in provs:
                _check_provenance(prov, where, snapshot_id)


def _validate_prevalence(snap: dict[str, Any]) -> None:
    for entry in snap.get("prevalence", []):
        if not isinstance(entry, dict) or entry.get("status") not in ("known", "unknown"):
            raise SnapshotError("prevalence: запись без status known|unknown")
        if entry.get("status") == "known":
            if not (entry.get("source") or {}).get("citation"):
                raise SnapshotError("prevalence: known без source.citation (C13)")
            low, high = entry.get("value_low"), entry.get("value_high")
            if low is None or high is None or not (0 <= float(low) <= float(high) <= 100):
                raise SnapshotError("prevalence: known без валидного value_low<=value_high")


def _validate_v2(snap: dict[str, Any]) -> None:
    """v2-секции: rule_index (с source_doc/gene_set), drug_index_ru, vocab/prevalence."""
    for section in KNOWN_SCHEMA_SECTIONS["2.0"]:
        if section not in snap:
            raise SnapshotError(f"v2 конверт: отсутствует '{section}'")
    for rule in snap.get("rule_index", []):
        _check_rule(rule, "rule_index")
        if not rule.get("source_doc"):
            raise SnapshotError(f"rule_index/{rule.get('rule_id')}: правило без source_doc")
        if not isinstance(rule.get("gene_set"), list):
            raise SnapshotError(f"rule_index/{rule.get('rule_id')}: gene_set не список")
    for rule_id, drugs in snap.get("drug_index_ru", {}).items():
        if not rule_id or not isinstance(drugs, dict):
            raise SnapshotError(f"drug_index_ru/{rule_id}: битая запись")
    if not isinstance(snap.get("biomarker_vocab"), dict) or not isinstance(snap.get("prevalence"), list):
        raise SnapshotError("v2: biomarker_vocab/prevalence битые")
    _validate_prevalence(snap)


def load_snapshot(path: Path | None = None, strict_provenance: bool = True) -> dict[str, Any]:
    """Загрузить/провалидировать снапшот (v1 ИЛИ v2); strict=False — плагин (C8 мягко)."""
    resolved = path or default_snapshot_path()
    if resolved is None or not resolved.exists():
        raise SnapshotError(f"снапшот не найден ({resolved}) — rule-only деградация")
    try:
        snap: dict[str, Any] = json.loads(resolved.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SnapshotError(f"снапшот {resolved} — битый JSON: {exc}") from exc

    schema_version = _validate_envelope(snap)
    _validate_targets(snap, strict_provenance)
    for rule in snap.get("resistance_rules", []):
        _check_rule(rule, "resistance_rules")
    if schema_version == "2.0":
        _validate_v2(snap)
    return snap


@dataclass
class SnapshotIndex:
    """Индекс снапшота: правила по (опухоль, ген)/МНН/биомаркер-токену."""

    available: bool = False
    schema_version: str | None = None
    snapshot_id: str | None = None
    source_version: str | None = None
    generated_at: str | None = None
    rules: dict[str, dict[str, Any]] = field(default_factory=dict)  # rule_id → нормализованное правило
    by_cancer_gene: dict[tuple[str, str], list[str]] = field(default_factory=dict)  # (OncoTree, GENE) → rule_id
    by_drug: dict[str, list[str]] = field(default_factory=dict)  # МНН lower → rule_id
    by_token: dict[str, list[str]] = field(default_factory=dict)  # биомаркер-токен → rule_id
    vocab: dict[str, Any] = field(default_factory=dict)
    prevalence: list[dict[str, Any]] = field(default_factory=list)
    targets: dict[str, Any] = field(default_factory=dict)  # M1: факты мишеней из targets
    licenses: dict[str, Any] = field(default_factory=dict)
    error: str | None = None


def load_index(path: Path | None = None) -> SnapshotIndex:
    """Индекс снапшота; отсутствие/сломанный файл — деградация (available=False)."""
    try:
        snap = load_snapshot(path)
    except SnapshotError as exc:
        return SnapshotIndex(available=False, error=str(exc))
    index = SnapshotIndex(
        available=True,
        schema_version=snap["schema_version"],
        snapshot_id=snap.get("snapshot_id"),
        source_version=snap.get("tool", {}).get("kb_version"),
        generated_at=snap.get("generated_at"),
        licenses=snap.get("licenses", {}),
        targets=dict(snap.get("targets") or {}),
    )
    icd10_to_oncotree: dict[str, str] = {}
    for rule in snap.get("rule_index", []):
        index.rules[rule["rule_id"]] = rule
        cancer_type = rule.get("cancer_type")
        if rule.get("icd10"):
            for code in str(rule["icd10"]).split(","):
                icd10_to_oncotree[code.strip()] = cancer_type or ""
        for gene in rule.get("gene_set") or []:
            index.by_cancer_gene.setdefault((cancer_type or "", gene), []).append(rule["rule_id"])
        for token in _rule_tokens(rule):
            index.by_token.setdefault(token, []).append(rule["rule_id"])
        for drug in rule.get("drugs_ru") or []:
            index.by_drug.setdefault(str(drug).strip().lower(), []).append(rule["rule_id"])
    index.vocab = {
        **(snap.get("biomarker_vocab") or {}),
        "icd10_to_oncotree": icd10_to_oncotree,
    }
    index.prevalence = list(snap.get("prevalence") or [])
    return index


_TOKEN_MAP = {"msi_status": "msi_h", "hrd_status": "hrr", "tmb_status": "tmb_h"}


def _rule_tokens(rule: dict[str, Any]) -> list[str]:
    """Биомаркер-токены правила: флаги (msi_status/hrd_status/tmb_status) → canonical.

    Рекурсивно: flag_or/any-ветви тоже содержат флаги (AG-HRD: hrd_status).
    """
    found: set[str] = set()

    def walk(node: dict[str, Any]) -> None:
        flag_value = str(node.get("flag") or "").lower()
        if flag_value in _TOKEN_MAP:
            found.add(_TOKEN_MAP[flag_value])
        for branch in node.get("any") or []:
            if isinstance(branch, dict):
                walk(branch)

    match = rule.get("match") or {}
    if isinstance(match, dict):
        walk(match)
    return sorted(found)


def rules_for(index: SnapshotIndex, cancer_type: str | None, genes: list[str]) -> list[dict[str, Any]]:
    """Правила программы: (cancer_type, ген) + agnostic; копии; None-опухоль не угадывается."""
    out: dict[str, dict[str, Any]] = {}
    for gene in genes:
        for rule_id in index.by_cancer_gene.get((cancer_type or "", gene), []):
            out[rule_id] = copy.deepcopy(index.rules[rule_id])
        for rule_id in index.by_cancer_gene.get(("", gene), []):  # agnostic: genes
            out[rule_id] = copy.deepcopy(index.rules[rule_id])
    return sorted(out.values(), key=lambda r: r["rule_id"])
