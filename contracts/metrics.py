"""Реестр метрик: без статуса и без n метрика не публикуется (МП §11, МЗ §27)."""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, ConfigDict, model_validator

from contracts.enums import GateVerdict, MetricStatus

MIN_INTERPRETABLE_N = 15  # ≥15 записей на класс, иначе «не интерпретируема» (МП §12)
MIN_GATE_N = 150  # n ≥ 150 для деплой-гейта (МП П5)


class MetricRecord(BaseModel):
    """Запись метрики в docs/metrics_registry.md (машиночитаемый слой)."""

    model_config = ConfigDict(extra="forbid")

    metric_id: str
    name: str
    status: MetricStatus
    n: int | None = None
    value: float | None = None
    ci_low: float | None = None
    ci_high: float | None = None
    measured_at: date
    phase: str  # фаза/группа, к которой относится метрика
    note: str | None = None

    @model_validator(mode="after")
    def _needs_n_with_value(self) -> MetricRecord:
        if self.n is not None and self.n < 0:
            raise ValueError("n >= 0 обязателен (ADR-0005)")
        if self.value is not None and self.n is None:
            raise ValueError("метрика со значением обязана иметь n (МП §18.7)")
        if self.value is not None and self.n is not None and self.n < MIN_INTERPRETABLE_N:
            raise ValueError(
                f"n < {MIN_INTERPRETABLE_N}: метрика не интерпретируема и не публикуется (МП §12)"
            )
        if self.ci_low is not None and self.ci_high is not None and self.ci_low > self.ci_high:
            raise ValueError("ci_low не может быть больше ci_high (ADR-0005)")
        return self

    @property
    def gate_allowed(self) -> bool:
        """В деплой-гейт идёт только EVIDENCE с достаточной выборкой (МЗ §27, МП П5)."""
        return self.status is MetricStatus.EVIDENCE and self.n is not None and self.n >= MIN_GATE_N


class GateVerdictRecord(BaseModel):
    """Вердикт гейта — пишется в hash-chain (ChainRecordType.GATE_VERDICT)."""

    model_config = ConfigDict(extra="forbid")

    gate_id: str
    verdict: GateVerdict
    metrics: list[MetricRecord]
    fail_path: str  # что делает система при FAIL (МП П10)
    measured_at: date
