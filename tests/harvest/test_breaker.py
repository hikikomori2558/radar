"""Примитивы устойчивости: breaker открывается/закрывается/полу-открыт, ошибки типизированы."""

from __future__ import annotations

from harvest.breaker import CircuitBreaker, CircuitOpenError, FetchError, FetchResponse


def test_breaker_closes_and_opens_by_threshold() -> None:
    now = 100.0
    breaker = CircuitBreaker(threshold=3, cooldown=60.0, clock=lambda: now)
    assert breaker.allow()
    breaker.failure()
    breaker.failure()
    assert breaker.allow()  # 2 < 3
    breaker.failure()
    assert not breaker.allow()  # открыт
    now += 60.0
    assert breaker.allow()  # cooldown истёк — полу-открытый
    breaker.success()
    assert breaker.fails == 0 and breaker.allow()


def test_error_kinds_are_machine_readable() -> None:
    error = FetchError("boom", url="https://x.test/a", status=404, kind="http")
    assert (error.url, error.status, error.kind) == ("https://x.test/a", 404, "http")
    assert isinstance(CircuitOpenError("ctgov"), FetchError)
    assert CircuitOpenError("ctgov").kind == "circuit_open"


def test_fetch_response_defaults() -> None:
    response = FetchResponse(url="https://x.test", status=200, content=b"ok", headers={"a": "b"})
    assert response.from_cache is False and response.proxy is None
