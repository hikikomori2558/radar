#!/usr/bin/env python3
"""Пайплайн обучения ER-энкодера (МП §S2/§14, Волна 6, issue #60) — PLUMBING_ONLY.

ВОЛНА 6 = ИНФРАСТРУКТУРА БЕЗ «НАСТОЯЩЕГО» ОБУЧЕНИЯ (решение ревью): реальные
кросс-реестровые пары (вторичные ID в достатке) появятся от парсеров —
TODO_HUMAN. Пока их < --data-min (150), прогон работает в режиме PLUMBING_ONLY:

- собирает тройки (nets/triplets.py) и фиксирует их хэш;
- НИКАКИХ метрик в отчёт, никакого слова «обучена»;
- модель НЕ регистрируется в реестре, гейт не вызывается.

Когда пары появятся: тот же скрипт (без --plumbing-only) обучает кандидата —
TripletMarginLoss margin 0.3, lr 2e-5, микробатч×accumulation, max_length=p99,
seed/версии библиотек в записи реестра (МП §14); деплой — только через гейт П5.

Запуск:
    uv run python scripts/train_encoder.py --from data/fixtures/snapshots/2026-09-30 \
        --to data/fixtures/snapshots/2026-10-31
"""

from __future__ import annotations

import argparse
import platform
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

MIN_GATE_PAIRS = 150  # contracts.metrics.MIN_GATE_N — гейт требует n ≥ 150
MAX_ENCODER_PARAMS = 50_000_000
DEFAULT_LR = "2e-5"
TRIPLET_MARGIN = 0.3


def lib_versions() -> dict[str, str]:
    from importlib import metadata

    names = ("sentence-transformers", "torch", "transformers", "safetensors", "numpy")
    return {name: metadata.version(name) for name in names if (name and _version_of(name))}


def _version_of(name: str) -> str | None:
    try:
        from importlib import metadata

        return metadata.version(name)
    except Exception:
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Train ER encoder (PLUMBING_ONLY on synthetic)")
    parser.add_argument("--from", dest="from_dir", required=True, help="снимок A")
    parser.add_argument("--to", dest="to_dir", required=True, help="снимок B")
    parser.add_argument("--out-dir", default=str(ROOT / "data" / "artifacts"))
    parser.add_argument("--data-min", type=int, default=MIN_GATE_PAIRS, help="минимум троек для РЕАЛЬНОГО обучения")
    parser.add_argument("--seed", type=int, default=13)
    parser.add_argument("--plumbing-only", action="store_true", help="форсировать инфраструктурный прогон")
    parser.add_argument("--model", default="intfloat/multilingual-e5-small")
    parser.add_argument("--epochs", type=int, default=1)
    args = parser.parse_args()

    from nets.triplets import build_triplets, load_pair

    mapped_a, mapped_b = load_pair(args.from_dir, args.to_dir)
    triplets = build_triplets(mapped_a, mapped_b)
    from radar.provenance.chain import canonical_json, sha256_hex

    triplets_sha = sha256_hex(canonical_json([t.__dict__ for t in triplets]))
    run_id = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    out_path = Path(args.out_dir) / f"train-{run_id}.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    plumbing_only = args.plumbing_only or len(triplets) < args.data_min
    payload: dict[str, object] = {
        "schema_version": "1.0",
        "created_at": datetime.now(UTC).isoformat(),
        "mode": "PLUMBING_ONLY" if plumbing_only else "candidate",
        "plumbing_only": plumbing_only,
        "triplets_n": len(triplets),
        "triplets_sha256": triplets_sha,
        "data_min": args.data_min,
        "seed": args.seed,
        "model_name": args.model,
        "snapshot_from": str(args.from_dir),
        "snapshot_to": str(args.to_dir),
        "lib_versions": lib_versions(),
        "reason": (
            f"нет эталонных пар достаточно ({len(triplets)} < {args.data_min}) — "
            "реальное обучение после парсеров (TODO_HUMAN)"
            if plumbing_only
            else "данных достаточно — кандидат обучается, деплой ТОЛЬКО через гейт П5"
        ),
    }
    if plumbing_only:
        # PLUMBING_ONLY: НИКАКИХ метрик и слова «обучена»; модель не регистрируется
        from radar.provenance.atomic import atomic_write_json

        atomic_write_json(out_path, payload)
        print(f"PLUMBING_ONLY: {out_path} | троек: {len(triplets)} ({payload['reason']})")
        return 0

    return _real_training(args, triplets, payload, out_path)


