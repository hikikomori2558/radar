"""Текст записи для эмбеддинга — ОДИН модуль для обучения и сервинга (без skew).

Текст без кодов/вторичных ID (иначе утечка метки): название, спонсор, условия,
вмешательства, критерии (первые 300 символов). Работает и с mapped-, и с
normalized-полями (ключи совпадают).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def field_text(value: object) -> str:
    """Строки/списки/списки-словари полей → компактный текст."""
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


def record_text(record: Mapping[str, Any]) -> str:
    """Семантический текст записи; коды реестров и ID не включаются."""
    parts = [
        field_text(record.get("title")),
        field_text(record.get("title_official")),
        field_text(record.get("sponsor")),
        field_text(record.get("conditions")),
        field_text(record.get("interventions")),
    ]
    eligibility = field_text(record.get("eligibility"))
    if eligibility:
        parts.append(eligibility[:300])
    return " | ".join(part for part in parts if part)
