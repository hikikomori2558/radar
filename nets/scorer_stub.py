"""Заглушка скорера пар (rule-only деградация): кандидатов не предлагает.

Микросеть подключается сюда после прохождения гейта (П5); до того — пусто,
а текстовые совпадения идут в review_queue (radar.resolve.engine).
"""

from __future__ import annotations

from radar.normalize.engine import NormalizedRecord
from radar.resolve.engine import ResolutionEdge


class CandidateScorer:
    """Протокол скорера кандидатов ER. Реализация на микросети — после гейта."""

    name = "stub-rule-only"
    version = "0.1.0"
    model_available = False

    def candidates(self, records: dict[str, NormalizedRecord], top_k: int = 10) -> list[ResolutionEdge]:
        """Пусто: без эталона сеть не предлагается (МП §S2, честная пометка)."""
        del records, top_k
        return []
