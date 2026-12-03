"""FetchClient.post: тело/метод уходят как POST, креды не в URL."""

from __future__ import annotations

import asyncio
import random
from pathlib import Path

import httpx
from harvest.fetch import FetchClient
from harvest.store import RawStore


def test_post_body_and_method(tmp_path: Path) -> None:
    seen: list[tuple[str, bytes]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.content))
        return httpx.Response(200, content=b"<ok/>")

    async def _no_sleep(_seconds: float) -> None:
        return None

    client = FetchClient(
        store=RawStore(tmp_path / "raw"),
        client_factory=lambda _proxy: httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        rate_per_sec=0,
        backoff_base=0,
        rng=random.Random(1),
        sleeper=_no_sleep,
    )
    response = asyncio.run(client.post("https://example.org/soap", body=b"<u>user</u>", source="ictrp"))
    assert response.status == 200
    assert seen == [("POST", b"<u>user</u>")]
