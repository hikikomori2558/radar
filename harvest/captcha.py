"""CAPTCHA-слой harvest: детект челленджа + решатели (manual/ddddocr/capsolver).

HTTP-уровень только ДЕТЕКТИРУЕТ челлендж и фиксирует его (FetchError kind=captcha);
подстановка токена выполняется в браузерном слое (Camoufox), где известен контекст.
Приоритет — официальные API/экспорты; решатели используются только при разрешённом
доступе (ToS/robots фиксируются в docs/DATA_LICENSES.md) и с ключами пользователя.
"""

from __future__ import annotations

import base64
import os
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

import httpx

CAPSOLVER_URL = "https://api.capsolver.com"
SITEKEY_RE = re.compile(rb'data-sitekey=["\']([^"\']+)["\']')
TASK_TYPES = {
    "recaptcha": "ReCaptchaV2TaskProxyless",
    "hcaptcha": "HCaptchaTaskProxyless",
    "turnstile": "TurnstileTaskProxyless",
}


@dataclass(frozen=True)
class CaptchaChallenge:
    """Найденный челлендж: вид, страница, картинка (для image) и sitekey (для iframe)."""

    kind: str  # image | recaptcha | hcaptcha | turnstile
    page_url: str = ""
    image: bytes | None = None
    sitekey: str | None = None


@runtime_checkable
class CaptchaSolver(Protocol):
    """Решатель: вернуть токен/текст либо None (не смог — вызывающий решает политику)."""

    name: str
    available: bool

    def solve(self, challenge: CaptchaChallenge) -> str | None: ...


class ManualSolver:
    """Ручной ввод (локальный запуск): печатает картинку и просит текст в stdin."""

    name = "manual"

    def __init__(self, prompt: Callable[[str], str] = input, *, interactive: Callable[[], bool] | None = None) -> None:
        self._prompt = prompt
        self._interactive = interactive or (lambda: os.isatty(0))

    @property
    def available(self) -> bool:
        return bool(self._interactive())

    def solve(self, challenge: CaptchaChallenge) -> str | None:
        if not self.available:
            return None
        hint = f"[{challenge.kind}] {challenge.page_url}"
        answer = self._prompt(f"CAPTCHA {hint}: ").strip()
        return answer or None


class DdddocrSolver:
    """Простые image-CAPTCHA (ChiCTR/ГРЛС): локальный OCR, без внешних сервисов."""

    name = "ddddocr"

    @property
    def available(self) -> bool:
        try:
            import ddddocr  # type: ignore[import-not-found]  # noqa: F401
        except ImportError:
            return False
        return True

    def solve(self, challenge: CaptchaChallenge) -> str | None:
        if challenge.image is None or not self.available:
            return None
        import ddddocr

        return str(ddddocr.DdddOcr(show_ad=False).classification(challenge.image))


class ThirdPartySolver:
    """capsolver/2captcha: reCAPTCHA/hCaptcha/Turnstile/image; ключ — только из env."""

    name = "capsolver"

    def __init__(
        self,
        api_key: str | None = None,
        *,
        client: httpx.Client | None = None,
        poll_seconds: float = 2.0,
        timeout: float = 120.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.api_key = api_key or os.environ.get("CAPSOLVER_API_KEY", "")
        self._client = client
        self._poll_seconds = poll_seconds
        self._timeout = timeout
        self._sleep = sleep

    @property
    def available(self) -> bool:
        return bool(self.api_key)

    def _task(self, challenge: CaptchaChallenge) -> dict[str, Any] | None:
        if challenge.kind == "image":
            if challenge.image is None:
                return None
            return {"type": "ImageToTextTask", "body": base64.b64encode(challenge.image).decode()}
        task_type = TASK_TYPES.get(challenge.kind)
        if task_type is None or not challenge.sitekey:
            return None
        return {"type": task_type, "websiteURL": challenge.page_url, "websiteKey": challenge.sitekey}

    def solve(self, challenge: CaptchaChallenge) -> str | None:
        if not self.available:
            return None
        task = self._task(challenge)
        if task is None:
            return None
        close = self._client is None
        client = self._client or httpx.Client(timeout=30.0)
        try:
            created = client.post(f"{CAPSOLVER_URL}/createTask", json={"clientKey": self.api_key, "task": task}).json()
            task_id = created.get("taskId")
            if not task_id:
                return None
            deadline = time.monotonic() + self._timeout
            while time.monotonic() < deadline:
                result = client.post(
                    f"{CAPSOLVER_URL}/getTaskResult", json={"clientKey": self.api_key, "taskId": task_id}
                ).json()
                if result.get("status") == "ready":
                    solution = result.get("solution") or {}
                    return solution.get("gRecaptchaResponse") or solution.get("token") or solution.get("text")
                if result.get("status") == "failed":
                    return None
                self._sleep(self._poll_seconds)
        finally:
            if close:
                client.close()
        return None


def detect_captcha(content: bytes, headers: Mapping[str, str], page_url: str = "") -> CaptchaChallenge | None:
    """Детект челленджа по ответу: image/* или маркеры iframe в HTML (без ложных слов)."""
    content_type = headers.get("content-type", "").lower()
    if content_type.startswith("image/"):
        return CaptchaChallenge(kind="image", page_url=page_url, image=content)
    if "html" not in content_type:
        return None
    body = content.lower()
    markers = (
        ("recaptcha", (b"g-recaptcha", b"recaptcha/api")),
        ("hcaptcha", (b"h-captcha", b"hcaptcha.com")),
        ("turnstile", (b"cf-turnstile", b"challenges.cloudflare.com/turnstile")),
        ("image", (b"captcha.php", b"validatecode", b"/captcha/")),
    )
    for kind, needles in markers:
        if any(needle in body for needle in needles):
            match = SITEKEY_RE.search(content)
            sitekey = match.group(1).decode("ascii", "ignore") if match else None
            return CaptchaChallenge(kind=kind, page_url=page_url, sitekey=sitekey)
    return None
