"""Очередь и leases (МП §10.1): SQLite WAL ТОЛЬКО на координаторе.

- Lease с TTL и heartbeat; повторная выдача по истечении.
- Ошибка «не моя вина» (источник недоступен) → parked с причиной, не тихий retry.
- Два координатора на одном файле невозможны: эксклюзивный lock-файл (PID).
"""

from __future__ import annotations

import fcntl
import json
import os
import sqlite3
import time
import uuid
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from pathlib import Path

QUEUE_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    job_id TEXT PRIMARY KEY,
    step TEXT NOT NULL,
    inputs_hash TEXT NOT NULL,
    requires TEXT NOT NULL,
    run_id TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL DEFAULT 'queued',
    attempts INTEGER NOT NULL DEFAULT 0,
    park_reason TEXT,
    created_at REAL NOT NULL,
    payload TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS leases (
    job_id TEXT PRIMARY KEY,
    worker_id TEXT NOT NULL,
    token TEXT NOT NULL,
    expires_at REAL NOT NULL,
    heartbeat_at REAL NOT NULL
);
"""


class CoordinatorLockedError(RuntimeError):
    """Второй координатор на том же состоянии — запрещено (МП §10.1)."""


@dataclass
class Job:
    job_id: str
    step: str
    inputs_hash: str
    requires: list[str]
    state: str
    attempts: int
    park_reason: str | None
    payload: dict[str, object]


@dataclass
class Lease:
    job_id: str
    worker_id: str
    token: str
    expires_at: float
    heartbeat_at: float
    payload: dict[str, object] = dataclass_field(default_factory=dict)


class Coordinator:
    """Очередь задач и leases. Один процесс-координатор на файл состояния."""

    def __init__(self, db_path: str | Path | None = None, lease_ttl: float = 60.0) -> None:
        """Путь состояния — параметр; по умолчанию data/artifacts от корня (F7.6: не cwd)."""
        if db_path is None:
            from radar.paths import data_dir

            db_path = data_dir() / "artifacts" / "queue.db"
        self.db_path = Path(db_path)
        self.lease_ttl = lease_ttl
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock_path = self.db_path.with_suffix(self.db_path.suffix + ".lock")
        self._lock_fd = os.open(self._lock_path, os.O_CREAT | os.O_RDWR)
        try:
            fcntl.flock(self._lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as e:
            os.close(self._lock_fd)
            raise CoordinatorLockedError(f"координатор уже работает: {self._lock_path}") from e
        # PID-запись (П11: идентификация по PID/lock-файлу, не pgrep -f)
        os.write(self._lock_fd, f"pid={os.getpid()}\n".encode())
        self.conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(QUEUE_SCHEMA)
        columns = {row[1] for row in self.conn.execute("PRAGMA table_info(jobs)").fetchall()}
        if "payload" not in columns:
            self.conn.execute("ALTER TABLE jobs ADD COLUMN payload TEXT NOT NULL DEFAULT '{}'")
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()
        fcntl.flock(self._lock_fd, fcntl.LOCK_UN)
        os.close(self._lock_fd)
        self._lock_path.unlink(missing_ok=True)

    def enqueue(  # noqa: PLR0917
        self,
        step: str,
        inputs_hash: str,
        requires: list[str],
        job_id: str | None = None,
        run_id: str = "",
        payload: dict[str, object] | None = None,
    ) -> str:
        """Задача с run_id; выдача потом — только задачам ЭТОГО прогона (F7.4)."""
        jid = job_id or f"job-{step}-{inputs_hash[:12]}"
        self.conn.execute(
            "INSERT OR REPLACE INTO jobs"
            " (job_id, step, inputs_hash, requires, run_id, state, attempts, created_at, payload)"
            " VALUES (?, ?, ?, ?, ?, 'queued', 0, ?, ?)",
            (jid, step, inputs_hash, json.dumps(sorted(requires)), run_id, time.time(), json.dumps(payload or {})),
        )
        self.conn.commit()
        return jid

    def _refresh_leases(self) -> None:
        """Истёкшие leases освобождаются: job возвращается в queued (переиздаётся)."""
        now = time.time()
        expired = self.conn.execute("SELECT job_id FROM leases WHERE expires_at < ?", (now,)).fetchall()
        for (jid,) in expired:
            self.conn.execute("DELETE FROM leases WHERE job_id = ?", (jid,))
            self.conn.execute("UPDATE jobs SET state = 'queued' WHERE job_id = ? AND state = 'leased'", (jid,))
        if expired:
            self.conn.commit()

    def lease_next(
        self, worker_id: str, capabilities: list[str], *, run_id: str | None = None, job_id: str | None = None
    ) -> Lease | None:
        """Выдать задачу: по запрошенному job_id либо по (run_id, capability) — не «первую в очереди».

        Чужой run_id воркеру не выдаётся;Capability-роутинг обязателен. Токен — uuid4 (F7.4).
        """
        self._refresh_leases()
        caps = set(capabilities)
        query = "SELECT job_id, step, inputs_hash, requires, run_id, payload FROM jobs WHERE state = 'queued'"
        params: list[str] = []
        if job_id is not None:
            query += " AND job_id = ?"
            params.append(job_id)
        elif run_id is not None:
            query += " AND run_id = ?"
            params.append(run_id)
        query += " ORDER BY created_at, job_id"
        for jid, _step, _inputs_hash, requires_json, _job_run_id, payload_json in self.conn.execute(
            query, params
        ).fetchall():
            needed = set(json.loads(requires_json))
            if not needed.issubset(caps):
                continue
            token = uuid.uuid4().hex
            now = time.time()
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                cur = self.conn.execute(
                    "UPDATE jobs SET state = 'leased', attempts = attempts + 1 WHERE job_id = ? AND state = 'queued'",
                    (jid,),
                )
                if cur.rowcount != 1:
                    self.conn.rollback()
                    continue
                self.conn.execute(
                    "INSERT OR REPLACE INTO leases"
                    " (job_id, worker_id, token, expires_at, heartbeat_at) VALUES (?, ?, ?, ?, ?)",
                    (jid, worker_id, token, now + self.lease_ttl, now),
                )
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                raise
            return Lease(
                job_id=jid,
                worker_id=worker_id,
                token=token,
                expires_at=now + self.lease_ttl,
                heartbeat_at=now,
                payload=json.loads(payload_json or "{}"),
            )
        return None

    def heartbeat(self, job_id: str, worker_id: str, token: str) -> bool:
        """Продление lease; неверный токен → False и НИЧЕГО не меняется (F7.4)."""
        now = time.time()
        cur = self.conn.execute(
            "UPDATE leases SET expires_at = ?, heartbeat_at = ?"
            " WHERE job_id = ? AND worker_id = ? AND token = ? AND expires_at > ?",
            (now + self.lease_ttl, now, job_id, worker_id, token, now),
        )
        self.conn.commit()
        return cur.rowcount == 1

    def complete(self, job_id: str, worker_id: str, token: str) -> bool:
        """Завершение: СНАЧАЛА проверка токена, потом изменение jobs (дефект 3 аудита F7).

        Неверный токен → False; jobs.state не меняется (устаревший воркер не может
        завершить чужой lease).
        """
        now = time.time()
        cur = self.conn.execute(
            "DELETE FROM leases WHERE job_id = ? AND worker_id = ? AND token = ? AND expires_at > ?",
            (job_id, worker_id, token, now),
        )
        if cur.rowcount != 1:
            # идемпотентность: повторная доставка уже завершённой задачи
            state = self.conn.execute("SELECT state FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            self.conn.commit()
            return bool(state and state[0] == "done")
        self.conn.execute("UPDATE jobs SET state = 'done' WHERE job_id = ? AND state = 'leased'", (job_id,))
        self.conn.commit()
        return True

    def _release(self, job_id: str, worker_id: str | None, token: str | None) -> bool:
        """Снять lease; с worker/token — только свой и только действующий."""
        if worker_id is None and token is None:
            self.conn.execute("DELETE FROM leases WHERE job_id = ?", (job_id,))
            return True
        cur = self.conn.execute(
            "DELETE FROM leases WHERE job_id = ? AND worker_id = ? AND token = ? AND expires_at > ?",
            (job_id, worker_id, token, time.time()),
        )
        return cur.rowcount == 1

    def fail(self, job_id: str, worker_id: str | None = None, token: str | None = None) -> bool:
        if not self._release(job_id, worker_id, token):
            self.conn.commit()
            return False
        self.conn.execute("UPDATE jobs SET state = 'failed' WHERE job_id = ?", (job_id,))
        self.conn.commit()
        return True

    def park(self, job_id: str, reason: str, worker_id: str | None = None, token: str | None = None) -> bool:
        """«Не моя вина» (источник недоступен) — парковка с причиной, не тихий retry (МЗ)."""
        if not self._release(job_id, worker_id, token):
            self.conn.commit()
            return False
        self.conn.execute("UPDATE jobs SET state = 'parked', park_reason = ? WHERE job_id = ?", (reason, job_id))
        self.conn.commit()
        return True

    def lease(self, job_id: str) -> Lease | None:
        """Текущий lease задачи (для проверки продления без таймеров)."""
        row = self.conn.execute(
            "SELECT job_id, worker_id, token, expires_at, heartbeat_at FROM leases WHERE job_id = ?",
            (job_id,),
        ).fetchone()
        if row is None:
            return None
        return Lease(row[0], row[1], row[2], row[3], row[4])

    def job(self, job_id: str) -> Job | None:
        row = self.conn.execute(
            "SELECT job_id, step, inputs_hash, requires, state, attempts, park_reason, payload"
            " FROM jobs WHERE job_id = ?",
            (job_id,),
        ).fetchone()
        if row is None:
            return None
        return Job(row[0], row[1], row[2], json.loads(row[3]), row[4], row[5], row[6], json.loads(row[7] or "{}"))

    def jobs(self, state: str | None = None) -> list[Job]:
        q = "SELECT job_id, step, inputs_hash, requires, state, attempts, park_reason, payload FROM jobs"
        rows = self.conn.execute(q + (" WHERE state = ?" if state else ""), (state,) if state else ()).fetchall()
        return [Job(r[0], r[1], r[2], json.loads(r[3]), r[4], r[5], r[6], json.loads(r[7] or "{}")) for r in rows]
