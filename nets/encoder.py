"""Обёртка ER-энкодера (МП §14): малый мультиязычный, ленивая загрузка.

Модуль импортируется ВСЕГДА (ядро не зависит от nets); тяжёлые зависимости
(sentence_transformers, torch) — только внутри методов. Модель ≤ 50M параметров
(validate_record реестра); выбор конкретной — замером на эталоне связывания
(МП §S2: candidates multilingual-e5-small / bge-m3), не «на глаз».
"""

from __future__ import annotations


class EncoderError(RuntimeError):
    """Нет nets-зависимостей (rule-only деградация легальна, МП §14 п.Fallback)."""


DEFAULT_MODEL = "intfloat/multilingual-e5-small"
MAX_ENCODER_PARAMS = 50_000_000  # дублирует nets.registry — для проверки до загрузки


class Encoder:
    """Ленивая обёртка sentence-transformers; encode() → список векторов (list[float])."""

    def __init__(self, model_name: str = DEFAULT_MODEL):
        self.model_name = model_name
        self._model: object | None = None

    def _load(self) -> object:
        if self._model is not None:
            return self._model
        try:
            from sentence_transformers import SentenceTransformer  # тяжёлая зависимость — лениво
        except ImportError as exc:
            raise EncoderError(
                "nets-зависимости не установлены (uv sync --extra nets) — ER остаётся rule-only (МП §14)"
            ) from exc
        self._model = SentenceTransformer(self.model_name)
        return self._model

    def encode(self, texts: list[str], *, seed: int = 13) -> list[list[float]]:
        """Векторы текстов; детерминизм — фиксация seed инференса (П9)."""
        import torch  # импорт только здесь: ядро без nets работает

        torch.manual_seed(seed)
        model = self._load()
        embeddings = model.encode(texts, normalize_embeddings=True, show_progress_bar=False)
        return [[float(x) for x in vector] for vector in embeddings]

    def memory_peak_estimate(self, sample_texts: list[str]) -> dict[str, int]:
        """Прогон-замер пика памяти (МП §14: до полного обучения); CPU — RSS-приращение."""
        import resource

        import torch

        torch.manual_seed(13)
        before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        model = self._load()
        model.encode(sample_texts[:16], show_progress_bar=False)
        after = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        peak = {"rss_delta_kb": max(after - before, 0)}
        if torch.cuda.is_available():
            peak["cuda_peak_bytes"] = int(torch.cuda.max_memory_allocated())
        return peak
