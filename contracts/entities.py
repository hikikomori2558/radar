"""Доменные сущности: молекула, исследование, программа, рег-событие, права (МП §6.2, КС)."""

from __future__ import annotations

from datetime import date
from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from contracts.base import Field, Provenance
from contracts.enums import (
    EndpointType,
    Modality,
    PhaseCode,
    RegEventKind,
    Region,
    ResolutionBasis,
    TrialStatus,
)


class RightsStatus(StrEnum):
    KNOWN = "known"
    UNKNOWN = "unknown"
    BLOCKED = "blocked"


class NameVariant(BaseModel):
    """Вариант названия: INN, код разработки, торговое, CAS/UNII/ChEMBL, другие."""

    model_config = ConfigDict(extra="forbid")

    text: str
    lang: str  # ISO 639-1: en | ru | ja | zh ...
    kind: str  # inn | code | brand | cas | unii | chembl | other
    provenance: list[Provenance] = []


class RegistryId(BaseModel):
    """Идентификатор записи в реестре (NCT..., jRCT..., CTR...)."""

    model_config = ConfigDict(extra="forbid")

    source_id: str
    registry_code: str
    kind: str = "primary"  # primary | secondary (вторичный ID в другой записи — must-link)


class ResolutionEvidence(BaseModel):
    """ПОЧЕМУ две записи слиты (МП §S2: нельзя сливать по одному косинусу)."""

    model_config = ConfigDict(extra="forbid")

    basis: ResolutionBasis
    rule_id: str | None = None  # для basis=RULE_*
    net_model_version: str | None = None  # для basis=NET_SCORE
    net_score: float | None = None
    provenance: list[Provenance] = []


class Design(BaseModel):
    """Дизайн исследования — основа грейда доказательств (МП §S5)."""

    model_config = ConfigDict(extra="forbid")

    randomized: Field[bool]
    blinding: Field[str]  # open | single | double | unknown
    control: Field[str]  # placebo | active | none | unknown
    arms: Field[int]
    n_planned: Field[int]


class Endpoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: EndpointType
    role: str  # primary | secondary | exploratory
    definition: str | None = None  # точка и определение сверяются (МП §S5)
    provenance: list[Provenance] = []


class ResultsSummary(BaseModel):
    """Результаты ТОЛЬКО из источника; направление не выводится моделью (МП П1)."""

    model_config = ConfigDict(extra="forbid")

    direction: Field[str]  # факт из источника: positive | negative | inconclusive | ...
    narrative: Field[str]  # как в источнике, без пересказа
    denominator: Field[int]  # знаменатель обязателен (КС: материалы)
    analysis_date: Field[date]
    provenance: list[Provenance]


class TrialDates(BaseModel):
    """Даты исследования — раздельно (П4 / КС проверяемость)."""

    model_config = ConfigDict(extra="forbid")

    start: Field[date]
    primary_completion: Field[date]
    completion: Field[date]
    results_posted: Field[date]


class Trial(BaseModel):
    """Каноническое исследование (кластер записей одного реального КИ)."""

    model_config = ConfigDict(extra="forbid")

    trial_key: str  # канонический ключ кластера
    registry_ids: list[RegistryId]  # все ID во всех реестрах
    phase: Field[PhaseCode]
    status: Field[TrialStatus]
    status_reason: Field[str]
    sponsor: Field[str]
    program_key: str  # программа = (спонсор, молекула) для подсчёта конкуренции
    molecules: list[str]  # mol_id
    conditions: Field[list[str]]
    eligibility_text: Field[str]
    design: Field[Design]
    endpoints: Field[list[Endpoint]]
    enrollment: Field[int]
    dates: TrialDates
    results: Field[ResultsSummary]


class Program(BaseModel):
    """Программа = (канон. спонсор, канон. молекула) — единица подсчёта конкуренции."""

    model_config = ConfigDict(extra="forbid")

    program_key: str
    sponsor: str
    molecule: str  # mol_id
    trial_keys: list[str]


class Molecule(BaseModel):
    """Каноническая молекула / клеточный продукт."""

    model_config = ConfigDict(extra="forbid")

    mol_id: str  # стабильный хэш-ключ канонических атрибутов
    names: list[NameVariant]
    modality: Field[Modality]
    targets: Field[list[str]]
    merged_from: list[str]  # какие локальные записи слиты
    resolution_evidence: list[ResolutionEvidence]


class RegEvent(BaseModel):
    """Регистрационное событие US/JP/CN (КС слайд 10: подача, принятие,
    одобрение, новое показание, отказ, отзыв)."""

    model_config = ConfigDict(extra="forbid")

    event_id: str
    molecule: str  # mol_id
    region: Region
    kind: RegEventKind
    indication: Field[str]
    pathway: Field[str]  # orphan | breakthrough | ... — как факт из источника
    provenance: Provenance


class RightsRecord(BaseModel):
    """Права и патенты — отдельный критерий кейса (КС слайд 15: «Патенты и расчёт РФ»).

    При status=unknown действие LICENSE/MANUFACTURE не может быть выше
    WATCH без явной пометки риска (МП §S8).
    """

    model_config = ConfigDict(extra="forbid")

    molecule: str  # mol_id
    status: Field[RightsStatus]
    holder: Field[str]  # владелец прав
    territory: Field[str]  # территория действия
    rospatent_numbers: Field[list[str]]  # номера Роспатент
    eapv_numbers: Field[list[str]]  # заявки ЕАПВ
    expiry_date: Field[date]
    provenance: list[Provenance]
