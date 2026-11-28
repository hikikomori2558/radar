"""Красные тесты контрактов v2, часть trial+decision (FIX F0.7 PR-3, ADR-0007).

F5.6 (endpoints[]), F8.2 (interventions/masking/dates), F5.15 (DecisionFacts),
F8.4 (SnapshotManifest.backfilled), F5.1 (ComparabilityFlag/Grade).
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from contracts.decision import DecisionFacts
from contracts.entities import Endpoint, Intervention, Trial
from contracts.enums import ComparabilityFlagKind, EndpointType
from contracts.snapshot import SnapshotManifest

v2 = pytest.mark.contract_v2


@v2
def test_endpoint_list_with_primary_flag() -> None:
    """F5.6: конечные точки — список с primary-флагом, не один endpoint_type."""
    ep = Endpoint(kind=EndpointType.OS, primary=True, definition="overall survival, months")
    assert ep.primary and ep.kind is EndpointType.OS
    e2 = Endpoint(kind=EndpointType.RPFS, primary=False, definition="radiographic PFS")
    assert not e2.primary


@v2
def test_intervention_model() -> None:
    """F8.2: интервенции — {name, type} (молекулы из интервенций, не из заголовка)."""
    iv = Intervention(name="ZX-1042", type="drug", role="experimental")
    assert iv.name == "ZX-1042" and iv.role == "experimental"


@v2
def test_trial_design_fields() -> None:
    """F8.2: дизайн (allocation/masking/arms_count) и даты — поля Trial."""
    assert hasattr(Trial, "model_fields")
    fields = Trial.model_fields
    for name in ("allocation", "masking", "arms_count", "interventions", "endpoints", "dates"):
        assert name in fields, name


@v2
def test_decision_facts_structural_numbers() -> None:
    """F5.15/F5.16: DecisionFacts — числа (год запуска, три выручки, пороги, break_even)."""
    facts = DecisionFacts(
        launch_year=2028,
        revenue_pessimistic=Decimal("1500000"),
        revenue_base=Decimal("28800000"),
        revenue_optimistic=Decimal("217728000"),
        thresholds={"revenue_watch": Decimal("10000000")},
        break_even_price=Decimal("12903"),
        break_even_share=Decimal("0.07"),
        break_even_launch_year=2032,
    )
    assert facts.launch_year == 2028
    assert str(facts.launch_year) in f"запуск {facts.launch_year}, выручка {facts.revenue_base} ₽"


@v2
def test_comparability_flag_and_grade() -> None:
    """F5.1/F5.2: флаги сопоставимости и грейд — контракты."""
    from contracts.evidence_contracts import ComparabilityFlag, Grade

    flag = ComparabilityFlag(kind=ComparabilityFlagKind.ENDPOINT_TYPE_MISMATCH, severity="block", detail="OS vs rPFS")
    assert flag.severity == "block"
    grade = Grade(value="B", basis="рандомизированное, n<порога A", inputs={"randomized": True, "n": 120})
    assert grade.value == "B"


@v2
def test_snapshot_manifest_backfilled_flag() -> None:
    """F8.4: backfilled-снимок — явный флаг манифеста (point-in-time политика)."""
    m = SnapshotManifest(
        snapshot_id="2026-09-30",
        as_of_date=date(2026, 9, 30),
        created_at=datetime(2026, 11, 28, tzinfo=UTC),
        sources=[],
        schema_version="2.0",
        backfilled=True,
    )
    assert m.backfilled is True
    # по умолчанию — не backfilled
    m2 = SnapshotManifest(
        snapshot_id="2026-09-30",
        as_of_date=date(2026, 9, 30),
        created_at=datetime(2026, 11, 28, tzinfo=UTC),
        sources=[],
        schema_version="2.0",
    )
    assert m2.backfilled is False
