"""C6 «ПЛАЦЕБО» на rule-LF скорере когорт (МП §12).

Часть 1 (специфичность): скремблированные тексты (перемешанные слова) НЕ должны
давать KNOWN-значений таксономии — иначе правило срабатывает на шуме.
Часть 2 (чувствительность): настоящие тексты фикстур дают ожидаемые KNOWN.
Статус метрики: AGREEMENT (согласие правил с процедурой, не EVIDENCE — эталон
эксперта TODO_HUMAN). Процедура универсальна для будущих скореров.
"""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

from contracts.base import FieldStatus
from contracts.enums import MetricStatus
from contracts.metrics import MetricRecord
from radar.cohort.extractor import extract_cohort
from radar.provenance.chain import sha256_hex


@dataclass
class PlaceboResult:
    noise_known_rate: float  # доля скремблированных текстов с ложным KNOWN
    real_known_rate: float  # доля настоящих текстов с KNOWN (сенситивность)
    n: int
    verdict_metric: MetricRecord | None  # None при n<15: метрика не публикуется (МП §12)
    passed: bool


def scramble(text: str, seed: int) -> str:
    """Посимвольное перемешивание КАЖДОГО слова (не порядок слов: термины — это
    токены, и их перестановка их сохраняет; дефект найден канарейкой C6, исправлен).

    Детерминизм П9: seed фиксирован; random.Random — не криптография (S311 — noqa).
    """
    rng = random.Random(seed)  # noqa: S311
    out = []
    for word in text.split():
        chars = list(word)
        rng.shuffle(chars)
        out.append("".join(chars))
    return " ".join(out)


def run_placebo(
    real_texts: list[str],
    provenance_provider: Callable[[str], list[Any]],
    lexicon_path: str | None = None,
    seed: int = 42,
) -> PlaceboResult:
    """Специфичность + чувствительность rule-LF экстрактора.

    noise_known_rate > 0 → правило срабатывает на шуме → дефект правил (FAIL).
    """
    del lexicon_path  # lexicon передаётся через env вертикали; параметр — для будущих скореров
    noise_known = 0
    real_known = 0
    n = len(real_texts)
    for text in real_texts:
        prov = provenance_provider(text)
        # настоящие тексты: считается KNOWN disease_state
        ex_real = extract_cohort(text, provenance=prov, cohort_key_seed=sha256_hex(text)[:8])
        if ex_real.cohort.disease_state.status is FieldStatus.KNOWN:
            real_known += 1
        # скремблированные: KNOWN disease_state = ложное срабатывание
        ex_noise = extract_cohort(
            scramble(text, seed), provenance=prov, cohort_key_seed=sha256_hex(scramble(text, seed))[:8]
        )
        if ex_noise.cohort.disease_state.status is FieldStatus.KNOWN:
            noise_known += 1

    noise_rate = noise_known / n if n else 0.0
    real_rate = real_known / n if n else 0.0

    metric: MetricRecord | None = None
    if n >= 15:  # МП §12: n < 15 — метрика не интерпретируема и не публикуется
        metric = MetricRecord(
            metric_id="cohort.rule_lf.placebo_noise_rate",
            name="C6 плацебо: доля ложных KNOWN на скремблированных текстах",
            status=MetricStatus.AGREEMENT,  # процедура без эксперта — не EVIDENCE
            n=n,
            value=noise_rate,
            measured_at=date(2026, 11, 28),
            phase="Ф3",
            note="порог: noise_known_rate == 0 для rule-LF по словарю; эталон эксперта — TODO_HUMAN",
        )
    return PlaceboResult(
        noise_known_rate=noise_rate,
        real_known_rate=real_rate,
        n=n,
        verdict_metric=metric,
        passed=noise_rate == 0.0,
    )
