"""S1 Normalizer (МП §S1): словари соответствий по реестрам, журнал правил.

- Каждое преобразование логируется как (rule_id, input, output) — объяснимость.
- Совмещённые фазы сохраняются (1/2, 2/3), не схлопываются (КС слайд 10); список фаз
  v2 (["PHASE1","PHASE2"]) даёт тот же совмещённый код по правилу набора.
- Незнакомое значение → Field-статус UNKNOWN, не угадывается (П1/П3).
- У словаря есть verified/source_ref: видно, сверен ли он с источником (F8.2).
- Текст нормализуется NFKC (совместимость юникода: полноширинные формы и т.п.).
- Идемпотентность: повторная нормализация не меняет результат.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from contracts.base import FieldStatus
from contracts.enums import PhaseCode, TrialStatus

TABLES_DIR = Path(__file__).parent / "tables"

# Поля, за которыми следит радар (F8.2): для каждого — Field-статус, не «строка unknown».
TRACKED_FIELDS: tuple[str, ...] = (
    "registry_code",
    "title",
    "phase",
    "status",
    "status_reason",
    "sponsor",
    "conditions",
    "eligibility",
    "enrollment",
    "secondary_ids",
    "interventions",
    "allocation",
    "masking",
    "arms_count",
    "primary_endpoints",
    "secondary_endpoints",
    "start_date",
    "primary_completion_date",
    "completion_date",
)


# Поля событий (reg_event/publication): у них нет фазы/когорты — статусы свои.
EVENT_FIELDS: tuple[str, ...] = ("action", "indication", "pathway", "action_date", "molecule_code", "event_id")


@dataclass
class RuleLog:
    """Журнал применённых правил (rule_id, input, output)."""

    entries: list[dict[str, str]] = field(default_factory=list)

    def add(self, rule_id: str, input_value: Any, output_value: Any) -> None:
        self.entries.append({"rule_id": rule_id, "input": str(input_value), "output": str(output_value)})


@dataclass(frozen=True)
class Vocabulary:
    """Словарь источника: {сырое → нормализованное} + проверен ли и по чему."""

    values: dict[str, str]
    verified: bool
    source_ref: str | None


def _vocabulary_from_block(block: Any) -> Vocabulary:
    if isinstance(block, dict) and "values" in block:
        return Vocabulary(
            values={str(k).lower(): str(v) for k, v in dict(block["values"]).items()},
            verified=bool(block.get("verified", False)),
            source_ref=block.get("source_ref"),
        )
    if isinstance(block, dict):
        # старый формат: {сырое: нормализованное} — проверенность неизвестна
        return Vocabulary(
            values={str(k).lower(): str(v) for k, v in block.items()},
            verified=False,
            source_ref=None,
        )
    raise ValueError(f"кривой блок словаря: {block!r}")


def load_vocabularies(name: str, tables_dir: str | Path = TABLES_DIR) -> dict[str, Vocabulary]:
    """Словари по источникам: {source_id: Vocabulary} (F8.2)."""
    path = Path(tables_dir) / f"{name}.yml"
    if not path.exists():
        raise ValueError(f"таблица нормализации не найдена: {path}")
    data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    inner = data.get(name, data)
    return {str(source): _vocabulary_from_block(block) for source, block in dict(inner).items()}


def load_table(name: str, tables_dir: str | Path = TABLES_DIR) -> dict[str, dict[str, str]]:
    """Совместимость: {источник: {сырое: нормализованное}} (без verified/source_ref)."""
    return {source: v.values for source, v in load_vocabularies(name, tables_dir).items()}


def _values_for(tables: dict[str, Any], name: str, source_id: str) -> dict[str, str]:
    """Значения словаря: поддержаны и Vocabulary, и старый формат {raw: value}."""
    block = tables.get(name, {}).get(source_id, {})
    if isinstance(block, Vocabulary):
        return block.values
    if isinstance(block, dict) and "values" in block:
        return {str(k).lower(): str(v) for k, v in dict(block["values"]).items()}
    return {str(k).lower(): str(v) for k, v in dict(block).items()}


def _vocabulary_for(tables: dict[str, Any], name: str, source_id: str) -> Vocabulary | None:
    block = tables.get(name, {}).get(source_id)
    return block if isinstance(block, Vocabulary) else None


def nfkc(value: Any) -> Any:
    """NFKC-нормализация текста (F8.2): строки — да, остальное без изменений."""
    return unicodedata.normalize("NFKC", value) if isinstance(value, str) else value


@dataclass
class NormalizedRecord:
    """Нормализованная запись: значения + Field-статусы и словарные ссылки."""

    record_id: str
    source_id: str
    kind: str
    fields: dict[str, Any]  # нормализованные значения
    field_statuses: dict[str, str]  # поле → FieldStatus.value (known|unknown)
    rule_log: RuleLog
    provenance: dict[str, Any]
    vocabulary_refs: dict[str, str] = field(default_factory=dict)  # поле → source_ref словаря
    vocabulary_unverified: list[str] = field(default_factory=list)  # поля на непроверенном словаре

    @property
    def status_is_unknown(self) -> bool:
        return self.field_statuses.get("status") == FieldStatus.UNKNOWN.value


def _lookup(mapping: dict[str, str], raw: Any) -> str | None:
    """Поиск с учётом регистра и подчёркиваний (v2 enums: RECRUITING, PHASE1, ACTIVE_NOT_RECRUITING)."""
    key = str(raw).strip().lower()
    for candidate in (key, key.replace("_", " "), key.replace(" ", "_")):
        if candidate in mapping:
            return mapping[candidate]
    return None


def _phase_from_set(values: set[str], source_id: str, raw: Any, log: RuleLog) -> tuple[str | None, bool]:
    """Правило списка фаз → совмещённый код (F8.2).

    {phase1} → phase1; {phase1, phase2} → phase1_2; {phase2, phase3} → phase2_3;
    {phase2} → phase2; {phase3} → phase3; {phase4} → phase4; {early_phase1} →
    early_phase1; {na} → na. Любая другая комбинация → UNKNOWN (не угадываем).
    """
    combo = {
        frozenset({"phase1"}): "phase1",
        frozenset({"phase1", "phase2"}): "phase1_2",
        frozenset({"phase2"}): "phase2",
        frozenset({"phase2", "phase3"}): "phase2_3",
        frozenset({"phase3"}): "phase3",
        frozenset({"phase4"}): "phase4",
        frozenset({"early_phase1"}): "early_phase1",
        frozenset({"na"}): "na",
    }
    value = combo.get(frozenset(values))
    if value is None:
        log.add(f"phase.{source_id}.unknown", raw, "UNKNOWN")
        return None, True
    log.add(f"phase.{source_id}.list", raw, value)
    return value, False


def normalize_phase(raw: Any, source_id: str, tables: dict[str, Any], log: RuleLog) -> tuple[str | None, bool]:
    """Фаза → PhaseCode. Совмещённые сохраняются; список фаз v2 → код по набору."""
    if raw is None:
        return None, True
    mapping = _values_for(tables, "phase", source_id)
    if isinstance(raw, list):
        parts: list[str] = []
        for item in raw:
            value = _lookup(mapping, item)
            if value is None:
                log.add(f"phase.{source_id}.unknown", item, "UNKNOWN")
                return None, True
            parts.append(value)
        return _phase_from_set(set(parts), source_id, raw, log)
    value = _lookup(mapping, raw)
    if value is not None:
        try:
            PhaseCode(value)
        except ValueError as e:
            raise ValueError(f"таблица phase для {source_id} содержит некод {value}: {e}") from e
        log.add(f"phase.{source_id}", raw, value)
        return value, False
    log.add(f"phase.{source_id}.unknown", raw, "UNKNOWN")
    return None, True


def normalize_status(raw: str | None, source_id: str, tables: dict[str, Any], log: RuleLog) -> tuple[str | None, bool]:
    """Статус → TrialStatus. Незнакомое → None (UNKNOWN)."""
    if raw is None:
        return None, True
    rule_id = f"status.{source_id}"
    mapping = _values_for(tables, "status", source_id)
    value = _lookup(mapping, raw)
    if value is not None:
        TrialStatus(value)
        log.add(rule_id, raw, value)
        return value, False
    log.add(rule_id + ".unknown", raw, "UNKNOWN")
    return None, True


def normalize_int(raw: Any, field_name: str, log: RuleLog) -> tuple[int | None, bool]:
    """Число → int. Незнакомое/битое → None (UNKNOWN), не 0 (МП §S4: не ноль!)."""
    if raw is None:
        return None, True
    rule_id = f"int.{field_name}"
    if isinstance(raw, bool):
        log.add(rule_id + ".unknown", raw, "UNKNOWN")
        return None, True
    if isinstance(raw, int):
        log.add(rule_id, raw, raw)
        return raw, False
    try:
        value = int(str(raw).strip().replace(" ", "").replace(",", ""))
    except ValueError:
        log.add(rule_id + ".unknown", raw, "UNKNOWN")
        return None, True
    log.add(rule_id, raw, value)
    return value, False


META_KEYS = frozenset({"record_id", "source_id", "kind", "provenance", "mapping_verified", "mapping_source_ref"})


TEXT_FIELDS = ("title", "title_official", "sponsor", "eligibility", "status_reason")


def normalize_record(mapped: dict[str, Any], tables: dict[str, Any] | None = None) -> NormalizedRecord:
    """Нормализация одной промежуточной записи (после mappings).

    Все поля mapping переносятся как есть (F8.2: interventions/даты/конечные точки
    не теряются), тексты проходят NFKC, затем нормализуются фаза/статус/enrollment.
    Для TRACKED_FIELDS выставляется Field-статус; словарные поля несут source_ref.
    """
    t = tables or {
        "phase": load_vocabularies("phase"),
        "status": load_vocabularies("status"),
    }
    log = RuleLog()
    fields: dict[str, Any] = {k: nfkc(v) for k, v in mapped.items() if k not in META_KEYS}
    for name in TEXT_FIELDS:
        if name in fields:
            fields[name] = nfkc(fields[name])
    fields["title_norm"] = _norm_title(mapped.get("title"))
    fields["sponsor_norm"] = _norm_sponsor(mapped.get("sponsor"))
    source_id = mapped.get("source_id", "")
    phase_value, phase_unknown = normalize_phase(mapped.get("phase"), source_id, t, log)
    fields["phase"] = phase_value
    status_value, status_unknown = normalize_status(mapped.get("status"), source_id, t, log)
    fields["status"] = status_value
    enroll_value, enroll_unknown = normalize_int(mapped.get("enrollment"), "enrollment", log)
    fields["enrollment"] = enroll_value
    # число рук: из arm_labels (v2) или arms_count (v1-поле источника)
    if mapped.get("arm_labels") is not None:
        fields["arms_count"] = len(mapped["arm_labels"])

    override_unknown = {"phase": phase_unknown, "status": status_unknown, "enrollment": enroll_unknown}
    tracked = TRACKED_FIELDS if mapped["kind"] == "trial" else EVENT_FIELDS
    statuses: dict[str, str] = {}
    for name in tracked:
        if override_unknown.get(name):
            statuses[name] = FieldStatus.UNKNOWN.value
        else:
            statuses[name] = (
                FieldStatus.UNKNOWN.value if mapped.get(name) in (None, "", []) else FieldStatus.KNOWN.value
            )
    vocabulary_refs: dict[str, str] = {}
    vocabulary_unverified: list[str] = []
    for name in ("phase", "status"):
        vocab = _vocabulary_for(t, name, source_id)
        if vocab is None:
            continue
        if vocab.source_ref:
            vocabulary_refs[name] = vocab.source_ref
        if not vocab.verified:
            vocabulary_unverified.append(name)
    return NormalizedRecord(
        record_id=mapped["record_id"],
        source_id=mapped["source_id"],
        kind=mapped["kind"],
        fields=fields,
        field_statuses=statuses,
        rule_log=log,
        provenance=mapped.get("provenance", {}),
        vocabulary_refs=vocabulary_refs,
        vocabulary_unverified=vocabulary_unverified,
    )


def normalize_all(mapped_records: dict[str, dict[str, Any]]) -> dict[str, NormalizedRecord]:
    return {rid: normalize_record(rec) for rid, rec in sorted(mapped_records.items())}


def _norm_title(title: str | None) -> str | None:
    """Канонизация заголовка: NFKC, lower, схема пробелов, без пунктуации — для сопоставления."""
    if title is None:
        return None
    cleaned = unicodedata.normalize("NFKC", str(title)).lower()
    for ch in ".,;:!?()-—«»\"'/\\":
        cleaned = cleaned.replace(ch, " ")
    return " ".join(cleaned.split())


def load_sponsor_aliases(tables_dir: Path | None = None) -> dict[str, str]:
    """Канонизация имён спонсоров (F6.7): справочник — данные, пополняется человеком."""
    import yaml as _yaml

    directory = tables_dir or TABLES_DIR
    path = Path(directory) / "sponsor_aliases.yml"
    if not path.exists():
        return {}
    data = _yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {str(k).lower(): str(v).lower() for k, v in dict(data.get("aliases", {})).items()}


def load_sponsor_suffixes(tables_dir: Path | None = None) -> list[str]:
    """Юридические суффиксы из таблицы (F6.7): список — конфиг, не код."""
    import yaml as _yaml

    directory = tables_dir or TABLES_DIR
    path = Path(directory) / "sponsor_suffixes.yml"
    if not path.exists():
        raise ValueError(f"таблица суффиксов спонсоров не найдена: {path}")
    data = _yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return [str(suf).lower().rstrip(".") for suf in data.get("suffixes", [])]


def _norm_sponsor(sponsor: str | None, suffixes: list[str] | None = None) -> str | None:
    """NFKC + lower + снятие пунктуации и юридических суффиксов (F6.7).

    «Novartis Pharma AG» и «Novartis» → одна каноническая форма; суффиксы — из
    таблицы sponsor_suffixes.yml (точки снимаются до сравнения).
    """
    if sponsor is None:
        return None
    suffix_list = suffixes if suffixes is not None else load_sponsor_suffixes()
    cleaned = unicodedata.normalize("NFKC", str(sponsor)).lower().replace(",", " ")
    cleaned = cleaned.replace(".", " ")
    words = [w for w in cleaned.split() if w not in suffix_list]
    joined = " ".join(words)
    return load_sponsor_aliases().get(joined, joined)
