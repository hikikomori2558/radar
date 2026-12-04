"""HTTP-воркер: тянет шаг по lease, исполняет allowlist-функцию, отдаёт артефакт."""

from __future__ import annotations

import hashlib
import threading
import time
from pathlib import Path
from typing import Any

from radar.orchestrator.remote_client import RemoteClient
from radar.orchestrator.remote_protocol import JobSpec
from radar.pipeline_steps import STEPS, StepContext


class RemoteWorker:
    def __init__(
        self,
        client: RemoteClient,
        worker_id: str,
        capabilities: list[str],
        *,
        heartbeat_interval: float = 10.0,
        context_defaults: dict[str, Any] | None = None,
    ) -> None:
        self.client = client
        self.worker_id = worker_id
        self.capabilities = capabilities
        self.heartbeat_interval = heartbeat_interval
        self.context_defaults = context_defaults or {}

    def _context(self, payload: dict[str, Any]) -> StepContext:
        data = {**self.context_defaults, **payload}
        data.setdefault("out_dir", Path("data/run/remote-worker"))
        return StepContext(**data)

    def _heartbeat_loop(self, job_id: str, token: str, stop: threading.Event) -> None:
        while not stop.wait(self.heartbeat_interval):
            try:
                self.client.heartbeat(job_id, self.worker_id, token)
            except Exception:
                return

    def run_once(self, run_id: str | None = None) -> bool:
        leased = self.client.lease(self.worker_id, self.capabilities, run_id)
        if leased is None:
            return False
        job_id = str(leased["job_id"])
        token = str(leased["token"])
        spec = JobSpec.model_validate(leased["spec"])
        if spec.step not in STEPS:
            self.client.fail(job_id, self.worker_id, token, f"шаг вне allowlist: {spec.step}")
            return True
        stop = threading.Event()
        beat = threading.Thread(target=self._heartbeat_loop, args=(job_id, token, stop), daemon=True)
        beat.start()
        try:
            content = STEPS[spec.step](spec.deps, self._context(spec.ctx))
            digest = hashlib.sha256(content.encode()).hexdigest()
            self.client.complete(job_id, self.worker_id, token, content, digest)
        except Exception as exc:  # ошибка шага должна быть видна координатору
            reason = f"{type(exc).__name__}: {exc}"
            try:
                if type(exc).__name__ in ("ReferenceUnavailableError", "AdapterError", "FetchError"):
                    self.client.park(job_id, self.worker_id, token, reason)
                else:
                    self.client.fail(job_id, self.worker_id, token, reason)
            except Exception:  # noqa: S110 — координатор уже получил fail/park
                pass
        finally:
            stop.set()
            beat.join(timeout=1)
        return True

    def run_forever(self, run_id: str | None = None, poll: float = 0.02, stop: threading.Event | None = None) -> None:
        while stop is None or not stop.is_set():
            if not self.run_once(run_id):
                time.sleep(poll)
