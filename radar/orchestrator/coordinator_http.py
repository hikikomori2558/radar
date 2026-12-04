"""HTTP-координатор RemoteExecutor: очередь, leases и артефакты по HTTP.

Тесты — in-process ASGI (FastAPI TestClient), без сокетов. Сеть для боевого
режима — только приватный overlay (Tailscale/WireGuard); наружу не выставлять.
"""

from __future__ import annotations

import hashlib
import hmac
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse

from radar.orchestrator.cache import load_artifact, store_artifact
from radar.orchestrator.queue import Coordinator
from radar.orchestrator.remote_protocol import (
    CompleteRequest,
    JobAction,
    JobSpec,
    LeaseAck,
    LeaseRequest,
    LeaseView,
)


def create_app(coordinator: Coordinator, token: str, artifact_root: Path | None = None) -> FastAPI:
    """Собрать ASGI-приложение координатора. token обязателен для всех /v1."""
    app = FastAPI(title="radar coordinator", version="1.0")

    def auth(authorization: str = Header(default="")) -> None:
        if not token:
            raise HTTPException(status_code=503, detail="RADAR_REMOTE_TOKEN не задан")
        expected = f"Bearer {token}"
        if not hmac.compare_digest(authorization, expected):
            raise HTTPException(status_code=401, detail="неверный worker token")

    def job_spec(lease: Any) -> dict[str, Any]:
        payload = dict(lease.payload or {})
        if not payload:
            raise HTTPException(status_code=409, detail=f"job {lease.job_id}: пустой spec")
        return payload

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/v1/jobs", dependencies=[Depends(auth)])
    def enqueue(spec: JobSpec) -> dict[str, str]:
        jid = coordinator.enqueue(
            spec.step,
            spec.cache_key,
            spec.requires,
            job_id=spec.job_id,
            run_id=spec.run_id,
            payload=spec.model_dump(),
        )
        return {"job_id": jid}

    @app.post("/v1/leases", dependencies=[Depends(auth)])
    def lease(request: LeaseRequest) -> dict[str, Any]:
        leased = coordinator.lease_next(request.worker_id, request.capabilities, run_id=request.run_id)
        if leased is None:
            return {"lease": None}
        return {
            "lease": LeaseView(
                job_id=leased.job_id,
                worker_id=leased.worker_id,
                token=leased.token,
                expires_at=leased.expires_at,
                heartbeat_at=leased.heartbeat_at,
                spec=JobSpec.model_validate(job_spec(leased)),
            ).model_dump()
        }

    @app.post("/v1/leases/{job_id}/heartbeat", dependencies=[Depends(auth)])
    def heartbeat(job_id: str, ack: LeaseAck) -> dict[str, bool]:
        return {"ok": coordinator.heartbeat(job_id, ack.worker_id, ack.token)}

    @app.post("/v1/leases/{job_id}/complete", dependencies=[Depends(auth)])
    def complete(job_id: str, request: CompleteRequest) -> JSONResponse:
        job = coordinator.job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="job не найден")
        digest = hashlib.sha256(request.content.encode()).hexdigest()
        if not hmac.compare_digest(digest, request.content_sha256):
            raise HTTPException(status_code=422, detail="content_sha256 не совпадает")
        store_artifact(job.inputs_hash, request.content, job.step, root=artifact_root)
        if not coordinator.complete(job_id, request.worker_id, request.token):
            raise HTTPException(status_code=409, detail="lease потерян/просрочен")
        return JSONResponse({"ok": True, "content_sha256": digest})

    @app.post("/v1/leases/{job_id}/park", dependencies=[Depends(auth)])
    def park(job_id: str, action: JobAction) -> dict[str, bool]:
        return {"ok": coordinator.park(job_id, action.reason, action.worker_id, action.token)}

    @app.post("/v1/leases/{job_id}/fail", dependencies=[Depends(auth)])
    def fail(job_id: str, action: JobAction) -> dict[str, bool]:
        return {"ok": coordinator.fail(job_id, action.worker_id, action.token)}

    @app.get("/v1/jobs/{job_id}", dependencies=[Depends(auth)])
    def job(job_id: str) -> dict[str, Any]:
        found = coordinator.job(job_id)
        if found is None:
            raise HTTPException(status_code=404, detail="job не найден")
        return {
            "job_id": found.job_id,
            "step": found.step,
            "state": found.state,
            "attempts": found.attempts,
            "park_reason": found.park_reason,
            "cache_key": found.inputs_hash,
        }

    @app.get("/v1/artifacts/{cache_key}", dependencies=[Depends(auth)])
    def artifact(cache_key: str) -> dict[str, str]:
        hit = load_artifact(cache_key, root=artifact_root)
        if hit is None:
            raise HTTPException(status_code=404, detail="артефакт не найден")
        content, content_hash = hit
        return {"content": content, "content_sha256": content_hash}

    return app


def app_from_env() -> FastAPI:
    """CLI-точка: состояние/токен из env RADAR_REMOTE_TOKEN и RADAR_QUEUE_DB."""
    import os

    from radar.paths import data_dir

    token = os.environ.get("RADAR_REMOTE_TOKEN", "")
    db = Path(os.environ.get("RADAR_QUEUE_DB", data_dir() / "artifacts" / "queue.db"))
    return create_app(Coordinator(db), token)
