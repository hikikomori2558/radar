"""Отчёт harvest-прогона: статусы источников, счётчики, ошибки — машинно и для человека.

Никакой подделки: источник либо ответил (``ok``), либо частично (``partial``),
либо недоступен (``unavailable``) с причиной. Отчёт пишется атомарно и
используется и в CI-канарейке, и в каждом боевом сборе.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from radar.provenance.atomic import atomic_write_json

from harvest.store import now_iso


@dataclass
class SourceReport:
    """Счётчики одного источника (страницы/записи/ошибки/капчи/ретраи/латентность)."""

    source: str
    status: str = "ok"  # ok | partial | unavailable
    pages: int = 0
    records: int = 0
    errors: int = 0
    captchas: int = 0
    retries: int = 0
    blocked: int = 0
    latency_ms: int = 0
    note: str = ""
    error: str = ""

    def observe(
        self,
        *,
        pages: int = 0,
        records: int = 0,
        errors: int = 0,
        captchas: int = 0,
        retries: int = 0,
        blocked: int = 0,
        latency_ms: int = 0,
    ) -> None:
        self.pages += pages
        self.records += records
        self.errors += errors
        self.captchas += captchas
        self.retries += retries
        self.blocked += blocked
        self.latency_ms += latency_ms

    def as_dict(self) -> dict[str, object]:
        return {
            "source": self.source,
            "status": self.status,
            "pages": self.pages,
            "records": self.records,
            "errors": self.errors,
            "captchas": self.captchas,
            "retries": self.retries,
            "blocked": self.blocked,
            "latency_ms": self.latency_ms,
            "note": self.note,
            "error": self.error,
        }


@dataclass
class HarvestReport:
    """Отчёт всего прогона: старт/финиш, источники, свободные метаданные."""

    started_at: str = field(default_factory=now_iso)
    finished_at: str | None = None
    sources: dict[str, SourceReport] = field(default_factory=dict)
    meta: dict[str, object] = field(default_factory=dict)

    def source(self, name: str) -> SourceReport:
        return self.sources.setdefault(name, SourceReport(source=name))

    def finish(self) -> None:
        self.finished_at = now_iso()

    def summary(self) -> str:
        parts = []
        for name in sorted(self.sources):
            item = self.sources[name]
            parts.append(
                f"{name}: {item.status} (страниц {item.pages}, записей {item.records}, "
                f"ошибок {item.errors}, капч {item.captchas})"
            )
        return "; ".join(parts) if parts else "источников нет"

    def as_dict(self) -> dict[str, object]:
        return {
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "sources": [self.sources[name].as_dict() for name in sorted(self.sources)],
            "meta": dict(sorted(self.meta.items())),
        }

    def write(self, path: str | Path) -> None:
        """Атомарно записать JSON-отчёт."""
        atomic_write_json(Path(path), self.as_dict())
