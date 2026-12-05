"""Camoufox-раннер: JS-страницы реестров (Firefox anti-detect) с честными отказами.

Задачи: загрузить карточку/поиск JS-сайта, отдать HTML парсеру, сохранить скриншот
при сбое. Решение CAPTCHA — только через ``captcha_hook`` конкретного сайта
(подстановка токена site-specific); без хука — BrowserError(kind=captcha), без
подделки. Camoufox импортируется лениво: ядро и тесты работают без него.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from typing import Any, cast

import httpx

from harvest.captcha import CaptchaChallenge, detect_captcha
from harvest.report import HarvestReport
from harvest.store import RawStore

GEO_LOCALE = {
    "JP": ("ja-JP", "Asia/Tokyo"),
    "CN": ("zh-CN", "Asia/Shanghai"),
    "RU": ("ru-RU", "Europe/Moscow"),
    "US": ("en-US", "America/New_York"),
    "any": ("en-US", "UTC"),
}


class BrowserError(RuntimeError):
    """Сбой браузерного слоя: unavailable | captcha | navigation; скриншот — если был."""

    def __init__(
        self,
        message: str,
        *,
        url: str = "",
        kind: str = "error",
        screenshot_sha: str | None = None,
    ) -> None:
        super().__init__(message)
        self.url = url
        self.kind = kind
        self.screenshot_sha = screenshot_sha


@dataclass
class BrowserPage:
    """Результат загрузки: итоговый HTML (UTF-8), URL после редиректов, sha скриншота."""

    url: str
    html: bytes
    screenshot_sha: str | None = None


def proxy_to_camoufox(url: str) -> dict[str, str]:
    """URL прокси → словарь Camoufox {server, username?, password?}."""
    try:
        parsed = httpx.URL(url)
    except httpx.InvalidURL as exc:
        raise BrowserError(f"битый URL прокси: {url!r}: {exc}", kind="config") from exc
    if not parsed.host:
        raise BrowserError(f"прокси без хоста: {url!r}", kind="config")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    proxy: dict[str, str] = {"server": f"{parsed.scheme}://{parsed.host}:{port}"}
    if parsed.username:
        proxy["username"] = parsed.username
    if parsed.password:
        proxy["password"] = parsed.password
    return proxy


def locale_for_geo(geo: str) -> tuple[str, str]:
    """Локаль/таймзона под гео прокси (анти-фингерпринт согласован с IP)."""
    return GEO_LOCALE.get(geo.upper(), GEO_LOCALE["any"])


PageFactory = Callable[[], AbstractContextManager[Any]]


class CamoufoxRunner:
    """Синхронный раннер (Camoufox sync API); фабрика страницы инъектируется в тестах."""

    def __init__(
        self,
        *,
        proxy: str | None = None,
        geo: str = "any",
        headless: bool = True,
        humanize: bool = True,
        wait_until: str = "domcontentloaded",
        timeout_ms: int = 45_000,
        page_factory: PageFactory | None = None,
        screenshot_on_error: bool = True,
        wait_after_load_ms: int = 0,
    ) -> None:
        self.proxy = proxy
        self.geo = geo
        self.headless = headless
        self.humanize = humanize
        self.wait_until = wait_until
        self.timeout_ms = timeout_ms
        self._page_factory = page_factory
        self.screenshot_on_error = screenshot_on_error
        self.wait_after_load_ms = wait_after_load_ms

    @property
    def available(self) -> bool:
        if self._page_factory is not None:
            return True
        try:
            import camoufox.sync_api  # noqa: F401
        except ImportError:
            return False
        return True

    def probe(self) -> bool:
        """Реальный запуск браузера (диагностика --check): пустая страница открывается и закрывается.

        Сборку браузера не докачивает: нет установленной — False, а не загрузка 150 МБ.
        """
        try:
            if self._page_factory is None and not os.environ.get("CAMOUFOX_EXECUTABLE_PATH"):
                # явный путь к сборке — camoufox её не докачивает и в кэше не ищет
                from camoufox.pkgman import camoufox_path

                camoufox_path(download_if_missing=False)
            with self.page() as page:
                page.set_content("<title>radar</title>")
                return str(page.title()) == "radar"
        except Exception:  # сторонний браузер: типы исключений не ограничены
            return False

    @contextmanager
    def page(self) -> Iterator[Any]:
        if self._page_factory is not None:
            with self._page_factory() as page:
                yield page
            return
        from camoufox.sync_api import Camoufox

        locale, timezone = locale_for_geo(self.geo)
        kwargs: dict[str, Any] = {"headless": self.headless, "humanize": self.humanize}
        if self.headless:
            kwargs["i_know_what_im_doing"] = True  # Camoufox: headless детектируется, решение осознанное
        if self.proxy:
            kwargs["proxy"] = proxy_to_camoufox(self.proxy)
        factory = cast(Any, Camoufox)  # опциональная зависимость: типы не нужны
        with factory(**kwargs) as browser:
            browser = cast(Any, browser)
            context = browser.new_context(locale=locale, timezone_id=timezone)
            page = context.new_page()
            yield page
            page.close()
            context.close()

    def _screenshot(self, page: Any, store: RawStore) -> str | None:
        try:
            data = page.screenshot(full_page=True)
        except Exception:
            return None
        if not isinstance(data, bytes):
            return None
        return store.put("screens", data, ext="png")

    def fetch(
        self,
        url: str,
        *,
        source: str,
        store: RawStore,
        report: HarvestReport | None = None,
        captcha_hook: Callable[[Any, CaptchaChallenge], bool] | None = None,
    ) -> BrowserPage:
        """Загрузить URL; HTML сохранить в RawStore. CAPTCHA — только через hook."""
        if not self.available:
            raise BrowserError("camoufox не установлен (см. docker/harvest/Dockerfile)", url=url, kind="unavailable")
        started = time.monotonic()
        with self.page() as page:
            page.goto(url, wait_until=self.wait_until, timeout=self.timeout_ms)
            if self.wait_after_load_ms > 0:  # JS-челлендж (ChiCTR WAF) ставит cookie и перезагружает
                page.wait_for_timeout(self.wait_after_load_ms)
            html = str(page.content()).encode("utf-8")
            final_url = str(page.url)
            challenge = detect_captcha(html, {"content-type": "text/html"}, final_url)
            if challenge is not None:
                solved = bool(captcha_hook and captcha_hook(page, challenge))
                if not solved:
                    screenshot_sha = self._screenshot(page, store) if self.screenshot_on_error else None
                    if report is not None:
                        report.source(source).observe(captchas=1)
                    raise BrowserError(
                        f"captcha required ({challenge.kind})",
                        url=final_url,
                        kind="captcha",
                        screenshot_sha=screenshot_sha,
                    )
                html = str(page.content()).encode("utf-8")
            store.put(source, html, ext="html")
            if report is not None:
                report.source(source).observe(pages=1, latency_ms=int((time.monotonic() - started) * 1000))
            return BrowserPage(url=final_url, html=html)
