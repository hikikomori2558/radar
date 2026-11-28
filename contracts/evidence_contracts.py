"""Контракты доказательств v2 (FIX F5.1/F5.2): флаги сопоставимости и грейд.

Итог сопоставимости вычисляется ПРАВИЛОМ ПО ФЛАГАМ (config/evidence_rules.yml),
а не строковым матчингом причин. Грейд — для ОДНОГО исследования.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from contracts.enums import ComparabilityFlagKind


class ComparabilityFlag(BaseModel):
    """Один структурный флаг сопоставимости (F5.1)."""

    model_config = ConfigDict(extra="forbid")

    kind: ComparabilityFlagKind
    severity: Literal["info", "warn", "block"]  # block = ранжировать нельзя
    detail: str


class Grade(BaseModel):
    """Грейд силы доказательств ОДНОГО исследования (F5.2).

    inputs — структурные входы расчёта (randomized/control/masking/n/phase),
    чтобы грейд был воспроизводим и проверяем.
    """

    model_config = ConfigDict(extra="forbid")

    value: Literal["A", "B", "C", "D"]
    basis: str
    inputs: dict[str, Any]
