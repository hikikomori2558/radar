"""Обучаемая ER-голова поверх замороженного энкодера (≤1M параметров, ADR-0019).

Голова: Linear(dim→hidden) → GELU → Linear(hidden→out) → L2-normalize.
Триплет-лосс на нормализованных эмбеддингах; сам энкодер не обучается и
фиксируется в meta (name/version/hash) — это внешняя зависимость.
"""

from __future__ import annotations

from typing import Any


def build_head(dim: int, hidden: int = 256, out: int = 128) -> Any:
    """Создать ErHead; torch импортируется лениво (ядро работает без nets)."""
    from torch import nn

    class ErHead(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.net = nn.Sequential(
                nn.Linear(dim, hidden),
                nn.GELU(),
                nn.Linear(hidden, out),
            )

        def forward(self, x: Any) -> Any:
            from torch.nn import functional

            return functional.normalize(self.net(x), dim=-1)

    return ErHead()


def count_parameters(module: Any) -> int:
    return int(sum(parameter.numel() for parameter in module.parameters()))
