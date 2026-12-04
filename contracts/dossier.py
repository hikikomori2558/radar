"""Контракт досье (МП §6.2 Dossier, §S10, КС слайды 6 и 12)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict

from contracts.base import Provenance, ProvenanceRef
from contracts.calc import DemandResult
from contracts.cohort import Cohort
from contracts.decision import Decision
from contracts.entities import RightsRecord
from contracts.enums import Region


class Regimen(BaseModel):
    """Препарат и схема: как применяют в этой когорте и с чем сравнивают (КС слайд 6)."""

    model_config = ConfigDict(extra="forbid")

    molecule: str  # mol_id
    administration: str  # схема, доза, частота — из инструкции/протокола
    comparator_regimens: list[str]  # с какой альтернативой сравнивают
    pack_size: str | None = None  # фасовка для пересчёта в упаковки
    provenance: list[Provenance]


class EvidenceBlock(BaseModel):
    """Клинические доказательства с флагами сопоставимости (КС слайд 6)."""

    model_config = ConfigDict(extra="forbid")

    trial_keys: list[str]
    comparable: str  # yes | partial | no | unknown (МП §S5)
    comparability_reasons: list[str]
    grade: str | None = None  # A–D по правилам дизайна, пороги — Assumption
    grade_basis: str | None = None
    source_refs: list[ProvenanceRef]


class CompetitorMap(BaseModel):
    """Конкуренты: РФ-регистрация, мировые программы, КР (МП §S6).

    «Нет данных по РФ» помечается отдельно от «альтернатив нет».
    """

    model_config = ConfigDict(extra="forbid")

    cohort_key: str
    line_of_therapy: str
    rf_registered: list[str]  # МНН из ГРЛС
    rf_data_available: bool  # False = «нет данных по РФ», не «альтернатив нет»
    rf_cost_per_course: str | None = None  # с провенансом; диапазон при отсутствии цены
    rf_financing: str | None = None  # ЖНВЛП / ОМС / ВМП — доступность финансирования
    world_programs: list[str]  # program_key фаз II/III той же когорты, по ПРОГРАММАМ
    guidelines: list[str]  # КР РФ: линия, схема, уровень рекомендации, версия
    source_refs: list[ProvenanceRef]
    # F5.10 (ADR-0012): статус справочников — ok | missing | stale; попадает в досье/выпуск
    gaps: list[dict[str, str]] = []


class Gap(BaseModel):
    """Пробел данных: чего не хватает, как влияет на вывод."""

    model_config = ConfigDict(extra="forbid")

    what: str
    affects: str  # какой раздел/вывод
    how_to_close: str


class Conflict(BaseModel):
    """Противоречие источников — показывается, не разрешается молча."""

    model_config = ConfigDict(extra="forbid")

    field: str
    values: list[str]
    source_refs: list[ProvenanceRef]


class SourceGap(BaseModel):
    """Недоступный источник (unavailable) — пробрасывается в досье, не молчит."""

    model_config = ConfigDict(extra="forbid")

    source_id: str
    region: Region
    status: str  # unavailable | partial
    note: str


class ProductHypothesis(BaseModel):
    """Продуктовая гипотеза: обоснованный следующий шаг + условие пересмотра (КС)."""

    model_config = ConfigDict(extra="forbid")

    statement: str
    next_step: str
    revisit_condition: str
    source_ids: list[str]


class MarketPotential(BaseModel):
    """Потенциал рынка мир / РФ и отличия от доступной терапии (КС слайд 12)."""

    model_config = ConfigDict(extra="forbid")

    rf_difference_vs_available: str  # отличия от терапии, доступной в РФ
    patent_protection: str  # патентная защита (со ссылкой на RightsRecord)
    world_market: str  # потенциал рынка в мире
    rf_market: str  # потенциал рынка в России
    source_ids: list[str]


class ComputedFactsBlock(BaseModel):
    """Факты от CandidateEnricher (белковый модуль) — ОТДЕЛЬНО от клинических
    доказательств, помечены COMPUTED (МП §8). Плагин не меняет решение напрямую."""

    model_config = ConfigDict(extra="forbid")

    facts: list[dict[str, str]]  # EnrichmentFact сериализованные (mol_id, key, value, method, tool_version)
    plugin_name: str
    plugin_version: str


class MechanismRule(BaseModel):
    """Правило КР/базы знаний, применимое к программе (GUIDELINE/KB, ADR-0015).

    verified_by=None — правило не прошло экспертное ревью: максимум WATCH
    (в решатель правила войдут только в W3/M6; в досье — как справка с RUO).
    """

    model_config = ConfigDict(extra="forbid")

    rule_id: str
    effect: str  # sensitivity | resistance
    alteration_class: str  # lof | variant | cnv | fusion | flag | unknown
    gene_set: list[str]
    therapy_class: str | None = None
    drugs_ru: list[str] = []
    escat_tier: str | None = None
    kr_ref: str | None = None
    source_doc: str
    source_version: str
    verified_by: str | None = None


class MechanismBlock(BaseModel):
    """Механизм и российская практика по программе (GUIDELINE/KB, W2).

    Статусы честные: ok | no_snapshot | no_targets | unknown_cancer_type | no_rules.
    """

    model_config = ConfigDict(extra="forbid")

    status: str
    cancer_type: str | None = None
    icd10: str | None = None
    genes: list[str] = []
    rules: list[MechanismRule] = []
    alteration_frequency: list[dict[str, Any]] = []
    snapshot_schema: str | None = None
    snapshot_sha256: str = ""
    note: str = ""


class Dossier(BaseModel):
    """Досье кандидата (КС слайд 12): пять разделов + блоки пробелов.

    Каждая связь между блоками имеет source_ids и даты; расчётные допущения —
    ссылки на Assumption.key. Обязательная оговорка: аналитический инструмент
    бизнес-разведки, не клиническая рекомендация (МП §15).
    """

    model_config = ConfigDict(extra="forbid")

    dossier_id: str
    molecule: str  # mol_id
    as_of: str  # snapshot_id среза
    cohort: Cohort
    regimen: Regimen
    evidence: EvidenceBlock
    competitors: CompetitorMap
    market_potential: MarketPotential
    rights: RightsRecord
    ru_demand: DemandResult
    decision: Decision
    product_hypothesis: ProductHypothesis
    computed_facts: list[ComputedFactsBlock] = []
    mechanism: MechanismBlock | None = None
    gaps: list[Gap]
    contradictions: list[Conflict]
    unavailable: list[SourceGap]
    assumption_keys: list[str]
    disclaimer: str = "Аналитический инструмент бизнес-разведки; не является клинической рекомендацией."
