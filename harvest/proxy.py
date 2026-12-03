"""ProxyPool: гео-маршрутизация и ротация (jRCT→JP, CDE/NMPA→CN, ГРЛС→RU).

Секретов пул не знает — только URL из конфига/окружения. Sticky по хосту:
сессия не «прыгает» между IP без причины; бан (403/429/капча) — cooldown и
следующий прокси. Сеть не нужна: health-check инъектируется вызывающим кодом.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ProxyEntry:
    """Один прокси: гео-метка для маршрутизации, fails/cooldown для ротации."""

    url: str
    geo: str = "any"
    fails: int = 0
    cooldown_until: float = 0.0

    def healthy(self, now: float) -> bool:
        return now >= self.cooldown_until


@dataclass
class Route:
    """Маршрут хоста: обязательное гео и список прокси (пусто → default)."""

    geo: str = "any"
    proxies: list[ProxyEntry] = field(default_factory=list)


def _entries(raw: list[Any]) -> list[ProxyEntry]:
    out: list[ProxyEntry] = []
    for item in raw:
        if isinstance(item, str):
            if item:
                out.append(ProxyEntry(url=item))
        elif isinstance(item, dict):
            url = str(item.get("url", "") or "")
            if url:
                out.append(ProxyEntry(url=url, geo=str(item.get("geo", "any"))))
    return out


class ProxyPool:
    """Sticky-пул: acquire(host) → URL; report(host, url, banned=True) → rotate."""

    def __init__(
        self,
        *,
        default: list[ProxyEntry] | None = None,
        routes: dict[str, Route] | None = None,
        cooldown: float = 300.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.default = default or []
        self.routes = routes or {}
        self.cooldown = cooldown
        self.clock = clock
        self._sticky: dict[str, str] = {}

    @classmethod
    def from_config(cls, config: dict[str, Any], **kwargs: Any) -> ProxyPool:
        """Собрать пул из конфига proxies.yml (url/geo, routes host→{geo,proxies})."""
        routes: dict[str, Route] = {}
        for host, raw_route in (config.get("routes") or {}).items():
            if not isinstance(raw_route, dict):
                continue
            routes[str(host)] = Route(
                geo=str(raw_route.get("geo", "any")),
                proxies=_entries(list(raw_route.get("proxies") or [])),
            )
        return cls(default=_entries(list(config.get("default") or [])), routes=routes, **kwargs)

    def geo(self, host: str) -> str:
        route = self.routes.get(host)
        return route.geo if route is not None else "any"

    def _candidates(self, host: str) -> list[ProxyEntry]:
        route = self.routes.get(host)
        return list(route.proxies) if route is not None and route.proxies else self.default

    def acquire(self, host: str) -> str | None:
        """Sticky-прокси для хоста; None — прямое подключение (честная деградация)."""
        now = self.clock()
        sticky_url = self._sticky.get(host)
        if sticky_url:
            sticky = next((item for item in self._candidates(host) if item.url == sticky_url), None)
            if sticky is not None and sticky.healthy(now):
                return sticky_url
            self._sticky.pop(host, None)
        for item in self._candidates(host):
            if item.healthy(now):
                self._sticky[host] = item.url
                return item.url
        return None

    def report(self, host: str, url: str, *, banned: bool = False) -> None:
        """Отметить исход: banned → cooldown + сброс sticky; ok → сброс fails."""
        item = next((candidate for candidate in self._candidates(host) if candidate.url == url), None)
        if item is None:
            return
        if banned:
            item.fails += 1
            item.cooldown_until = self.clock() + self.cooldown
            self._sticky.pop(host, None)
        else:
            item.fails = 0
