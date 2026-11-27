"""S1 Normalizer (МП §S1): таблицы соответствий по реестрам, журнал правил.

- Каждое преобразование логируется как (rule_id, input, output) — объяснимость.
- Совмещённые фазы сохраняются (1/2, 2/3), не схлопываются (КС слайд 10).
- Незнакомое значение → Field-статус UNKNOWN, не угадывается (П1/П3).
- Идемпотентность: повторная нормализация не меняет результат.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from contracts.enums import PhaseCode, TrialStatus

TABLES_DIR = Path(__file__).parent / "tables"


@dataclass
class RuleLog:
    """Журнал применённых правил (rule_id, input, output)."""

    entries: list[dict[str, str]] = field(default_factory=list)

    def add(self, rule_id: str, input_value: Any, output_value: Any) -> None:
        self.entries.append({"rule_id": rule_id, "input": str(input_value), "output": str(output_value)})


def load_table(name: str, tables_dir: str | Path = TABLES_DIR) -> dict[str, Any]:
    """Таблица по имени: возвращает {источник: {сырое: нормализованное}} (без верхнего ключа)."""
    path = Path(tables_dir) / f"{name}.yml"
    if not path.exists():
        raise ValueError(f"таблица нормализации не найдена: {path}")
    data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if name in data:
        inner = data[name]
        if isinstance(inner, dict):
            return inner
    return data


@dataclass
class NormalizedRecord:
    """Нормализованная запись: значения + статусы «не знаю»."""

    record_id: str
    source_id: str
    kind: str
    fields: dict[str, Any]  # нормализованные значения
    unknown_fields: list[str]  # поля, значение которых не распознано → UNKNOWN
    rule_log: RuleLog
    provenance: dict[str, Any]

    @property
    def status_is_unknown(self) -> bool:
        return "status" in self.unknown_fields


def normalize_phase(raw: str | None, source_id: str, tables: dict[str, Any], log: RuleLog) -> tuple[str | None, bool]:
    """Фаза → PhaseCode. Совмещённые сохраняются. Незнакомое → None (UNKNOWN)."""
    if raw is None:
        return None, True
    rule_id = f"phase.{source_id}"
    key = str(raw).strip().lower()
    mapping: dict[str, str] = tables.get("phase", {}).get(source_id, {})
    if key in mapping:
        value = mapping[key]
        try:
            PhaseCode(value)
        except ValueError as e:
            raise ValueError(f"таблица phase для {source_id} содержит некод {value}: {e}") from e
        log.add(rule_id, raw, value)
        return value, False
    log.add(rule_id + ".unknown", raw, "UNKNOWN")
    return None, True


def normalize_status(raw: str | None, source_id: str, tables: dict[str, Any], log: RuleLog) -> tuple[str | None, bool]:
    """Статус → TrialStatus. Незнакомое → None (UNKNOWN)."""
    if raw is None:
        return None, True
    rule_id = f"status.{source_id}"
    key = str(raw).strip().lower()
    mapping: dict[str, str] = tables.get("status", {}).get(source_id, {})
    if key in mapping:
        value = mapping[key]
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


def normalize_record(mapped: dict[str, Any], tables: dict[str, Any] | None = None) -> NormalizedRecord:
    """Нормализация одной промежуточной записи (после mappings)."""
    t = tables or {"phase": load_table("phase"), "status": load_table("status")}
    log = RuleLog()
    unknown: list[str] = []
    fields: dict[str, Any] = {
        "registry_code": mapped.get("registry_code"),
        "title": mapped.get("title"),
        "sponsor": mapped.get("sponsor"),
        "conditions": mapped.get("conditions"),
        "eligibility": mapped.get("eligibility"),
        "secondary_id": mapped.get("secondary_id"),
        "results_posted": mapped.get("results_posted"),
        "title_norm": _norm_title(mapped.get("title")),
        "sponsor_norm": _norm_sponsor(mapped.get("sponsor")),
    }
    phase_value, phase_unknown = normalize_phase(mapped.get("phase"), mapped.get("source_id", ""), t, log)
    fields["phase"] = phase_value
    if phase_unknown:
        unknown.append("phase")
    status_value, status_unknown = normalize_status(mapped.get("status"), mapped.get("source_id", ""), t, log)
    fields["status"] = status_value
    if status_unknown:
        unknown.append("status")
    enroll_value, enroll_unknown = normalize_int(mapped.get("enrollment"), "enrollment", log)
    fields["enrollment"] = enroll_value
    if enroll_unknown:
        unknown.append("enrollment")
    # reg_event поля проходят как есть (нормализация реестров событий — при подключении парсеров)
    for extra in ("action", "indication", "pathway", "action_date", "molecule_code", "event_id"):
        if mapped.get(extra) is not None:
            fields[extra] = mapped[extra]
    return NormalizedRecord(
        record_id=mapped["record_id"],
        source_id=mapped["source_id"],
        kind=mapped["kind"],
        fields=fields,
        unknown_fields=unknown,
        rule_log=log,
        provenance=mapped.get("provenance", {}),
    )


def normalize_all(mapped_records: dict[str, dict[str, Any]]) -> dict[str, NormalizedRecord]:
    return {rid: normalize_record(rec) for rid, rec in sorted(mapped_records.items())}


def _norm_title(title: str | None) -> str | None:
    """Канонизация заголовка: lower, схема пробелов, без пунктуации — только для сопоставления."""
    if title is None:
        return None
    cleaned = str(title).lower()
    for ch in ".,;:!?()-—«»\"'/\\":
        cleaned = cleaned.replace(ch, " ")
    return " ".join(cleaned.split())


def _norm_sponsor(sponsor: str | None) -> str | None:
    if sponsor is None:
        return None
    cleaned = str(sponsor).lower().replace(",", " ")
    for suffix in (" inc", " ltd", " llc", " gmbh", " co", " corp", " plc"):
        if cleaned.endswith(suffix):
            cleaned = cleaned[: -len(suffix)]
    return " ".join(cleaned.split())
