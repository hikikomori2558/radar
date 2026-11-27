"""Когорта пациентов (МП §6.2 Cohort, КС слайды 5–6)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from contracts.base import Field


class Cohort(BaseModel):
    """Клиническая группа с заданными признаками; всё — Field со статусами.

    Слайд 5 КС: состояние болезни (метастазы + гормональная чувствительность),
    лечение в анамнезе (предшествующая терапия, ответ, прогрессирование),
    критерии исследования (биомаркеры и клиническое состояние).
    """

    model_config = ConfigDict(extra="forbid")

    cohort_key: str  # хэш канонических атрибутов
    tumor: str  # напр. "C61" РПЖ; другая опухоль — другой конфиг вертикали
    histology: Field[str]
    disease_state: Field[str]  # mHSPC | nmCRPC | mCRPC | localized ...
    metastasis: Field[str]  # M0 | M1 | N1M0 | unknown
    hormone_sensitivity: Field[str]  # sensitive | resistant | unknown
    line_of_therapy: Field[str]  # 1L | 2L | ... | «после ARPI» | «после таксанов»
    prior_therapy: Field[list[str]]  # предшествующая терапия (слайд 5 п.02)
    prior_response: Field[str]  # ответ на предшествующую терапию
    progression_event: Field[str]  # прогрессирование: как зафиксировано (RECIST/PCWG)
    biomarkers: dict[str, Field[str]]  # BRCA1/2, HRR, MSI-H, PSMA ...
    ecog: Field[str]
    # Численность когорты не является свойством когорты — приходит из справочников
    # (data/reference) с провенансом; нет данных → UNKNOWN, не 0 (МП §S4).
    children: list[str] = []  # листья после алгебры когорт (непересекающиеся)
