"""FetchClient на MockTransport: 200/304, retry, ротация прокси, 404, breaker. Без сети."""

from __future__ import annotations

import asyncio
import random
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from typing import Any

import httpx
from harvest.breaker import CircuitOpenError, FetchError
from harvest.fetch import FetchClient
from harvest.proxy import ProxyEntry, ProxyPool
from harvest.report import HarvestReport
from harvest.store import RawStore


async def _no_sleep(_seconds: float) -> None:
    return None


def _factory(handler: Callable[[httpx.Request], httpx.Response]) -> Callable[[str | None], httpx.AsyncClient]:
    def factory(proxy: str | None) -> httpx.AsyncClient:
        del proxy
        return httpx.AsyncClient(transport=httpx.MockTransport(handler))

    return factory


def _make(
    tmp_path: Path,
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    proxies: ProxyPool | None = None,
    factory: Callable[[str | None], httpx.AsyncClient] | None = None,
    retries: int = 3,
    **kwargs: Any,
) -> tuple[FetchClient, RawStore, HarvestReport]:
    store = RawStore(tmp_path / "raw")
    report = HarvestReport()
    client = FetchClient(
        store=store,
        report=report,
        proxies=proxies,
        client_factory=factory or _factory(handler),
        rate_per_sec=0,
        retries=retries,
        backoff_base=0,
        rng=random.Random(13),
        sleeper=_no_sleep,
        **kwargs,
    )
    return client, store, report


def test_200_stores_and_304_serves_from_cache(tmp_path: Path) -> None:
    seen: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers.get("if-none-match"))
        if len(seen) == 1:
            return httpx.Response(
                200, content=b"<html>v1</html>", headers={"content-type": "text/html", "etag": '"v1"'}
            )
        return httpx.Response(304, headers={"etag": '"v1"'})

    client, store, report = _make(tmp_path, handler)
    first = asyncio.run(client.get("https://example.test/t/1", source="chictr"))
    second = asyncio.run(client.get("https://example.test/t/1", source="chictr"))
    assert first.content == second.content == b"<html>v1</html>"
    assert second.from_cache is True and second.status == 304
    assert seen == [None, '"v1"']
    state = store.state("https://example.test/t/1")
    assert state is not None and state.content_sha256 and state.etag == '"v1"'
    assert report.source("chictr").pages == 1


def test_429_retry_then_success(tmp_path: Path) -> None:
    statuses = iter([429, 200])

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(next(statuses), content=b"ok", headers={"content-type": "text/html"})

    client, _store, report = _make(tmp_path, handler)
    assert asyncio.run(client.get("https://example.test/x", source="ctgov")).status == 200
    assert report.source("ctgov").blocked == 1
    assert report.source("ctgov").retries == 1


def test_403_rotates_proxy(tmp_path: Path) -> None:
    proxies_seen: list[str | None] = []
    statuses = iter([403, 200])

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(next(statuses), content=b"ok", headers={"content-type": "text/html"})

    def factory(proxy: str | None) -> httpx.AsyncClient:
        proxies_seen.append(proxy)
        return httpx.AsyncClient(transport=httpx.MockTransport(handler))

    pool = ProxyPool(default=[ProxyEntry("http://a:1"), ProxyEntry("http://b:1")])
    client, _store, _report = _make(tmp_path, handler, proxies=pool, factory=factory)
    asyncio.run(client.get("https://example.test/x", source="jrct"))
    assert proxies_seen == ["http://a:1", "http://b:1"]


def test_captcha_challenge_is_reported(tmp_path: Path) -> None:
    def challenged(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=b"<html><div class='g-recaptcha' data-sitekey='k1'></div></html>",
            headers={"content-type": "text/html"},
        )

    client, _store, report = _make(tmp_path, challenged)
    try:
        asyncio.run(client.get("https://example.test/x", source="chictr"))
    except FetchError as exc:
        assert exc.kind == "captcha"
    else:
        raise AssertionError("ожидалась FetchError(captcha)")
    assert report.source("chictr").captchas == 1


def test_404_no_retry_and_breaker_opens(tmp_path: Path) -> None:
    def not_found(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, content=b"nf", headers={"content-type": "text/html"})

    client, store, _report = _make(tmp_path, not_found)
    with suppress(FetchError):
        asyncio.run(client.get("https://example.test/missing", source="ctgov"))
        raise AssertionError("ожидалась FetchError(404)")
    state = store.state("https://example.test/missing")
    assert state is not None and state.attempts == 1  # один запрос

    def broken(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, content=b"boom")

    client2, _store2, _report2 = _make(tmp_path, broken, retries=1, breaker_threshold=3)

    async def scenario() -> None:
        for _ in range(3):
            with suppress(FetchError):
                await client2.get("https://example.test/x", source="cde")
        with suppress(CircuitOpenError):
            await client2.get("https://example.test/x", source="cde")
            raise AssertionError("breaker обязан открыться после 3 сбоев")

    asyncio.run(scenario())
