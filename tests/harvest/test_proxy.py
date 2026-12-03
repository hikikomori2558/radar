"""ProxyPool: sticky-маршрутизация по хостам, cooldown при бане, гео-метки."""

from __future__ import annotations

from harvest.proxy import ProxyEntry, ProxyPool, Route


def _clock_at(value: float):
    return lambda: value


def test_from_config_routes_and_defaults() -> None:
    pool = ProxyPool.from_config(
        {
            "default": [{"url": "http://d1:1", "geo": "any"}, "", {"url": ""}],
            "routes": {
                "jrct.niph.go.jp": {"geo": "JP", "proxies": ["http://jp1:1", {"url": "http://jp2:1"}]},
                "bad": "not-a-dict",
            },
        }
    )
    assert [item.url for item in pool.default] == ["http://d1:1"]
    assert pool.geo("jrct.niph.go.jp") == "JP"
    assert [item.url for item in pool.routes["jrct.niph.go.jp"].proxies] == [
        "http://jp1:1",
        "http://jp2:1",
    ]
    assert "bad" not in pool.routes


def test_sticky_until_ban_then_rotate_and_recover() -> None:
    now = 1000.0
    pool = ProxyPool(
        default=[ProxyEntry("http://a:1"), ProxyEntry("http://b:1")],
        cooldown=60.0,
        clock=lambda: now,
    )
    assert pool.acquire("example.test") == "http://a:1"
    assert pool.acquire("example.test") == "http://a:1"  # sticky, без прыжков IP
    pool.report("example.test", "http://a:1", banned=True)
    assert pool.acquire("example.test") == "http://b:1"  # ротация после бана
    # cooldown истёк — первый снова доступен, но sticky держит b
    now += 61.0
    assert pool.acquire("example.test") == "http://b:1"
    pool.report("example.test", "http://b:1", banned=True)
    assert pool.acquire("example.test") == "http://a:1"


def test_all_cooled_down_returns_none() -> None:
    now = 0.0
    pool = ProxyPool(default=[ProxyEntry("http://a:1")], cooldown=10.0, clock=lambda: now)
    pool.report("example.test", "http://a:1", banned=True)
    assert pool.acquire("example.test") is None  # прямое подключение — честная деградация


def test_route_falls_back_to_default_when_empty() -> None:
    pool = ProxyPool(
        default=[ProxyEntry("http://d:1")],
        routes={"jrct.niph.go.jp": Route(geo="JP", proxies=[])},
    )
    assert pool.acquire("jrct.niph.go.jp") == "http://d:1"
