"""Инварианты Assumption и MetricRecord (МП §6.2, §11, МЗ §27)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from contracts.calc import Assumption
from contracts.enums import AssumptionKind, MetricStatus
from contracts.metrics import MetricRecord
from pydantic import ValidationError


def assumption(kind: AssumptionKind = AssumptionKind.ASSUMPTION, **kw: object) -> Assumption:
    base: dict[str, object] = {
        "key": "price_per_pack",
        "unit": "₽",
        "kind": kind,
        "low": Decimal("32000"),
        "base": Decimal("40000"),
        "high": Decimal("48000"),
        "favorable": "up",  # v2 (ADR-0007): направление благоприятности обязательно
        "note": "учебный пример",
    }
    base.update(kw)
    return Assumption(**base)  # type: ignore[arg-type]


def test_fact_assumption_requires_source_and_as_of() -> None:
    """МП §6.2: kind=FACT без source+as_of невалидно."""
    with pytest.raises(ValidationError, match="FACT"):
        assumption(AssumptionKind.FACT)
    ok = assumption(AssumptionKind.FACT, source="Каприн 2025, табл. 51", as_of=date(2026, 11, 27))
    assert ok.source is not None and ok.as_of is not None


def test_assumption_ordering_low_base_high() -> None:
    with pytest.raises(ValidationError, match="low <= base <= high"):
        assumption(low=Decimal("50000"), base=Decimal("40000"))


def test_decimal_survives_json_roundtrip() -> None:
    a = assumption()
    a2 = Assumption.model_validate_json(a.model_dump_json())
    assert a2.base == Decimal("40000")  # Decimal, не float (МП П9 / МЗ урок 1)


def test_metric_without_status_or_n_not_publishable() -> None:
    m = MetricRecord(
        metric_id="er.precision_mustlink",
        name="ER must-link precision",
        status=MetricStatus.EVIDENCE,
        n=180,
        value=1.0,
        measured_at=date(2026, 11, 27),
        phase="Ф2",
    )
    assert m.gate_allowed
    with pytest.raises(ValidationError, match="иметь n"):
        MetricRecord(
            metric_id="x",
            name="x",
            status=MetricStatus.AGREEMENT,
            value=0.9,
            measured_at=date(2026, 11, 27),
            phase="Ф2",
        )


def test_metric_small_n_is_not_interpretable() -> None:
    """n < 15 → метрика не интерпретируема, харнесс её не публикует (МП §12)."""
    with pytest.raises(ValidationError, match="не интерпретируема"):
        MetricRecord(
            metric_id="x",
            name="x",
            status=MetricStatus.AGREEMENT,
            n=4,
            value=1.0,
            measured_at=date(2026, 11, 27),
            phase="Ф2",
        )


def test_gate_needs_evidence_status() -> None:
    """В деплой-гейт идёт только EVIDENCE (МЗ §27: AGREEMENT — нет)."""
    m = MetricRecord(
        metric_id="x",
        name="x",
        status=MetricStatus.AGREEMENT,
        n=200,
        value=0.9,
        measured_at=date(2026, 11, 27),
        phase="Ф2",
    )
    assert not m.gate_allowed
