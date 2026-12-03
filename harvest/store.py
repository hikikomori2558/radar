"""Content-addressed хранилище сырья + состояние обхода (SQLite). БЕЗ сети.

Зачем: повторный разбор всегда идёт из сохранённых байтов (детерминизм П9), а
прерванный обход продолжается с места остановки. Сырьё адресуется sha256:
``<root>/<source>/<sha256>.<ext>``; индекс URL → etag/статус/следующая попытка.

Секреты/прокси сюда не попадают. БД — отдельный файл, WAL, атомарные операции.
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS pages (
    url            TEXT PRIMARY KEY,
    source         TEXT NOT NULL,
    status         INTEGER NOT NULL DEFAULT 0,
    etag           TEXT,
    last_modified  TEXT,
    content_sha256 TEXT,
    fetched_at     TEXT,
    attempts       INTEGER NOT NULL DEFAULT 0,
    next_retry     TEXT,
    error          TEXT
);
CREATE INDEX IF NOT EXISTS pages_source ON pages(source);
"""


def now_iso() -> str:
    """UTC-время в ISO (секунды) — единый формат состояния и отчётов."""
    return datetime.now(UTC).isoformat(timespec="seconds")


def sha256_bytes(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _atomic_write_bytes(path: Path, content: bytes) -> None:
    """tmp → fsync → rename (П11: не оставляем половину файла)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)


@dataclass(frozen=True)
class PageState:
    """Состояние одной страницы: условный GET, счётчик попыток, backoff, последняя ошибка."""

    url: str
    source: str
    status: int = 0
    etag: str | None = None
    last_modified: str | None = None
    content_sha256: str | None = None
    fetched_at: str | None = None
    attempts: int = 0
    next_retry: str | None = None
    error: str | None = None


class RawStore:
    """Сырьё по sha256 + SQLite-индекс URL. Все методы, кроме диска, без побочных эффектов."""

    def __init__(self, root: str | Path, *, index_path: str | Path | None = None) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.index_path = Path(index_path) if index_path else self.root / "index.sqlite"
        with self._connect() as con:
            con.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.index_path, timeout=30)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA journal_mode=WAL")
        return con

    def put(self, source: str, content: bytes, *, ext: str = "html") -> str:
        """Сохранить байты (идемпотентно), вернуть sha256."""
        digest = sha256_bytes(content)
        target = self.root / source / f"{digest}.{ext}"
        if not target.exists():
            _atomic_write_bytes(target, content)
        return digest

    def get(self, source: str, digest: str, *, ext: str = "html") -> bytes:
        """Прочитать сырьё по (source, sha256); отсутствие — FileNotFoundError."""
        return (self.root / source / f"{digest}.{ext}").read_bytes()

    def state(self, url: str) -> PageState | None:
        with self._connect() as con:
            row = con.execute("SELECT * FROM pages WHERE url = ?", (url,)).fetchone()
        if row is None:
            return None
        return PageState(**dict(row))

    def save_state(self, state: PageState) -> None:
        """UPSERT состояния страницы (после каждой попытки)."""
        with self._connect() as con:
            con.execute(
                """
                INSERT INTO pages (url, source, status, etag, last_modified, content_sha256,
                                   fetched_at, attempts, next_retry, error)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(url) DO UPDATE SET
                    source=excluded.source, status=excluded.status, etag=excluded.etag,
                    last_modified=excluded.last_modified, content_sha256=excluded.content_sha256,
                    fetched_at=excluded.fetched_at, attempts=excluded.attempts,
                    next_retry=excluded.next_retry, error=excluded.error
                """,
                (
                    state.url,
                    state.source,
                    state.status,
                    state.etag,
                    state.last_modified,
                    state.content_sha256,
                    state.fetched_at,
                    state.attempts,
                    state.next_retry,
                    state.error,
                ),
            )

    def pending(self, source: str, *, limit: int = 100) -> list[PageState]:
        """Страницы к повтору: next_retry пуст/просрочен, сортировка стабильная."""
        with self._connect() as con:
            rows = con.execute(
                """
                SELECT * FROM pages
                WHERE source = ? AND (next_retry IS NULL OR next_retry <= ?)
                ORDER BY next_retry IS NOT NULL, url
                LIMIT ?
                """,
                (source, now_iso(), limit),
            ).fetchall()
        return [PageState(**dict(row)) for row in rows]
