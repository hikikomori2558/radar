"""Канарейка C6 «ПЛАЦЕБО» (МП §12): случайные метки когорты → метрики у базового уровня.

Скремблированные тексты НЕ должны давать KNOWN disease_state (правила не должны
срабатывать на шуме). Обязан срабатывать КАЖДЫЙ прогон CI (маркер canary).
"""

from __future__ import annotations

import pytest
from eval.cohort_placebo import run_placebo

from tests.conftest import make_provenance

# 16 текстов: ≥15 для публикуемой метрики (МП §12); вымышленные клинические тексты
REAL_TEXTS = [
    "Confirmed pathogenic BRCA1/2 variant; mCRPC after progression on ARPI",
    "mHSPC high volume disease, treatment-naive, candidates for ADT",
    "nmCRPC with rapidly rising PSA; no distant metastases (M0)",
    "Metastatic castration-resistant prostate cancer after docetaxel",
    "мКРРПЖ после доцетаксела; патогенный вариант BRCA1/2",
    "Patients with mCRPC and measurable disease per RECIST 1.1, ECOG 0-1",
    "Progression on ARPI (enzalutamide) documented radiographically",
    "Castration-resistant disease without prior ARPI exposure",
    "Hormone-sensitive metastatic disease, newly diagnosed M1",
    "PSA progression per PCWG criteria; prior abiraterone",
    "Localized disease planned for radical prostatectomy, M0",
    "mHSPC after progression on ARPI — cohort B",
    "Metastatic castration-resistant, HRR gene alteration positive",
    "PSMA-avid lesions on PET; mCRPC after taxane",
    "мГЧРПЖ впервые выявленный, кандидат на АДТ в комбинации",
    "nmCRPC after progression on ARPI, bone-only disease",
]


def _prov(text: str) -> list:
    return [make_provenance(record_locator=f"pl-{abs(hash(text)) % 10_000:04d}")]


@pytest.mark.canary
def test_c6_placebo_noise_yields_no_known() -> None:
    """C6: скремблированные тексты не дают ложных KNOWN; настоящие — дают."""
    res = run_placebo(REAL_TEXTS, provenance_provider=_prov, seed=42)
    assert res.passed, f"rule-LF срабатывает на шуме: noise_known_rate={res.noise_known_rate}"
    assert res.noise_known_rate == 0.0
    # сенситивность: хотя бы на части настоящих текстов правила находят состояние
    assert res.real_known_rate > 0.5, f"правила слишком слабые: real_known_rate={res.real_known_rate}"
    # метрика со статусом и n записана (МП §11)
    assert res.verdict_metric is not None
    assert res.verdict_metric.status.value == "agreement"
    assert res.verdict_metric.n == len(REAL_TEXTS)
