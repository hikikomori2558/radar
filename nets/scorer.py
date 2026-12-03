"""Сервисный ER-скоринг микросетью (B4): кандидаты для resolve, не слияние.

Голова + замороженный e5; текст — общий `nets.text.record_text` (без train/serve
skew). Кандидат = пара trial-записей со сходством ≥ score_threshold; слияние
решает resolve (veto/ID-правила), поэтому score — только предложение.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol, cast

from radar.normalize.engine import NormalizedRecord
from radar.resolve.engine import ResolutionEdge

from nets.registry import ModelRecord, served_model, weights_hash, weights_path_of
from nets.text import record_text


class _EncoderLike(Protocol):
    def encode(self, texts: list[str], *, seed: int = 13) -> list[list[float]]: ...


class _HeadLike(Protocol):
    def __call__(self, tensor: Any) -> Any: ...


class ServedScorer:
    """Кандидаты ER по сервисной модели; веса проверяются по sha256."""

    name = "er-head"
    model_available = True

    def __init__(
        self,
        model: ModelRecord,
        *,
        encoder: _EncoderLike | None = None,
        head: _HeadLike | None = None,
    ) -> None:
        self.model = model
        self.version = model.version
        threshold = model.score_threshold if model.score_threshold is not None else 0.5
        self.threshold = float(threshold)
        base = model.base_encoder or {}
        self.model_name = str(base.get("name") or "")
        self.dim = int(cast(Any, base.get("dim")) or 0)
        weights = weights_path_of(model)
        if weights is None or not weights.exists():
            raise ValueError("у модели нет файла весов")
        if weights_hash(weights) != model.weights_sha256:
            raise ValueError("sha256 весов не совпадает с записью реестра")
        self._weights = weights
        self._encoder = encoder
        self._head = head

    def _load(self) -> tuple[_EncoderLike, _HeadLike]:
        if self._head is not None and self._encoder is not None:
            return self._encoder, self._head
        from safetensors.torch import load_file

        from nets.head import build_head

        if self._head is None:
            head = build_head(self.dim)
            head.load_state_dict(load_file(str(self._weights)))
            head.eval()
            self._head = head
        if self._encoder is None:
            from nets.encoder import Encoder

            self._encoder = Encoder(self.model_name)
        return self._encoder, self._head

    def candidates(self, records: dict[str, NormalizedRecord], top_k: int = 10) -> list[ResolutionEdge]:
        """Пары с сходством ≥ порога; по top_k на запись, детерминированная сортировка."""
        if top_k <= 0:
            return []
        trials = [
            (rid, record)
            for rid, record in sorted(records.items())
            if record.kind == "trial" and record_text(record.fields).strip()
        ]
        if len(trials) < 2:
            return []
        encoder, head = self._load()
        import torch

        texts = [record_text(record.fields) for _, record in trials]
        vectors = torch.tensor(encoder.encode(texts))
        with torch.no_grad():
            embedded = head(vectors)
        similarity = (embedded @ embedded.T).tolist()
        ids = [rid for rid, _ in trials]
        best: dict[tuple[str, str], float] = {}
        for i, rid_a in enumerate(ids):
            order = sorted(
                (j for j in range(len(ids)) if j != i and similarity[i][j] >= self.threshold),
                key=lambda j: (-similarity[i][j], ids[j]),
            )[:top_k]
            for j in order:
                a, b = sorted((rid_a, ids[j]))
                best[(a, b)] = max(best.get((a, b), float("-inf")), float(similarity[i][j]))
        return [
            ResolutionEdge(a=a, b=b, basis="net_score", score=round(score, 6), model_version=self.version)
            for (a, b), score in sorted(best.items())
        ]


def scorer_for_registry(registry_path: Path | None = None) -> tuple[ServedScorer | None, str]:
    """(скоринг, статус): served | rule_only (нет PASS-модели) | unavailable (сбой весов/зависимостей)."""
    try:
        model = served_model("er-head", registry_path)
    except (OSError, ValueError):
        return None, "unavailable"
    if model is None:
        return None, "rule_only"
    try:
        return ServedScorer(model), "served"
    except (ImportError, OSError, ValueError):
        return None, "unavailable"
