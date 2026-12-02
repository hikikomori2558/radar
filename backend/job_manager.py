"""Background job manager: asyncio orchestration + CPU process pool + WS hub.

Heavy pipeline stages run as asyncio tasks inside the server process; the
CPU-bound kernels (whole-genome alignment, pan-genome clustering, protein
assembly) are dispatched to a ProcessPoolExecutor. Because every stage
persists to SQLite, closing the browser tab or dropping the SSH tunnel never
kills an analysis — on reconnect the UI reads the full job state back.
"""
from __future__ import annotations

import asyncio
import inspect
import json
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional

from . import database as db
from .config import Settings

import psutil


class ProgressReporter:
    """Passed into pipeline coroutines; updates DB and pushes WS frames."""

    def __init__(self, manager: "JobManager", job_id: int):
        self.manager = manager
        self.job_id = job_id
        self._last_broadcast = 0.0

    async def stage(self, name: str, progress: Optional[float] = None, message: str = "") -> None:
        with db.get_db(self.manager.db_path) as conn:
            db.update_job(conn, self.job_id, stage=name, progress=progress, message=message)
        await self._broadcast()

    async def progress(self, progress: float, message: str = "", throttle: float = 0.6) -> None:
        with db.get_db(self.manager.db_path) as conn:
            db.update_job(conn, self.job_id, progress=progress, message=message)
        now = time.monotonic()
        if now - self._last_broadcast >= throttle:
            self._last_broadcast = now
            await self._broadcast()

    async def log(self, message: str, level: str = "info") -> None:
        with db.get_db(self.manager.db_path) as conn:
            db.log_job(conn, self.job_id, level, message)
        await self.manager.broadcast({"type": "log", "job_id": self.job_id,
                                      "level": level, "message": message[:1000]})

    def log_sync(self, message: str, level: str = "info") -> None:
        """For code running inside worker callbacks without an event loop."""
        with db.get_db(self.manager.db_path) as conn:
            db.log_job(conn, self.job_id, level, message)
        self.manager.broadcast_nowait({"type": "log", "job_id": self.job_id,
                                       "level": level, "message": message[:1000]})

    async def _broadcast(self) -> None:
        await self.manager.broadcast_job(self.job_id)


