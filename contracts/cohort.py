"""Когорта пациентов (МП §6.2 Cohort, КС слайды 5–6). v2 — FIX F4.1/F4.6/F4.7.

- биомаркеры — Field[BiomarkerStatus] (что требуется: positive/negative/excluded), не «ключ лексикона»;
- ECOG — множество допустимых значений ({"0","1"});
- исключающие признаки (exclusion-секция) — ОТДЕЛЬНЫЕ поля excluded_*, не в признаках когорты;
- eligibility_flags фиксируют, как читали текст (секции/негации).
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict
from pydantic import Field as PydField

from contracts.base import Field, FieldStatus
from contracts.enums import BiomarkerStatus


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
    progression_event: Field[str]  # прогрессирование: RECIST/PCWG
    # v2 (F4.6): статус биомаркера — enum, не «значение-ключ лексикона»
    biomarkers: dict[str, Field[BiomarkerStatus]]
    # v2 (F4.7): ECOG — множество допустимых значений ({"0","1"}), не строка
    ecog: Field[set[str]]
    # v2 (F4.1): исключающие признаки — ОТДЕЛЬНО, не в признаках когорты
    excluded_prior_therapy: Field[list[str]] = PydField(
        default_factory=lambda: Field[list[str]](status=FieldStatus.UNKNOWN)
    )
    excluded_biomarkers: Field[list[str]] = PydField(
        default_factory=lambda: Field[list[str]](status=FieldStatus.UNKNOWN)
    )
    eligibility_flags: list[str] = []  # sections_known/negation_applied/sections_unknown
    # Численность когорты не является свойством когорты — приходит из справочников
    # (data/reference) с провенансом; нет данных → UNKNOWN, не 0 (МП §S4).
    children: list[str] = []  # листья после алгебры когорт (непересекающиеся)
