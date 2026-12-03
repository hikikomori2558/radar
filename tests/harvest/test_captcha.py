"""CAPTCHA: детект челленджей и решатели (без сети; capsolver — на MockTransport)."""

from __future__ import annotations

import base64

import httpx
from harvest.captcha import (
    CaptchaChallenge,
    DdddocrSolver,
    ManualSolver,
    ThirdPartySolver,
    detect_captcha,
)


def test_detect_image_and_iframes() -> None:
    image = detect_captcha(b"\x89PNG", {"content-type": "image/png"}, "https://x.test/i")
    assert image is not None and image.kind == "image" and image.image == b"\x89PNG"
    html = detect_captcha(
        b"<html><div class='h-captcha' data-sitekey='sk'></div></html>",
        {"content-type": "text/html"},
        "https://x.test/p",
    )
    assert html is not None and html.kind == "hcaptcha" and html.sitekey == "sk"
    assert detect_captcha(b"<html>ok</html>", {"content-type": "text/html"}) is None
    assert detect_captcha(b'{"status":"ok"}', {"content-type": "application/json"}) is None


def test_manual_solver_non_interactive_returns_none() -> None:
    solver = ManualSolver(prompt=lambda _: "abc", interactive=lambda: False)
    assert solver.available is False
    assert solver.solve(CaptchaChallenge(kind="image", image=b"x")) is None


def test_ddddocr_absent_is_honest() -> None:
    solver = DdddocrSolver()
    if not solver.available:  # локально ddddocr не установлен — деградация, не падение
        assert solver.solve(CaptchaChallenge(kind="image", image=b"x")) is None


def test_third_party_task_payloads() -> None:
    solver = ThirdPartySolver(api_key="key")
    image = solver._task(CaptchaChallenge(kind="image", image=b"img"))
    assert image is not None and image["type"] == "ImageToTextTask"
    assert base64.b64decode(image["body"]) == b"img"
    assert solver._task(CaptchaChallenge(kind="recaptcha", page_url="u", sitekey=None)) is None
    task = solver._task(CaptchaChallenge(kind="recaptcha", page_url="u", sitekey="sk"))
    assert task == {"type": "ReCaptchaV2TaskProxyless", "websiteURL": "u", "websiteKey": "sk"}


def test_third_party_without_key_is_unavailable() -> None:
    solver = ThirdPartySolver(api_key="")
    assert solver.available is False
    assert solver.solve(CaptchaChallenge(kind="recaptcha", page_url="u", sitekey="sk")) is None


def test_third_party_polls_until_ready() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path.endswith("/createTask"):
            return httpx.Response(200, json={"taskId": "t1"})
        return httpx.Response(200, json={"status": "ready", "solution": {"gRecaptchaResponse": "token-1"}})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    solver = ThirdPartySolver(api_key="key", client=client, poll_seconds=0, sleep=lambda _: None)
    token = solver.solve(CaptchaChallenge(kind="recaptcha", page_url="u", sitekey="sk"))
    assert token == "token-1"
    assert calls == ["/createTask", "/getTaskResult"]