class JobManager:
    def __init__(self, settings: Settings, db_path: Path):
        self.settings = settings
        self.db_path = db_path
        self.pool: Optional[ProcessPoolExecutor] = None
        self.tasks: Dict[int, asyncio.Task] = {}
        self.controls: Dict[int, Dict[str, asyncio.Event]] = {}
        self.ws_queues: List[asyncio.Queue] = []
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------------ pool
    def start(self) -> None:
        if self.pool is None:
            self.pool = ProcessPoolExecutor(max_workers=self.settings.workers,
                                            max_tasks_per_child=32)

    async def stop(self) -> None:
        for job_id, task in list(self.tasks.items()):
            task.cancel()
        if self.pool is not None:
            self.pool.shutdown(cancel_futures=True)
            self.pool = None

    async def run_cpu(self, fn: Callable, *args: Any) -> Any:
        """Run a picklable top-level function in the process pool."""
        if self.pool is None:
            self.start()
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self.pool, fn, *args)

    # ----------------------------------------------------------------- jobs
    async def submit(self, jtype: str, label: str, params: dict,
                     runner: Callable[[ProgressReporter, dict], Awaitable[Any]]) -> int:
        with db.get_db(self.db_path) as conn:
            job_id = db.create_job(conn, jtype, label, params)
        reporter = ProgressReporter(self, job_id)
        ctl = {"cancel": asyncio.Event(), "pause": asyncio.Event()}
        ctl["pause"].set()  # jobs start in the RUNNING (not paused) state
        self.controls[job_id] = ctl
        task = asyncio.create_task(self._run_job(job_id, jtype, label, params, runner, reporter))
        self.tasks[job_id] = task
        await self.broadcast_job(job_id)
        return job_id

    async def _run_job(self, job_id: int, jtype: str, label: str, params: dict,
                       runner: Callable, reporter: ProgressReporter) -> None:
        with db.get_db(self.db_path) as conn:
            db.update_job(conn, job_id, status="running", progress=0,
                          message="starting", stage="init")
        try:
            result = await runner(reporter, params)
            if self.controls.get(job_id, {}).get("cancel").is_set():
                with db.get_db(self.db_path) as conn:
                    db.update_job(conn, job_id, status="cancelled", message="cancelled by user")
            else:
                with db.get_db(self.db_path) as conn:
                    db.update_job(conn, job_id, status="completed", progress=100,
                                  message="completed", result=result or {})
            await reporter.log(f"{jtype} '{label}' completed", "info")
        except asyncio.CancelledError:
            with db.get_db(self.db_path) as conn:
                db.update_job(conn, job_id, status="cancelled", message="cancelled")
        except JobCancelled:
            with db.get_db(self.db_path) as conn:
                db.update_job(conn, job_id, status="cancelled", message="cancelled by user")
        except Exception as exc:  # noqa: BLE001 — surface any pipeline failure to UI
            import traceback
            tb = traceback.format_exc(limit=12)
            with db.get_db(self.db_path) as conn:
                db.update_job(conn, job_id, status="failed", message=f"{type(exc).__name__}: {exc}")
                db.log_job(conn, job_id, "error", tb)
            await self.broadcast({"type": "log", "job_id": job_id, "level": "error",
                                  "message": tb[-1500:]})
        finally:
            self.tasks.pop(job_id, None)
            self.controls.pop(job_id, None)
            await self.broadcast_job(job_id)

    # --------------------------------------------------------- cooperative ctl
    def request_cancel(self, job_id: int) -> bool:
        ctl = self.controls.get(job_id)
        task = self.tasks.get(job_id)
        if ctl is None:
            return False
        ctl["cancel"].set()
        ctl["pause"].set()  # release any pause wait so cancel can propagate
        if task is not None:
            task.cancel()
        return True

    def request_pause(self, job_id: int) -> bool:
        ctl = self.controls.get(job_id)
        if ctl is None:
            return False
        with db.get_db(self.db_path) as conn:
            db.update_job(conn, job_id, status="paused", message="paused by user")
        ctl["pause"].clear()
        return True

    def request_resume(self, job_id: int) -> bool:
        ctl = self.controls.get(job_id)
        if ctl is None:
            return False
        with db.get_db(self.db_path) as conn:
            db.update_job(conn, job_id, status="running", message="resumed")
        ctl["pause"].set()
        return True

    async def checkpoint(self, reporter: ProgressReporter) -> None:
        """Call from pipelines between strain-level work units."""
        job_id = reporter.job_id
        ctl = self.controls.get(job_id)
        if ctl is None:
            return
        if ctl["cancel"].is_set():
            raise JobCancelled()
        while not ctl["pause"].is_set() and not ctl["cancel"].is_set():
            await asyncio.sleep(0.5)
        if ctl["cancel"].is_set():
            raise JobCancelled()

    # ------------------------------------------------------------ websocket
    async def register_ws(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=512)
        self.ws_queues.append(q)
        return q

    def unregister_ws(self, q: asyncio.Queue) -> None:
        if q in self.ws_queues:
            self.ws_queues.remove(q)

    async def broadcast(self, payload: dict) -> None:
        for q in list(self.ws_queues):
            try:
                q.put_nowait(payload)
            except asyncio.QueueFull:
                pass  # slow consumer: drop frame, next snapshot will resync

    def broadcast_nowait(self, payload: dict) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        if loop.is_running():
            loop.create_task(self.broadcast(payload))

    async def broadcast_job(self, job_id: int) -> None:
        with db.get_db(self.db_path) as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if row is not None:
            await self.broadcast({"type": "job_update", "job": db.row_to_dict(row)})

    async def broadcast_snapshot(self) -> None:
        jobs = self.list_jobs()
        await self.broadcast({"type": "snapshot", "jobs": jobs})

    # ------------------------------------------------------------- queries
    def list_jobs(self, limit: int = 100) -> List[dict]:
        with db.get_db(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM jobs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return db.rows_to_dicts(rows)

    def get_job(self, job_id: int) -> Optional[dict]:
        with db.get_db(self.db_path) as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            if row is None:
                return None
            out = db.row_to_dict(row)
            logs = conn.execute(
                "SELECT ts, level, message FROM job_logs WHERE job_id=? ORDER BY id "
                "DESC LIMIT 300", (job_id,)).fetchall()
            out["logs"] = list(reversed(db.rows_to_dicts(logs)))
        # result is stored as JSON TEXT — hand the client a real object
        if isinstance(out.get("result"), str) and out["result"]:
            try:
                out["result"] = json.loads(out["result"])
            except json.JSONDecodeError:
                pass
        return out

    # --------------------------------------------------------- system health
    def system_health(self) -> dict:
        vm = psutil.virtual_memory()
        disk = psutil.disk_usage(str(self.settings.data_dir))
        cpu_pct = psutil.cpu_percent(interval=0.4)
        tools = detect_tools()
        active = sum(1 for t in self.tasks.values() if not t.done())
        return {
            "cpu_pct": round(cpu_pct, 1),
            "cpu_count": psutil.cpu_count(),
            "ram_pct": round(vm.percent, 1),
            "ram_used_gb": round(vm.used / 1e9, 2),
            "ram_total_gb": round(vm.total / 1e9, 2),
            "disk_free_gb": round(disk.free / 1e9, 2),
            "disk_total_gb": round(disk.total / 1e9, 2),
            "disk_pct": round(100 * disk.used / disk.total, 1),
            "data_dir": str(self.settings.data_dir),
            "tools": tools,
            "active_engines": {k: v["engine"] for k, v in tools.items()},
            "workers": {"pool": self.settings.workers,
                        "active_jobs": active,
                        "queued": sum(1 for j in self.list_jobs(50)
                                      if j["status"] == "queued")},
            "loadavg": [round(x, 2) for x in psutil.getloadavg()],
        }


class JobCancelled(Exception):
    """Raised internally when a user cancels a running job."""


_TOOL_CACHE: Dict[str, dict] = {}
_TOOL_CACHE_TS = 0.0


def detect_tools(force: bool = False) -> Dict[str, dict]:
    """Detect optional external genomics utilities on PATH (auto-cached)."""
    import shutil as _shutil
    global _TOOL_CACHE, _TOOL_CACHE_TS
    now = time.time()
    if not force and _TOOL_CACHE and now - _TOOL_CACHE_TS < 60:
        return _TOOL_CACHE
    out: Dict[str, dict] = {}
    for name in ("bcftools", "samtools", "tabix", "vep"):
        path = _shutil.which(name)
        out[name] = {"available": bool(path), "path": path or "",
                     "engine": path or "builtin (pure Python + NumPy)"}
    _TOOL_CACHE, _TOOL_CACHE_TS = out, now
    return out
