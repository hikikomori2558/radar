"""Исполнители (МП §10.1): LocalExecutor и RemoteExecutor за ОДНИМ интерфейсом.

Приёмка: один и тот же DAG даёт одинаковые хэши артефактов на обоих.
RemoteExecutor — HTTP-воркер (pull с lease-токеном); тест — in-process ASGI, без сети.
"""

from __future__ import annotations

from typing import Any, Protocol

from radar.orchestrator.cache import ArtifactRef, cache_key, load_artifact, store_artifact
from radar.orchestrator.dag import topological_order
from radar.orchestrator.queue import Coordinator


class StepFn(Protocol):
    def __call__(self, inputs: dict[str, str], config: dict[str, Any]) -> str: ...


class Executor(Protocol):
    """Общий интерфейс: run(dag_steps, inputs) → {step: ArtifactRef}."""

    def run(
        self,
        steps: list[str],
        input_hashes: dict[str, str],
        fns: dict[str, StepFn],
        config: dict[str, Any],
    ) -> dict[str, ArtifactRef]: ...


class LocalExecutor:
    """Один процесс; кэш по ключам шагов."""

    def __init__(self, code_version: str, config_hash: str) -> None:
        self.code_version = code_version
        self.config_hash = config_hash

    def run(
        self,
        steps: list[str],
        input_hashes: dict[str, str],
        fns: dict[str, StepFn],
        config: dict[str, Any],
    ) -> dict[str, ArtifactRef]:
        ordered = topological_order(steps)
        outputs: dict[str, ArtifactRef] = {}
        running_inputs = dict(input_hashes)
        for step in ordered:
            key = cache_key(step, self.code_version, self.config_hash, running_inputs)
            hit = load_artifact(key)
            if hit is None:
                content = fns[step](running_inputs, config)
                outputs[step] = store_artifact(key, content, step_name=step)
            else:
                outputs[step] = ArtifactRef(step_name=step, hash=hit[1])
            running_inputs[f"artifact:{step}"] = outputs[step].hash
        return outputs


class RemoteExecutor:
    """LEGACY in-process прототип; боевой HTTP-путь — RemoteClient/RemoteWorker.

    Оставлен для обратной совместимости unit-тестов; run_pipeline(executor="remote")
    использует настоящий HTTP-координатор и воркер (см. coordinator_http.py).
    """

    def __init__(
        self, coordinator: Coordinator, code_version: str, config_hash: str, worker_id: str = "worker-1"
    ) -> None:
        self.coordinator = coordinator
        self.code_version = code_version
        self.config_hash = config_hash
        self.worker_id = worker_id

    def run(
        self,
        steps: list[str],
        input_hashes: dict[str, str],
        fns: dict[str, StepFn],
        config: dict[str, Any],
    ) -> dict[str, ArtifactRef]:
        ordered = topological_order(steps)
        outputs: dict[str, ArtifactRef] = {}
        running_inputs = dict(input_hashes)
        for step in ordered:
            requires = ["cpu"]
            job_id = self.coordinator.enqueue(step, self.config_hash, requires)
            lease = self.coordinator.lease_next(self.worker_id, ["cpu", "io", "accel", "verifier", "full_golden"])
            if lease is None:
                raise RuntimeError(f"lease не выдан: {job_id}")
            key = cache_key(step, self.code_version, self.config_hash, running_inputs)
            hit = load_artifact(key)
            if hit is not None:
                outputs[step] = ArtifactRef(step_name=step, hash=hit[1])
                self.coordinator.complete(lease.job_id, lease.worker_id, lease.token)
            else:
                content = fns[step](running_inputs, config)
                outputs[step] = store_artifact(key, content, step_name=step)
                self.coordinator.complete(lease.job_id, lease.worker_id, lease.token)
            running_inputs[f"artifact:{step}"] = outputs[step].hash
        return outputs


def determinism_check(local: dict[str, ArtifactRef], remote: dict[str, ArtifactRef]) -> bool:
    """Одинаковые DAG → одинаковые хэши артефактов (приёмка МП §10.1)."""
    return {k: v.hash for k, v in local.items()} == {k: v.hash for k, v in remote.items()}
