"""HTTP-клиент координатора RemoteExecutor (МП §10.1).

Клиент не знает, какой транспорт под ним: httpx для боевого режима или
FastAPI TestClient в тестах (in-process ASGI, без сокетов).
"""

from __future__ import annotations

import time
from typing import Any, cast

import httpx

from radar.orchestrator.remote_protocol import CompleteRequest, JobAction, JobSpec, LeaseAck, LeaseRequest


class RemoteClient:
    def __init__(self, base_url: str = "", token: str = "", *, client: Any | None = None, timeout: float = 30.0):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self._client = client or httpx.Client(base_url=self.base_url, timeout=timeout)
        self._timeout = timeout

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}

    def _post(self, path: str, payload: dict[str, Any]) -> Any:
        response = self._client.post(path, json=payload, headers=self._headers())
        if response.status_code >= 400:
            raise RuntimeError(f"coordinator {path}: HTTP {response.status_code}: {response.text}")
        return response.json()

    def _get(self, path: str) -> Any:
        response = self._client.get(path, headers=self._headers())
        if response.status_code >= 400:
            raise RuntimeError(f"coordinator {path}: HTTP {response.status_code}: {response.text}")
        return response.json()

    def enqueue(self, spec: JobSpec) -> str:
        return str(self._post("/v1/jobs", spec.model_dump())["job_id"])

    def lease(self, worker_id: str, capabilities: list[str], run_id: str | None = None) -> dict[str, Any] | None:
        return cast(
            dict[str, Any] | None,
            self._post(
                "/v1/leases", LeaseRequest(worker_id=worker_id, capabilities=capabilities, run_id=run_id).model_dump()
            ).get("lease"),
        )

    def heartbeat(self, job_id: str, worker_id: str, token: str) -> bool:
        return bool(
            self._post(f"/v1/leases/{job_id}/heartbeat", LeaseAck(worker_id=worker_id, token=token).model_dump())["ok"]
        )

    def complete(self, job_id: str, worker_id: str, token: str, content: str, digest: str) -> bool:
        payload = CompleteRequest(worker_id=worker_id, token=token, content=content, content_sha256=digest).model_dump()
        return bool(self._post(f"/v1/leases/{job_id}/complete", payload)["ok"])

    def park(self, job_id: str, worker_id: str, token: str, reason: str) -> bool:
        payload = JobAction(worker_id=worker_id, token=token, reason=reason).model_dump()
        return bool(self._post(f"/v1/leases/{job_id}/park", payload)["ok"])

    def fail(self, job_id: str, worker_id: str, token: str, reason: str) -> bool:
        payload = JobAction(worker_id=worker_id, token=token, reason=reason).model_dump()
        return bool(self._post(f"/v1/leases/{job_id}/fail", payload)["ok"])

    def job(self, job_id: str) -> dict[str, Any]:
        return dict(self._get(f"/v1/jobs/{job_id}"))

    def artifact(self, cache_key: str) -> str | None:
        try:
            return str(self._get(f"/v1/artifacts/{cache_key}")["content"])
        except RuntimeError as exc:
            if "HTTP 404" in str(exc):
                return None
            raise

    def wait(self, job_id: str, timeout: float | None = None) -> str:
        """Ждать завершения job; вернуть cache_key. Ошибки — PipelineError-совместимо."""
        deadline = time.monotonic() + (timeout or self._timeout)
        while time.monotonic() < deadline:
            job = self.job(job_id)
            if job["state"] == "done":
                return str(job["cache_key"])
            if job["state"] in ("failed", "parked"):
                raise RuntimeError(f"job {job_id} {job['state']}: {job.get('park_reason') or ''}")
            time.sleep(0.02)
        raise TimeoutError(f"job {job_id} не завершён за {timeout or self._timeout}s")
