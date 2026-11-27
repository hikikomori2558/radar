"""Контракты распределения (МП §10): шаги, задачи, leases, результаты."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, model_validator

from contracts.enums import Capability

HEX64 = "0123456789abcdef"


def _is_hex64(value: str) -> bool:
    return len(value) == 64 and all(c in HEX64 for c in value)


class JobState(StrEnum):
    QUEUED = "queued"
    LEASED = "leased"
    DONE = "done"
    FAILED = "failed"
    PARKED = "parked"  # «не моя вина» (источник недоступен) — не тихий retry (П/МЗ аналог)


class ArtifactRef(BaseModel):
    """Content-addressed ссылка на артефакт шага."""

    model_config = ConfigDict(extra="forbid")

    step_name: str
    hash: str  # sha256 содержимого артефакта (lowercase hex64, ADR-0005)

    @model_validator(mode="after")
    def _hash_shape(self) -> ArtifactRef:
        if not _is_hex64(self.hash):
            raise ValueError("hash обязан быть lowercase hex64 (ADR-0005)")
        return self


class StepSpec(BaseModel):
    """Описание шага DAG."""

    model_config = ConfigDict(extra="forbid")

    name: str
    requires: list[Capability]  # возможности воркера
    inputs: list[ArtifactRef]
    config_hash: str  # lowercase hex64, ADR-0005

    @model_validator(mode="after")
    def _config_hash_shape(self) -> StepSpec:
        if not _is_hex64(self.config_hash):
            raise ValueError("config_hash обязан быть lowercase hex64 (ADR-0005)")
        return self

    fn_module: str  # import path функции шага (исполняется на воркере)
    fn_name: str


class Job(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: str
    step: StepSpec
    inputs_hash: (
        str  # ключ кэша: sha256(step + code_version + config_hash + inputs); hex64, ADR-0005
    )

    @model_validator(mode="after")
    def _inputs_hash_shape(self) -> Job:
        if not _is_hex64(self.inputs_hash):
            raise ValueError("inputs_hash обязан быть lowercase hex64 (ADR-0005)")
        return self

    state: JobState = JobState.QUEUED
    attempts: int = 0
    park_reason: str | None = None


class Lease(BaseModel):
    """Lease с TTL и heartbeat; повторная выдача по истечении (МП §10.1)."""

    model_config = ConfigDict(extra="forbid")

    job_id: str
    worker_id: str
    token: str
    expires_at: datetime
    heartbeat_at: datetime


class StepResult(BaseModel):
    """Результат шага: артефакты content-addressed, только append."""

    model_config = ConfigDict(extra="forbid")

    job_id: str
    outputs: list[ArtifactRef]
    stats: dict[str, str] = {}  # произвольные счётчики шага (строки — для JSON-стабильности)
    wall_seconds: float
