"""Независимый верификатор hash-chain (МП §11). Полная реализация — Фаза 1."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class VerifyResult:
    ok: bool
    records: int = 0
    lines: list[str] = field(default_factory=list)


def verify_chain(chain_path: str = "data/artifacts/chain.jsonl") -> VerifyResult:
    """Пересчёт цепочки от genesis. На Ф0 цепь ещё не инициализирована (Ф1)."""
    if not Path(chain_path).exists():
        return VerifyResult(
            ok=True,
            lines=[f"chain отсутствует ({chain_path}); инициализация — Фаза 1"],
        )
    return VerifyResult(
        ok=False, lines=[f"chain найден, но верификатор реализуется в Фазе 1: {chain_path}"]
    )
