"""M2: prevalence-листья — доля только из known-записи с источником (C13)."""

from __future__ import annotations

from typing import Any

from contracts.base import FieldStatus
from contracts.enums import BiomarkerStatus

from radar.mechanism.snapshot import SnapshotIndex

TOKEN_HINTS = (("HRR", "hrr"), ("BRCA", "hrr"), ("MSI", "msi_h"), ("TMB", "tmb_h"))


def prevalence_entry(index: SnapshotIndex, cancer_type: str | None, token: str) -> dict[str, Any] | None:
    """Первая known-запись с source/low/high; иначе None (не выдумываем)."""
    for entry in sorted(index.prevalence, key=lambda item: str(item.get("biomarker_token"))):
        if entry.get("status") != "known" or entry.get("biomarker_token") != token:
            continue
        if cancer_type and entry.get("cancer_type") not in (None, "", cancer_type):
            continue
        if not (entry.get("source") or {}).get("citation"):
            continue
        if entry.get("value_low") is None or entry.get("value_high") is None:
            continue
        return entry
    return None


RELATED_POSITIVE_TOKENS = {"hrr": ("hrr", "brca1_2")}


def biomarker_positive(biomarkers: dict[str, Any], token: str) -> bool:
    """C15: биомаркер известен И required_positive (негативный/неизвестный не годится).

    Для HRR-подгруппы BRCA1/2-мутация — валидное положительное основание.
    """
    for key in RELATED_POSITIVE_TOKENS.get(token, (token,)):
        field = biomarkers.get(key)
        if field is not None and field.status is FieldStatus.KNOWN and field.value is BiomarkerStatus.REQUIRED_POSITIVE:
            return True
    return False


def token_for_subgroup(subgroup: str) -> str | None:
    upper = subgroup.upper()
    for hint, token in TOKEN_HINTS:
        if hint in upper:
            return token
    return None


def midpoint_population(parent: int, entry: dict[str, Any]) -> int:
    """Базовая численность листа = parent × середина cited-диапазона (проценты)."""
    low = float(entry["value_low"])
    high = float(entry["value_high"])
    return round(parent * ((low + high) / 2.0) / 100.0)