def _real_training(args: argparse.Namespace, triplets: list, payload: dict, out_path: Path) -> int:
    """Режим кандидата: обучающий цикл на тройках + регистрация (НЕ деплой)."""
    import random

    import torch
    from nets.encoder import Encoder
    from nets.registry import ModelRecord, register_model, weights_hash
    from radar.provenance.atomic import atomic_write_json
    from torch.utils.data import DataLoader, Dataset

    random.seed(args.seed)
    torch.manual_seed(args.seed)
    encoder = Encoder(args.model)
    texts_p99 = max(len(text.split()) for text in (triplets[0].anchor_text, triplets[0].positive_text))
    memory = encoder.memory_peak_estimate([t.anchor_text for t in triplets[:16]])

    class _PairsDataset(Dataset):
        def __len__(self) -> int:
            return len(triplets)

        def __getitem__(self, item: int) -> tuple[str, str, str]:
            triplet = triplets[item]
            return triplet.anchor_text, triplet.positive_text, triplet.negative_text

    loader = DataLoader(_PairsDataset(), batch_size=8, shuffle=True, generator=torch.Generator().manual_seed(args.seed))
    optimizer = torch.optim.AdamW(encoder._load().parameters(), lr=float(DEFAULT_LR))
    loss_fn = torch.nn.TripletMarginLoss(margin=TRIPLET_MARGIN)
    final_loss = 0.0
    for _epoch in range(args.epochs):
        for anchor, positive, negative in loader:
            emb = [torch.tensor(v) for v in encoder.encode(list(anchor) + list(positive) + list(negative))]
            anchor_v, positive_v, negative_v = (
                torch.stack(emb[: len(anchor)]),
                torch.stack(emb[len(anchor) : 2 * len(anchor)]),
                torch.stack(emb[2 * len(anchor) :]),
            )
            loss = loss_fn(anchor_v, positive_v, negative_v)
            loss.backward()
            optimizer.step()
            optimizer.zero_grad()
            final_loss = float(loss.detach())

    weights_path = out_path.with_suffix(".safetensors")
    try:
        encoder._load().save(str(weights_path.parent), safe_serialization=True)
    except Exception as exc:
        payload["error"] = f"веса не сохранены: {exc}"
        atomic_write_json(out_path, payload)
        return 1
    record = ModelRecord(
        name="er-encoder",
        version=f"cand-{out_path.stem}",
        kind="encoder",
        params=sum(p.numel() for p in encoder._load().parameters()),
        weights_sha256=weights_hash(weights_path),
        weights_format="safetensors",
        target_machine=platform.machine(),
        metrics=[],  # метрики — только после эвала на эталоне; деплой через гейт П5
        train_data_hash=payload["triplets_sha256"],
        trained_at=payload["created_at"],
        code_version="v2",
        seed=args.seed,
        lib_versions=payload["lib_versions"],
        max_length_p99=texts_p99,
        plumbing_only=False,
    )
    register_model(record, registry_path=out_path.parent.parent / "models" / "registry.json")
    payload["train_final_loss"] = final_loss
    payload["weights"] = str(weights_path)
    payload["data_hash"] = payload["triplets_sha256"]  # данные = тройки (одна хэш-подпись)
    atomic_write_json(out_path, payload)
    print(f"CANDIDATE: {out_path} | loss {final_loss:.4f} | деплой — только через гейт П5 (nets/gate.py)")
    _ = memory
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
