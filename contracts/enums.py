"""Перечисления домена (МП §6.2, КС слайды 9–10)."""

from __future__ import annotations

from enum import StrEnum


class PhaseCode(StrEnum):
    """Совмещённые фазы СОХРАНЯЮТСЯ как есть (требование кейса), не схлопываются."""

    EARLY_PHASE1 = "early_phase1"
    PHASE1 = "phase1"
    PHASE1_2 = "phase1_2"
    PHASE2 = "phase2"
    PHASE2_3 = "phase2_3"
    PHASE3 = "phase3"
    PHASE4 = "phase4"
    NA = "na"


class Modality(StrEnum):
    SMALL_MOLECULE = "small_molecule"
    ANTIBODY = "antibody"
    ADC = "adc"
    BISPECIFIC = "bispecific"
    CELL_THERAPY = "cell_therapy"
    GENE_THERAPY = "gene_therapy"
    RADIOLIGAND = "radioligand"
    VACCINE = "vaccine"
    PEPTIDE = "peptide"
    OTHER = "other"
    UNKNOWN = "unknown"


class TrialStatus(StrEnum):
    PLANNED = "planned"
    RECRUITING = "recruiting"
    ACTIVE = "active"
    COMPLETED = "completed"
    TERMINATED = "terminated"
    WITHDRAWN = "withdrawn"
    SUSPENDED = "suspended"
    UNKNOWN = "unknown"


class Region(StrEnum):
    US = "US"
    JP = "JP"
    CN = "CN"
    RU = "RU"  # для справочников РФ и регуляторных событий РФ


class RegEventKind(StrEnum):
    SUBMISSION_PUBLIC = "submission_public"
    SUBMISSION_ACCEPTED = "submission_accepted"
    APPROVAL = "approval"
    NEW_INDICATION = "new_indication"
    REFUSAL = "refusal"
    WITHDRAWAL = "withdrawal"


class TrialEventKind(StrEnum):
    """События, которые обязан замечать радар (КС слайд 10)."""

    PHASE1_NEW_PROTOCOL = "phase1_new_protocol"
    PHASE1_RECRUITMENT_START = "phase1_recruitment_start"
    PHASE1_FIRST_HUMAN_DATA = "phase1_first_human_data"
    PHASE2_START_IN_TARGET_GROUP = "phase2_start_in_target_group"
    PHASE2_INTERIM_RESULTS = "phase2_interim_results"
    PHASE2_FINAL_RESULTS = "phase2_final_results"


class RecommendationAction(StrEnum):
    DEVELOP = "develop"
    LICENSE = "license"
    MANUFACTURE = "manufacture"
    WATCH = "watch"
    DEPRIORITIZE = "deprioritize"


class AssumptionKind(StrEnum):
    FACT = "fact"  # требует source + as_of
    DERIVED = "derived"  # вычислено из других Assumption
    ASSUMPTION = "assumption"  # допущение эксперта/сценария


class ResolutionBasis(StrEnum):
    """Основание слияния/связывания сущностей (МП §S2)."""

    RULE_ID = "rule_id"  # перекрёстный идентификатор реестра
    RULE_INN = "rule_inn"
    RULE_UNII_CAS_CHEMBL = "rule_unii_cas_chembl"
    NET_SCORE = "net_score"  # микросеть (кандидат выше порога, без veto)
    MANUAL_REVIEW = "manual_review"


class EndpointType(StrEnum):
    """Типы конечных точек несопоставимы между собой (МП §S5, КС слайд 8)."""

    OS = "os"
    PFS = "pfs"
    RPFS = "rpfs"
    ORR = "orr"
    PSA50 = "psa50"
    PSA90 = "psa90"
    OTHER = "other"
    UNKNOWN = "unknown"


class ChainRecordType(StrEnum):
    """Типы записей hash-chain (МП §11)."""

    SNAPSHOT = "snapshot"
    RUN = "run"
    DECISION = "decision"
    PRIORITY_CHANGE = "priority_change"
    GATE_VERDICT = "gate_verdict"  # PASS / FAIL / NOT_EVALUABLE
    LLM_CALL = "llm_call"  # prompt-hash, response-hash, версия
    MANUAL_REVIEW = "manual_review"  # кто, когда, решение


