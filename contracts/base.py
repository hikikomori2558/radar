"""Базовые типы: Field со статусами и провенанс (МП §6.1).

Инварианты (проверяются валидаторами и тестами):
- KNOWN без provenance — невалидно;
- CONFLICT требует candidates (все значения, без выбора);
- UNKNOWN / UNAVAILABLE не несут значения;
- три даты (событие / публикация / загрузка) хранятся РАЗДЕЛЬНО и не склеиваются.
"""

from __future__ import annotations

from datetime import date
from enum import StrEnum
from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict, model_validator
from pydantic import Field as PydField

T = TypeVar("T")


class FieldStatus(StrEnum):
    KNOWN = "known"
    UNKNOWN = "unknown"  # источник молчит
    CONFLICT = "conflict"  # источники противоречат — хранить все значения
    UNAVAILABLE = "unavailable"  # источник недоступен / не загружен на as_of


class ProvenanceRef(BaseModel):
    """Ссылка на запись-источник (короткая форма для связей внутри сущностей)."""

    model_config = ConfigDict(extra="forbid")

    source_id: str
    record_locator: str
    snapshot_id: str


class Provenance(BaseModel):
    """Полный провенанс записи.

    ИНВАРИАНТ: event_date / publication_date / ingest_date хранятся раздельно
    и никогда не подменяют друг друга (КС: «требования к проверяемости»).
    """

    model_config = ConfigDict(extra="forbid")

    # реестры: ctgov | jrct | jprn | cde | chictr | fda | purple_book | pmda | nmpa | grls | …
    source_id: str
    source_url: str | None = None
    record_locator: str  # NCT-номер, ID заявки и т.п.
    event_date: date | None = None  # когда событие произошло
    publication_date: date | None = None  # когда опубликовано источником
    ingest_date: date  # когда загружено нами
    raw_sha256: str  # хэш сырой записи
    snapshot_id: str

    @model_validator(mode="after")
    def _sha256_shape(self) -> Provenance:
        if len(self.raw_sha256) != 64 or any(c not in "0123456789abcdef" for c in self.raw_sha256):
            raise ValueError("raw_sha256 обязан быть hex-строкой sha256 длиной 64")
        return self

    @model_validator(mode="after")
    def _chronology(self) -> Provenance:
        """ADR-0005: событие не может быть позже публикации, публикация — позже загрузки.

        Будущий ingest_date относительно астрономического «сейчас» здесь НЕ
        проверяется (недетерминизм запрещён П9); утечку ловит фильтр as_of (C3).
        """
        if (
            self.event_date is not None
            and self.publication_date is not None
            and self.event_date > self.publication_date
        ):
            raise ValueError("event_date не может быть позже publication_date")
        if self.publication_date is not None and self.publication_date > self.ingest_date:
            raise ValueError("publication_date не может быть позже ingest_date")
        if self.event_date is not None and self.event_date > self.ingest_date:
            raise ValueError("event_date не может быть позже ingest_date")
        return self


class Candidate(BaseModel, Generic[T]):
    """Один из конфликтующих вариантов значения (при CONFLICT).

    v2 (FIX F4.9): span-провенанс на ФРАГМЕНТ текста — offset/length/rule_id.
    Никакое извлечение из текста без span-провенанса не принимается.
    """

    model_config = ConfigDict(extra="forbid")

    value: T
    provenance: list[Provenance] = PydField(min_length=1)
    text_offset: int  # с какого символа текста извлечено
    text_length: int  # длина фрагмента
    rule_id: str  # какое правило/модель извлекли

    @model_validator(mode="after")
    def _span_positive(self) -> Candidate[T]:
        if self.text_offset < 0:
            raise ValueError("text_offset >= 0 обязателен")
        if self.text_length <= 0:
            raise ValueError("text_length > 0 обязателен")
        return self


class Field(BaseModel, Generic[T]):
    """Значение поля — не «голое значение», а структура со статусом (МП П3).

    «Не знаю» — легальный и видимый результат.
    """

    model_config = ConfigDict(extra="forbid")

    status: FieldStatus = FieldStatus.UNKNOWN
    value: T | None = None
    candidates: list[Candidate[T]] = []
    provenance: list[Provenance] = []
    note: str | None = None

    @model_validator(mode="after")
    def _status_invariants(self) -> Field[T]:
        if self.status is FieldStatus.KNOWN:
            if self.value is None:
                raise ValueError("KNOWN требует value")
            if isinstance(self.value, str) and not self.value.strip():
                raise ValueError("KNOWN со строковым значением обязано быть непустым (ADR-0005)")
            if not self.provenance:
                raise ValueError("KNOWN без provenance невалидно (МП §6.1)")
            if self.candidates:
                raise ValueError("KNOWN не может нести candidates")
        elif self.status is FieldStatus.CONFLICT:
            if not self.candidates:
                raise ValueError("CONFLICT требует candidates (все значения)")
            if self.value is not None:
                raise ValueError("CONFLICT не выбирает одно значение; value должен быть None")
        elif self.value is not None or self.candidates:  # UNKNOWN / UNAVAILABLE
            raise ValueError(f"{self.status.value} не несёт значения и candidates")
        return self
