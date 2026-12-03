"""ER-голова: лимит ≤1M, шаг обучения снижает triplet-loss, safetensors round-trip."""

from __future__ import annotations

from pathlib import Path

import pytest

torch = pytest.importorskip("torch")


def test_head_parameter_cap() -> None:
    from nets.head import build_head, count_parameters

    head = build_head(384)
    assert count_parameters(head) <= 1_000_000


def test_one_optimization_step_reduces_loss() -> None:
    from nets.head import build_head
    from torch.nn import functional

    torch.manual_seed(1)
    head = build_head(16, hidden=8, out=4)
    anchor = torch.randn(32, 16)
    positive = anchor + 0.01 * torch.randn(32, 16)
    negative = torch.randn(32, 16)
    optimizer = torch.optim.AdamW(head.parameters(), lr=1e-2)

    def loss_value() -> float:
        loss = functional.triplet_margin_loss(head(anchor), head(positive), head(negative), margin=0.3)
        return float(loss)

    before = loss_value()
    for _ in range(20):
        loss = functional.triplet_margin_loss(head(anchor), head(positive), head(negative), margin=0.3)
        optimizer.zero_grad()
        loss.backward()
        optimizer.step()
    assert loss_value() < before


def test_safetensors_roundtrip(tmp_path: Path) -> None:
    from nets.head import build_head
    from safetensors.torch import load_file, save_file

    head = build_head(16, hidden=8, out=4)
    path = tmp_path / "head.safetensors"
    save_file({key: value.contiguous() for key, value in head.state_dict().items()}, str(path))
    loaded = load_file(str(path))
    assert set(loaded) == set(head.state_dict())
