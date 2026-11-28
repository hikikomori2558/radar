"""Контракты данных «Радар» (МП §6). ЗАМОРАЖИВАЮТСЯ после Фазы 0 (тег contracts-v1).

Изменения — только через ADR + bump schema_version + согласие ARCHITECT и EVAL.
"""

from contracts.base import Candidate, Field, FieldStatus, Provenance, ProvenanceRef
from contracts.calc import Assumption, DemandResult, Scenario
from contracts.cohort import Cohort
from contracts.decision import Decision
from contracts.dossier import (
    CompetitorMap,
    Conflict,
    Dossier,
    EvidenceBlock,
    Gap,
    ProductHypothesis,
    Regimen,
    SourceGap,
)
from contracts.entities import (
    Design,
    Endpoint,
    Molecule,
    NameVariant,
    Program,
    RegEvent,
    RegistryId,
    ResolutionEvidence,
    ResultsSummary,
    RightsRecord,
    Trial,
    TrialDates,
)
from contracts.enums import (
    AssumptionKind,
    Capability,
    ChainRecordType,
    EndpointType,
    GateVerdict,
    MetricStatus,
    Modality,
    PhaseCode,
    RecommendationAction,
    RegEventKind,
    Region,
    ResolutionBasis,
    SourceId,
    TrialEventKind,
    TrialStatus,
)
from contracts.metrics import GateVerdictRecord, MetricRecord
from contracts.orchestrator import ArtifactRef, Job, JobState, Lease, StepResult, StepSpec
from contracts.plugins import EnrichmentFact
from contracts.snapshot import SnapshotManifest, SnapshotSource, SourceRecord, SourceStatus

__version__ = "2.0.0"

__all__ = [
    "ArtifactRef",
    "Assumption",
    "AssumptionKind",
    "Candidate",
    "Capability",
    "ChainRecordType",
    "Cohort",
    "CompetitorMap",
    "Conflict",
    "Decision",
    "DemandResult",
    "Design",
    "Dossier",
    "Endpoint",
    "EndpointType",
    "EnrichmentFact",
    "EvidenceBlock",
    "Field",
    "FieldStatus",
    "Gap",
    "GateVerdict",
    "GateVerdictRecord",
    "Job",
    "JobState",
    "Lease",
    "MetricRecord",
    "MetricStatus",
    "Modality",
    "Molecule",
    "NameVariant",
    "PhaseCode",
    "ProductHypothesis",
    "Program",
    "Provenance",
    "ProvenanceRef",
    "RecommendationAction",
    "RegEvent",
    "RegEventKind",
    "Regimen",
    "Region",
    "RegistryId",
    "ResolutionBasis",
    "ResolutionEvidence",
    "ResultsSummary",
    "RightsRecord",
    "Scenario",
    "SnapshotManifest",
    "SnapshotSource",
    "SourceGap",
    "SourceId",
    "SourceRecord",
    "SourceStatus",
    "StepResult",
    "StepSpec",
    "Trial",
    "TrialDates",
    "TrialEventKind",
    "TrialStatus",
    "__version__",
]
