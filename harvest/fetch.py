"""FetchClient: единственная сетевая точка harvest-слоя.

Инварианты: per-domain rate-limit и конкурентность; retry только 429/5xx/transport
с backoff+jitter; circuit breaker на источник; conditional GET (ETag/304 — из
RawStore, без сети); ротация прокси при 403/429/transport; тела — в RawStore,
состояние URL — в SQLite, счётчики — в HarvestReport. CAPTCHA — следующий PR.
"""

from __future__ import annotations

import asyncio
import random
import time
from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from harvest.breaker import CircuitBreaker, CircuitOpenError, FetchError, FetchResponse
from harvest.captcha import detect_captcha
from harvest.proxy import ProxyPool
from harvest.report import HarvestReport
from harvest.store import PageState, RawStore, now_iso

RETRYABLE = frozenset({500, 502, 503, 504})
BLOCKED = frozenset({403, 412, 429})


class FetchClient:
    """HTTP-клиент harvest-слоя; создаётся один на прогон, закрывается close()."""

    def __init__(
        self,
        *,
        store: RawStore,
        report: HarvestReport | None = None,
        proxies: ProxyPool | None = None,
        client_factory: Callable[[str | None], httpx.AsyncClient] | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        user_agent: str = "OncoRadarHarvest/1.0 (+https://github.com/hikikomori2558/radar)",
        rate_per_sec: float = 1.0,
        concurrency: int = 2,
        timeout: float = 30.0,
        retries: int = 3,
        breaker_threshold: int = 5,
        breaker_cooldown: float = 600.0,
        backoff_base: float = 0.5,
        backoff_factor: float = 1.8,
        rng: random.Random | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleeper: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.store = store
        self.report = report
        self.proxies = proxies
        self._client_factory = client_factory
        self._transport = transport
        self.user_agent = user_agent
        self.rate_per_sec = rate_per_sec
        self.concurrency = concurrency
        self.timeout = timeout
        self.retries = retries
        self.breaker_threshold = breaker_threshold
        self.breaker_cooldown = breaker_cooldown
        self.backoff_base = backoff_base
        self.backoff_factor = backoff_factor
        self._rng = rng or random.Random(13)  # noqa: S311 — jitter backoff, не криптография
        self._clock = clock
        self._sleep = sleeper
        self._clients: dict[str | None, httpx.AsyncClient] = {}
        self._semaphores: dict[str, asyncio.Semaphore] = {}
        self._last_request: dict[str, float] = {}
        self._breakers: dict[str, CircuitBreaker] = {}
        self._base_headers: dict[str, str] = {"User-Agent": user_agent}

    def _client_for(self, proxy: str | None) -> httpx.AsyncClient:
        client = self._clients.get(proxy)
        if client is None:
            if self._client_factory is not None:
                client = self._client_factory(proxy)
            else:
                kwargs: dict[str, Any] = {
                    "timeout": self.timeout,
                    "follow_redirects": True,
                    "headers": self._base_headers,
                }
                if proxy:
                    kwargs["proxy"] = proxy
                if self._transport is not None:
                    kwargs["transport"] = self._transport
                client = httpx.AsyncClient(**kwargs)
            self._clients[proxy] = client
        return client

    async def close(self) -> None:
        for client in self._clients.values():
            await client.aclose()
        self._clients.clear()

    def _breaker(self, source: str) -> CircuitBreaker:
        breaker = self._breakers.get(source)
        if breaker is None:
            breaker = CircuitBreaker(
                threshold=self.breaker_threshold, cooldown=self.breaker_cooldown, clock=self._clock
            )
            self._breakers[source] = breaker
        return breaker

    async def _throttle(self, host: str) -> None:
        if self.rate_per_sec <= 0:
            return
        wait = (1.0 / self.rate_per_sec) - (self._clock() - self._last_request.get(host, 0.0))
        if wait > 0:
            await self._sleep(wait)
        self._last_request[host] = self._clock()

    def _delay(self, attempt: int) -> float:
        return self.backoff_base * (self.backoff_factor ** (attempt - 1))

    async def _pause(self, attempt: int) -> None:
        delay = self._delay(attempt)
        if delay > 0:
            await self._sleep(delay + self._rng.uniform(0.0, delay * 0.5))

    def _note(self, source: str, **counters: int) -> None:
        if self.report is not None:
            self.report.source(source).observe(**counters)

    def _remember_failure(
        self, url: str, source: str, *, attempts: int, status: int = 0, error: str = "", delay: float = 0.0
    ) -> None:
        next_retry = None
        if delay > 0:
            next_retry = (datetime.now(UTC) + timedelta(seconds=delay)).isoformat(timespec="seconds")
        self.store.save_state(
            PageState(
                url=url,
                source=source,
                status=status,
                content_sha256=None,
                fetched_at=now_iso(),
                attempts=attempts,
                next_retry=next_retry,
                error=error[:300],
            )
        )

    async def _attempt(
        self,
        *,
        url: str,
        source: str,
        host: str,
        ext: str,
        headers: Mapping[str, str],
        attempt: int,
        cumulative: int,
        state: PageState | None,
        breaker: CircuitBreaker,
        semaphore: asyncio.Semaphore,
        method: str = "GET",
        body: bytes | None = None,
    ) -> FetchResponse | Exception:
        """Один HTTP-заход; FetchResponse — успех/кэш, Exception — повод для retry."""
        proxy = self.proxies.acquire(host) if self.proxies is not None else None
        async with semaphore:
            await self._throttle(host)
            started = self._clock()
            try:
                client = self._client_for(proxy)
                response = (
                    await client.post(url, headers=headers, content=body)
                    if method == "POST"
                    else await client.get(url, headers=headers)
                )
            except httpx.TransportError as exc:
                breaker.failure()
                if self.proxies is not None and proxy is not None:
                    self.proxies.report(host, proxy, banned=True)
                self._note(source, errors=1, latency_ms=int((self._clock() - started) * 1000))
                self._remember_failure(
                    url,
                    source,
                    attempts=cumulative,
                    error=f"{type(exc).__name__}: {exc}",
                    delay=self._delay(attempt),
                )
                return exc
        latency = int((self._clock() - started) * 1000)
        return self._classify(
            response=response,
            url=url,
            source=source,
            host=host,
            ext=ext,
            attempt=attempt,
            cumulative=cumulative,
            state=state,
            breaker=breaker,
            proxy=proxy,
            latency=latency,
        )

    def _classify(
        self,
        *,
        response: httpx.Response,
        url: str,
        source: str,
        host: str,
        ext: str,
        attempt: int,
        cumulative: int,
        state: PageState | None,
        breaker: CircuitBreaker,
        proxy: str | None,
        latency: int,
    ) -> FetchResponse | Exception:
        """200/304 — результат; 403/429/5xx — исключение для повтора; 4xx — финал."""
        if response.status_code == 304 and state is not None and state.content_sha256:
            content = self.store.get(source, state.content_sha256, ext=ext)
            breaker.success()
            self._note(source, retries=attempt - 1, latency_ms=latency)
            return FetchResponse(
                url=url,
                status=304,
                content=content,
                headers=dict(response.headers),
                from_cache=True,
                proxy=proxy,
            )
        if response.status_code == 200:
            challenge = detect_captcha(response.content, dict(response.headers), str(response.url))
            if challenge is not None:
                self._note(source, captchas=1, latency_ms=latency)
                self._remember_failure(
                    url,
                    source,
                    attempts=cumulative,
                    status=200,
                    error=f"captcha:{challenge.kind}",
                    delay=self._delay(attempt),
                )
                raise FetchError(f"captcha required ({challenge.kind})", url=url, status=200, kind="captcha")
            digest = self.store.put(source, response.content, ext=ext)
            self.store.save_state(
                PageState(
                    url=url,
                    source=source,
                    status=200,
                    etag=response.headers.get("etag"),
                    last_modified=response.headers.get("last-modified"),
                    content_sha256=digest,
                    fetched_at=now_iso(),
                    attempts=cumulative,
                    next_retry=None,
                    error=None,
                )
            )
            breaker.success()
            self._note(source, pages=1, retries=attempt - 1, latency_ms=latency)
            return FetchResponse(
                url=url,
                status=200,
                content=response.content,
                headers=dict(response.headers),
                proxy=proxy,
            )

        if response.status_code in BLOCKED or response.status_code in RETRYABLE:
            blocked = response.status_code in BLOCKED
            if blocked and self.proxies is not None and proxy is not None:
                self.proxies.report(host, proxy, banned=True)
            breaker.failure()
            counters = {"blocked": 1} if blocked else {"errors": 1}
            self._note(source, retries=attempt - 1, latency_ms=latency, **counters)
            self._remember_failure(
                url,
                source,
                attempts=cumulative,
                status=response.status_code,
                error=f"HTTP {response.status_code}",
                delay=self._delay(attempt),
            )
            return httpx.HTTPStatusError(f"HTTP {response.status_code}", request=response.request, response=response)

        # 4xx (404/400/401): сервер ответил — breaker сбрасываем, ретраев нет
        breaker.success()
        self._remember_failure(
            url,
            source,
            attempts=cumulative,
            status=response.status_code,
            error=f"HTTP {response.status_code}",
        )
        raise FetchError(f"HTTP {response.status_code}", url=url, status=response.status_code, kind="http")

    async def get(
        self, url: str, *, source: str, ext: str = "html", headers: Mapping[str, str] | None = None
    ) -> FetchResponse:
        host = httpx.URL(url).host or ""
        breaker = self._breaker(source)
        if not breaker.allow():
            raise CircuitOpenError(source)
        state = self.store.state(url)
        base_attempts = state.attempts if state is not None else 0
        conditional: dict[str, str] = {}
        if state is not None and state.etag:
            conditional["If-None-Match"] = state.etag
        if state is not None and state.last_modified:
            conditional["If-Modified-Since"] = state.last_modified
        semaphore = self._semaphores.setdefault(host, asyncio.Semaphore(self.concurrency))
        request_headers = {**self._base_headers, **dict(headers or {}), **conditional}
        last_error: Exception | None = None

        for attempt in range(1, self.retries + 1):
            result = await self._attempt(
                url=url,
                source=source,
                host=host,
                ext=ext,
                headers=request_headers,
                attempt=attempt,
                cumulative=base_attempts + attempt,
                state=state,
                breaker=breaker,
                semaphore=semaphore,
            )
            if isinstance(result, FetchResponse):
                return result
            last_error = result
            await self._pause(attempt)

        raise FetchError(f"retries exhausted ({self.retries})", url=url, kind="exhausted") from last_error

    async def post(
        self,
        url: str,
        *,
        body: bytes,
        source: str,
        ext: str = "xml",
        headers: Mapping[str, str] | None = None,
    ) -> FetchResponse:
        """POST без условного GET; тело/креды не попадают в URL-ключ состояния."""
        host = httpx.URL(url).host or ""
        breaker = self._breaker(source)
        if not breaker.allow():
            raise CircuitOpenError(source)
        semaphore = self._semaphores.setdefault(host, asyncio.Semaphore(self.concurrency))
        request_headers = {**self._base_headers, **dict(headers or {})}
        last_error: Exception | None = None
        for attempt in range(1, self.retries + 1):
            result = await self._attempt(
                url=url,
                source=source,
                host=host,
                ext=ext,
                headers=request_headers,
                attempt=attempt,
                cumulative=attempt,
                state=None,
                breaker=breaker,
                semaphore=semaphore,
                method="POST",
                body=body,
            )
            if isinstance(result, FetchResponse):
                return result
            last_error = result
            await self._pause(attempt)
        raise FetchError(f"retries exhausted ({self.retries})", url=url, kind="exhausted") from last_error
