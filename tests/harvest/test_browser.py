"""Camoufox-раннер на фейковой странице: HTML→RawStore, капча, скриншот, гео-локаль."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from harvest.browser import BrowserError, CamoufoxRunner, locale_for_geo, proxy_to_camoufox
from harvest.report import HarvestReport
from harvest.store import RawStore


class FakePage:
    def __init__(self, html: str, *, screenshot: bytes = b"png") -> None:
        self.html = html
        self.url = "https://example.test/card/1"
        self._screenshot = screenshot
        self.goto_calls: list[str] = []

    def goto(self, url: str, **_kwargs: Any) -> None:
        self.goto_calls.append(url)

    def content(self) -> str:
        return self.html

    def screenshot(self, full_page: bool = True) -> bytes:
        del full_page
        return self._screenshot

    def close(self) -> None:
        return None


def _factory(page: FakePage):
    @contextmanager
    def factory():
        yield page

    return factory


def test_proxy_and_locale_helpers() -> None:
    assert proxy_to_camoufox("http://user:pass@proxy.test:8080") == {
        "server": "http://proxy.test:8080",
        "username": "user",
        "password": "pass",
    }
    assert locale_for_geo("jp") == ("ja-JP", "Asia/Tokyo")
    assert locale_for_geo("ZZ") == ("en-US", "UTC")
    with pytest.raises(BrowserError, match="прокси"):
        proxy_to_camoufox("http://:bad")


def test_unavailable_without_camoufox(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("harvest.browser.CamoufoxRunner.available", property(lambda _self: False))
    runner = CamoufoxRunner()
    with pytest.raises(BrowserError) as caught:
        runner.fetch("https://example.test", source="chictr", store=RawStore(tmp_path / "raw"))
    assert caught.value.kind == "unavailable"


def test_fetch_saves_html_and_counts_page(tmp_path: Path) -> None:
    page = FakePage("<html>ok</html>")
    store = RawStore(tmp_path / "raw")
    report = HarvestReport()
    result = CamoufoxRunner(page_factory=_factory(page)).fetch(
        "https://example.test/card/1", source="chictr", store=store, report=report
    )
    assert result.html == b"<html>ok</html>"
    digest = store.put("chictr", result.html)  # идемпотентный адрес
    assert store.get("chictr", digest) == b"<html>ok</html>"
    assert report.source("chictr").pages == 1
    assert page.goto_calls == ["https://example.test/card/1"]


def test_captcha_without_hook_raises_with_screenshot(tmp_path: Path) -> None:
    page = FakePage("<html><div class='g-recaptcha'></div></html>", screenshot=b"png-bytes")
    store = RawStore(tmp_path / "raw")
    report = HarvestReport()
    with pytest.raises(BrowserError) as caught:
        CamoufoxRunner(page_factory=_factory(page)).fetch(
            "https://example.test/x", source="chictr", store=store, report=report
        )
    assert caught.value.kind == "captcha"
    assert caught.value.screenshot_sha is not None
    assert store.get("screens", caught.value.screenshot_sha, ext="png") == b"png-bytes"
    assert report.source("chictr").captchas == 1


def test_captcha_hook_can_solve(tmp_path: Path) -> None:
    page = FakePage("<html><div class='g-recaptcha'></div></html>")

    def hook(fake_page: FakePage, challenge: Any) -> bool:
        fake_page.html = "<html>solved</html>"
        return True

    result = CamoufoxRunner(page_factory=_factory(page)).fetch(
        "https://example.test/x", source="chictr", store=RawStore(tmp_path / "raw"), captcha_hook=hook
    )
    assert result.html == b"<html>solved</html>"
