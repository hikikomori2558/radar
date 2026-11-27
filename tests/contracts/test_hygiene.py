"""Гигиена контрактов по ADR-0005 (находки RED-TEAM Ф0) + прямой тест MetricStatus."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from contracts.base import Field, FieldStatus
from contracts.calc import Assumption
from contracts.enums import AssumptionKind, MetricStatus
from contracts.metrics import MetricRecord
from contracts.orchestrator import ArtifactRef, Job, StepSpec
from contracts.snapshot import SnapshotManifest, SnapshotSource, SourceStatus
from pydantic import ValidationError

from tests.conftest import make_provenance


def manifest(snapshot_id: str = "2026-09-30") -> SnapshotManifest:
    return SnapshotManifest(
        snapshot_id=snapshot_id,
        as_of_date=date(2026, 9, 30),
        created_at=datetime(2026, 9, 30, 23, 59, 59, tzinfo=UTC),
        sources=[],
        schema_version="1.0.0",
        synthetic=True,
    )


def test_snapshot_id_must_match_as_of() -> None:
    """P1 RED-TEAM: snapshot_id == as_of_date.isoformat() (ADR-0005)."""
    with pytest.raises(ValidationError, match="snapshot_id"):
        manifest("banana")
    with pytest.raises(ValidationError, match="snapshot_id"):
        manifest("2020-01-01")
    ok = manifest("2026-09-30")
    assert ok.snapshot_id == ok.as_of_date.isoformat()


def test_created_at_requires_tz() -> None:
    with pytest.raises(ValidationError, match="таймзон"):
        SnapshotManifest(
            snapshot_id="2026-09-30",
            as_of_date=date(2026, 9, 30),
            created_at=datetime(2026, 9, 30, 23, 59, 59),  # naive
            sources=[],
            schema_version="1.0.0",
        )


def test_source_sha256_hex_and_nonnegative_count() -> None:
    with pytest.raises(ValidationError, match="hex64"):
        SnapshotSource(
            source_id="ctgov",
            coverage_from=None,
            coverage_to=None,
            status=SourceStatus.OK,
            record_count=1,
            file_sha256="nothex",
            how_obtained="x",
            tool_version="t",
        )
    with pytest.raises(ValidationError, match="record_count"):
        SnapshotSource(
            source_id="ctgov",
            coverage_from=None,
            coverage_to=None,
            status=SourceStatus.OK,
            record_count=-5,
            file_sha256="a" * 64,
            how_obtained="x",
            tool_version="t",
        )


def test_provenance_chronology() -> None:
    """ADR-0005: event <= publication <= ingest."""
    with pytest.raises(ValidationError, match="event_date"):
        make_provenance(event=date(2026, 10, 1), publication=date(2026, 9, 1))
    with pytest.raises(ValidationError, match="publication_date"):
        make_provenance(
            event=date(2026, 9, 1), publication=date(2026, 9, 1), ingest=date(2026, 8, 31)
        )
    with pytest.raises(ValidationError, match="event_date"):
        make_provenance(event=date(2026, 10, 2), publication=None, ingest=date(2026, 10, 1))
    ok = make_provenance(
        event=date(2026, 9, 1), publication=date(2026, 9, 1), ingest=date(2026, 9, 1)
    )
    assert (
        ok.event_date == ok.publication_date == ok.ingest_date
    )  # совпадение легально; поля раздельны


def test_known_empty_string_rejected() -> None:
    with pytest.raises(ValidationError, match="непустым"):
        known("")
    with pytest.raises(ValidationError, match="непустым"):
        known("   ")
    known("x")  # не падает


def test_fact_source_empty_rejected() -> None:
    with pytest.raises(ValidationError, match="непустой source"):
        Assumption(
            key="k",
            unit="₽",
            kind=AssumptionKind.FACT,
            low=Decimal(1),
            base=Decimal(2),
            high=Decimal(3),
            source="   ",
            as_of=date(2026, 1, 1),
            note="",
        )


def test_metric_n_nonnegative_and_ci_order() -> None:
    with pytest.raises(ValidationError, match="n >= 0"):
        MetricRecord(
            metric_id="x",
            name="x",
            status=MetricStatus.AGREEMENT,
            n=-5,
            measured_at=date(2026, 11, 28),
            phase="Ф2",
        )
    with pytest.raises(ValidationError, match="ci_low"):
        MetricRecord(
            metric_id="x",
            name="x",
            status=MetricStatus.AGREEMENT,
            n=20,
            value=0.9,
            ci_low=0.95,
            ci_high=0.5,
            measured_at=date(2026, 11, 28),
            phase="Ф2",
        )
    ok = MetricRecord(
        metric_id="x",
        name="x",
        status=MetricStatus.AGREEMENT,
        n=20,
        ci_low=0.1,
        ci_high=0.9,
        measured_at=date(2026, 11, 28),
        phase="Ф2",
    )
    assert (
        ok.value is None
    )  # n без value легален (n=0 без значения — вопрос к харнессу, не контракту)


def test_metric_status_enum_direct() -> None:
    """C-09 EVAL: прямой тест всех четырёх статусов."""
    assert {s.value for s in MetricStatus} == {
        "evidence",
        "agreement",
        "exploratory",
        "operational",
    }


def known(value: str) -> Field[str]:
    return Field(status=FieldStatus.KNOWN, value=value, provenance=[make_provenance()])


def test_orchestrator_hash_fields_hex64() -> None:
    with pytest.raises(ValidationError, match="hex64"):
        ArtifactRef(step_name="s0", hash="nothex")
    with pytest.raises(ValidationError, match="hex64"):
        StepSpec(
            name="s0",
            requires=[],
            inputs=[],
            config_hash="banana",
            fn_module="radar.ingest.loader",
            fn_name="load_snapshot",
        )
    ref = ArtifactRef(step_name="s0", hash="a" * 64)
    Job(
        job_id="j1",
        step=StepSpec(
            name="s0", requires=[], inputs=[ref], config_hash="b" * 64, fn_module="m", fn_name="f"
        ),
        inputs_hash="c" * 64,
    )
    with pytest.raises(ValidationError, match="hex64"):
        Job(
            job_id="j1",
            step=StepSpec(
                name="s0",
                requires=[],
                inputs=[ref],
                config_hash="b" * 64,
                fn_module="m",
                fn_name="f",
            ),
            inputs_hash="zz",
        )
