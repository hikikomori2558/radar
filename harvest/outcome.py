"""Единый результат коллектора источника: статус, записи, причина — для манифеста."""

from __future__ import annotations

from dataclasses import dataclass

from contracts.snapshot import SourceRecord, SourceStatus


@dataclass(frozen=True)
class CollectorOutcome:
    """Итог сбора одного источника; status отражает ФАКТ, а не желание."""

    source_id: str
    status: SourceStatus
    records: list[SourceRecord]
    note: str = ""

    @property
    def count(self) -> int:
        return len(self.records)
