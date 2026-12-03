"""Примитивы устойчивости harvest-слоя: ошибки с машинным видом, ответ, circuit breaker.

Вынесены отдельно, чтобы клиент (``fetch``) оставался компактным, а breaker
тестировался без сети и без httpx-транспорта.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass


class FetchError(RuntimeError):
    """Сетевая ошибка с машинным видом (kind) и статусом — без «тихих» None."""

    def __init__(self, message: str, *, url: str = "", status: int = 0, kind: str = "error") -> None:
        super().__init__(message)
        self.url = url
        self.status = status
        self.kind = kind


class CircuitOpenError(FetchError):
    """Источник временно отключён breaker'ом — запросы не выполняются."""

    def __init__(self, source: str) -> None:
        super().__init__(f"circuit open: {source}", kind="circuit_open")


@dataclass
class FetchResponse:
    """Успешный ответ (200 или 304-из-кэша): байты + метаданные для парсера."""

    url: str
    status: int
    content: bytes
    headers: dict[str, str]
    from_cache: bool = False
    proxy: str | None = None


class CircuitBreaker:
    """Подряд идущие сбои открывают breaker на cooldown; затем полу-открытый режим."""

    def __init__(
        self,
        *,
        threshold: int = 5,
        cooldown: float = 600.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.threshold = threshold
        self.cooldown = cooldown
        self.clock = clock
        self.fails = 0
        self.opened_at = 0.0

    def allow(self) -> bool:
        if self.fails < self.threshold:
            return True
        return self.clock() - self.opened_at >= self.cooldown

    def success(self) -> None:
        self.fails = 0
        self.opened_at = 0.0

    def failure(self) -> None:
        self.fails += 1
        if self.fails >= self.threshold:
            self.opened_at = self.clock()
