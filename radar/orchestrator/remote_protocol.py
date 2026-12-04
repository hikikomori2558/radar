"""Протокол HTTP Remote: job spec, lease, завершение и артефакты (МП §10.1)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class JobSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: str
    run_id: str = ""
    step: str
    cache_key: str
    config_hash: str = ""
    deps: dict[str, Any] = Field(default_factory=dict)
    ctx: dict[str, Any] = Field(default_factory=dict)
    requires: list[str] = Field(default_factory=lambda: ["cpu"])


class LeaseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    worker_id: str
    capabilities: list[str] = Field(default_factory=list)
    run_id: str | None = None


class LeaseAck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    worker_id: str
    token: str


class CompleteRequest(LeaseAck):
    content: str
    content_sha256: str


class JobAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    worker_id: str
    token: str
    reason: str = ""


class LeaseView(BaseModel):
    job_id: str
    worker_id: str
    token: str
    expires_at: float
    heartbeat_at: float
    spec: JobSpec
