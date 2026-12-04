"""Real HTTP Remote: координатор, leases, токены, атомарность, артефакты (in-process ASGI)."""

from __future__ import annotations

import hashlib
import time
from pathlib import Path

from fastapi.testclient import TestClient
from radar.orchestrator.coordinator_http import create_app
from radar.orchestrator.queue import Coordinator
from radar.orchestrator.remote_protocol import JobSpec

TOKEN = "test-token"
HEADERS = {"Authorization": f"Bearer {TOKEN}"}


def _app(tmp_path: Path, ttl: float = 60.0) -> tuple[TestClient, Coordinator, Path]:
    coord = Coordinator(tmp_path / "queue.db", lease_ttl=ttl)
    artifacts = tmp_path / "artifacts"
    return TestClient(create_app(coord, TOKEN, artifacts)), coord, artifacts


def _spec(**kw: object) -> JobSpec:
    base = {
        "job_id": "job-1",
        "run_id": "r1",
        "step": "calc",
        "cache_key": "a" * 64,
        "deps": {"evidence": {"grade": "A"}},
        "ctx": {"from_dir": "A", "to_dir": "B"},
        "requires": ["cpu"],
    }
    base.update(kw)
    return JobSpec(**base)


def test_lease_complete_and_artifact_download(tmp_path: Path) -> None:
    client, coord, _artifacts = _app(tmp_path)
    try:
        assert client.post("/v1/jobs", json=_spec().model_dump(), headers=HEADERS).status_code == 200
        lease = client.post(
            "/v1/leases", json={"worker_id": "w1", "capabilities": ["cpu"], "run_id": "r1"}, headers=HEADERS
        ).json()["lease"]
        assert lease["spec"]["step"] == "calc" and lease["spec"]["deps"]["evidence"]["grade"] == "A"
        token = lease["token"]
        content = '{"ok":1}'
        digest = hashlib.sha256(content.encode()).hexdigest()
        done = client.post(
            f"/v1/leases/{lease['job_id']}/complete",
            json={"worker_id": "w1", "token": token, "content": content, "content_sha256": digest},
            headers=HEADERS,
        )
        assert done.status_code == 200 and done.json()["ok"] is True
        artifact = client.get(f"/v1/artifacts/{_spec().cache_key}", headers=HEADERS)
        assert artifact.status_code == 200 and artifact.json()["content"] == content
        # повторная доставка завершённой задачи идемпотентна
        again = client.post(
            f"/v1/leases/{lease['job_id']}/complete",
            json={"worker_id": "w1", "token": token, "content": content, "content_sha256": digest},
            headers=HEADERS,
        )
        assert again.status_code == 200
    finally:
        coord.close()


def test_capability_run_and_token_guards(tmp_path: Path) -> None:
    client, coord, _artifacts = _app(tmp_path)
    try:
        client.post("/v1/jobs", json=_spec(requires=["accel"]).model_dump(), headers=HEADERS)
        no_cap = client.post(
            "/v1/leases", json={"worker_id": "w1", "capabilities": ["cpu"], "run_id": "r1"}, headers=HEADERS
        ).json()
        assert no_cap["lease"] is None
        foreign = client.post(
            "/v1/leases", json={"worker_id": "w1", "capabilities": ["accel"], "run_id": "other"}, headers=HEADERS
        ).json()
        assert foreign["lease"] is None
        assert client.post("/v1/leases", json={"worker_id": "w1", "capabilities": []}).status_code == 401
        bad = client.post(
            "/v1/leases",
            json={"worker_id": "w1", "capabilities": ["accel"], "run_id": "r1"},
            headers={"Authorization": "Bearer wrong"},
        )
        assert bad.status_code == 401
    finally:
        coord.close()


def test_double_lease_and_expired_token(tmp_path: Path) -> None:
    client, coord, _artifacts = _app(tmp_path, ttl=0.01)
    try:
        client.post("/v1/jobs", json=_spec().model_dump(), headers=HEADERS)
        first = client.post(
            "/v1/leases", json={"worker_id": "w1", "capabilities": ["cpu"], "run_id": "r1"}, headers=HEADERS
        ).json()["lease"]
        second = client.post(
            "/v1/leases", json={"worker_id": "w2", "capabilities": ["cpu"], "run_id": "r1"}, headers=HEADERS
        ).json()
        assert second["lease"] is None
        time.sleep(0.03)
        hb = client.post(
            f"/v1/leases/{first['job_id']}/heartbeat",
            json={"worker_id": "w1", "token": first["token"]},
            headers=HEADERS,
        ).json()
        assert hb["ok"] is False
        reissued = client.post(
            "/v1/leases", json={"worker_id": "w2", "capabilities": ["cpu"], "run_id": "r1"}, headers=HEADERS
        ).json()["lease"]
        assert reissued["token"] != first["token"]
    finally:
        coord.close()


def test_artifact_hash_mismatch_rejected(tmp_path: Path) -> None:
    client, coord, _artifacts = _app(tmp_path)
    try:
        client.post("/v1/jobs", json=_spec().model_dump(), headers=HEADERS)
        lease = client.post(
            "/v1/leases", json={"worker_id": "w1", "capabilities": ["cpu"], "run_id": "r1"}, headers=HEADERS
        ).json()["lease"]
        bad = client.post(
            f"/v1/leases/{lease['job_id']}/complete",
            json={"worker_id": "w1", "token": lease["token"], "content": "x", "content_sha256": "0" * 64},
            headers=HEADERS,
        )
        assert bad.status_code == 422
    finally:
        coord.close()
