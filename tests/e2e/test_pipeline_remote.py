"""Real HTTP Remote: run_pipeline executor=remote даёт те же хэши, что local."""

from __future__ import annotations

import threading
from pathlib import Path

from fastapi.testclient import TestClient
from radar.ingest.fixtures import SNAPSHOT_A, SNAPSHOT_B, snapshot_a, snapshot_b
from radar.ingest.loader import write_snapshot
from radar.orchestrator.coordinator_http import create_app
from radar.orchestrator.queue import Coordinator
from radar.orchestrator.remote_client import RemoteClient
from radar.orchestrator.worker import RemoteWorker
from radar.pipeline import run_pipeline

TOKEN = "remote-test"


def test_remote_pipeline_matches_local(tmp_path: Path, monkeypatch) -> None:
    snap = tmp_path / "snap"
    write_snapshot(snap / SNAPSHOT_A, *snapshot_a())
    write_snapshot(snap / SNAPSHOT_B, *snapshot_b())
    coord = Coordinator(tmp_path / "queue.db", lease_ttl=30)
    app = create_app(coord, TOKEN, tmp_path / "coord-artifacts")
    http = TestClient(app)
    client = RemoteClient(token=TOKEN, client=http)
    worker_client = RemoteClient(token=TOKEN, client=TestClient(app))
    worker = RemoteWorker(worker_client, "w1", ["cpu", "io"], heartbeat_interval=1)
    stop = threading.Event()
    thread = threading.Thread(target=worker.run_forever, kwargs={"run_id": "remote-1", "stop": stop}, daemon=True)
    try:
        monkeypatch.setenv("RADAR_HOME", str(tmp_path / "local-home"))
        (tmp_path / "local-home").mkdir()
        (tmp_path / "local-home" / "pyproject.toml").write_text("", encoding="utf-8")
        local = run_pipeline(snap / SNAPSHOT_A, snap / SNAPSHOT_B, out_dir=tmp_path / "local", run_id="local-1")
        monkeypatch.setenv("RADAR_HOME", str(tmp_path / "remote-home"))
        (tmp_path / "remote-home").mkdir()
        (tmp_path / "remote-home" / "pyproject.toml").write_text("", encoding="utf-8")
        thread.start()
        remote = run_pipeline(
            snap / SNAPSHOT_A,
            snap / SNAPSHOT_B,
            out_dir=tmp_path / "remote",
            run_id="remote-1",
            executor="remote",
            remote_client=client,
            remote_timeout=120,
        )
        assert remote.artifacts == local.artifacts
        assert remote.recomputed  # шаги реально исполнены, а не взяты из локального кэша
    finally:
        stop.set()
        thread.join(timeout=2)
        coord.close()


def test_remote_without_client_is_error(tmp_path: Path) -> None:
    import pytest
    from radar.pipeline import PipelineError

    snap = tmp_path / "snap"
    write_snapshot(snap / SNAPSHOT_A, *snapshot_a())
    write_snapshot(snap / SNAPSHOT_B, *snapshot_b())
    with pytest.raises(PipelineError, match="remote_client"):
        run_pipeline(snap / SNAPSHOT_A, snap / SNAPSHOT_B, out_dir=tmp_path / "out", executor="remote")