class Capability(StrEnum):
    """Возможности воркера — роутинг по возможностям, не «именам машин» (МП §10.1)."""

    CPU = "cpu"
    ACCEL = "accel"  # GPU/MPS для обучения энкодера
    IO = "io"  # доступ к data/snapshots и справочникам
    VERIFIER = "verifier"  # независимая машина-проверяющий
    FULL_GOLDEN = "full_golden"  # полный эталон для эвала


class MetricStatus(StrEnum):
    """Единый статус метрик (МП §11: EVIDENCE/AGREEMENT/EXPLORATORY;
    МЗ §27 добавляет OPERATIONAL — сведено в один enum, ADR-0004)."""

    EVIDENCE = "evidence"  # объективный эталон — единственный статус для деплой-гейтов
    AGREEMENT = "agreement"  # согласие моделей / того же агента
    EXPLORATORY = "exploratory"  # разведочный замер без валидации
    OPERATIONAL = "operational"  # здоровье системы (не качество разметки)


class Comparable(StrEnum):
    """Сопоставимость доказательств (F5.17): enum вместо свободной строки.

    Значения совпадают с ComparisonResult.comparator (radar/evidence/comparator.py).
    """

    YES = "yes"
    PARTIAL = "partial"
    NO = "no"
    UNKNOWN = "unknown"


class GateVerdict(StrEnum):
    PASS = "pass"  # noqa: S105 — значение статуса, не пароль
    FAIL = "fail"
    NOT_EVALUABLE = "not_evaluable"  # нет эталона / недостаточно n — не «провал», но и не «успех»


class BiomarkerStatus(StrEnum):
    """Статус биомаркера в когорте (FIX F4.6): что требуется от пациента."""

    REQUIRED_POSITIVE = "required_positive"
    REQUIRED_NEGATIVE = "required_negative"
    ANY = "any"
    EXCLUDED = "excluded"
    UNKNOWN = "unknown"


class SectionKind(StrEnum):
    """Секции текста критериев (FIX F4.1)."""

    INCLUSION = "inclusion"
    EXCLUSION = "exclusion"
    OTHER = "other"


class ComparabilityFlagKind(StrEnum):
    """Флаги сопоставимости (FIX F5.1)."""

    POPULATION_MISMATCH = "population_mismatch"
    BIOMARKER_PARTIAL = "biomarker_partial"
    LINE_MISMATCH = "line_mismatch"
    DESIGN_MISMATCH = "design_mismatch"
    SINGLE_ARM_BLOCK = "single_arm_block"
    CONTROL_MISMATCH = "control_mismatch"
    ENDPOINT_TYPE_MISMATCH = "endpoint_type_mismatch"
    FOLLOWUP_GAP = "followup_gap"
    FOLLOWUP_UNKNOWN = "followup_unknown"
    DATE_PARSE_ERROR = "date_parse_error"
    N_GAP = "n_gap"
    BIOMARKERS_UNKNOWN = "biomarkers_unknown"


class SourceId(StrEnum):
    """Реестры и справочники (КС слайд 11)."""

    CTOGOV = "ctgov"
    JRCT = "jrct"
    JPRN = "jprn"
    CDE = "cde"
    CHICTR = "chictr"
    FDA = "fda"
    PURPLE_BOOK = "purple_book"
    PMDA = "pmda"
    NMPA = "nmpa"
    ICTRP = "ictrp"
    GRLS = "grls"
    ROSPATENT = "rospatent"
    EAPV = "eapv"
    EIS = "eis"  # ЕИС закупки
    CURSOR = "cursor"  # «Курсор» выгрузки
    GUIDELINES_RU = "guidelines_ru"
    ONCO_STATS_RU = "onco_stats_ru"
    PUBLICATION = "publication"
