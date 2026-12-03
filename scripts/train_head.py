"""Обучение ER-головы на парах (frozen multilingual-e5-small + MLP ≤1M).

PLUMBING-режим больше не нужен: пары добыты ICTRP↔CT.gov (B2). Кандидат
регистрируется с metrics=[] и plumbing_only=True — served_model его не отдаёт
до гейта B4. Артефакты: модели/models/er-head/<version>/, registry.json.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import random
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from typing import TYPE_CHECKING  # noqa: E402

if TYPE_CHECKING:
    import numpy as np

DEFAULT_MODEL = "intfloat/multilingual-e5-small"
SEED = 13
MARGIN = 0.3
LR = 1e-3


def _encoder_provenance(model_name: str) -> dict[str, Any]:
    """Версия и sha256 файла весов замороженного энкодера (HF cache)."""
    hf_home = Path(os.environ.get("HF_HOME", str(Path.home() / ".cache" / "huggingface")))
    hub = hf_home / "hub" / f"models--{model_name.replace('/', '--')}"
    refs = hub / "refs" / "main"
    revision = refs.read_text(encoding="utf-8").strip() if refs.exists() else None
    weights = hub / "snapshots" / revision / "model.safetensors" if revision else None
    digest = hashlib.sha256(weights.read_bytes()).hexdigest() if weights is not None and weights.exists() else None
    return {"revision": revision, "weights_sha256": digest}


def _read_rows(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _texts(rows: list[dict[str, Any]]) -> list[str]:
    return sorted({row[key] for row in rows for key in ("anchor_text", "positive_text", "negative_text")})


def _embed(texts: list[str], model_name: str) -> dict[str, np.ndarray]:
    import numpy as np
    from sentence_transformers import SentenceTransformer

    model = SentenceTransformer(model_name)
    vectors = model.encode(texts, batch_size=32, normalize_embeddings=True, show_progress_bar=False)
    return {text: np.asarray(vector, dtype=np.float32) for text, vector in zip(texts, vectors, strict=True)}


def _tensor(rows: list[dict[str, Any]], vectors: dict[str, np.ndarray], key: str) -> Any:
    import numpy as np
    import torch

    return torch.tensor(np.stack([vectors[row[key]] for row in rows]))


def _accuracy(rows: list[dict[str, Any]], vectors: dict[str, np.ndarray], head: Any) -> float:
    import torch

    if not rows:
        return 0.0
    with torch.no_grad():
        anchor = head(_tensor(rows, vectors, "anchor_text"))
        positive = head(_tensor(rows, vectors, "positive_text"))
        negative = head(_tensor(rows, vectors, "negative_text"))
        correct = ((anchor - positive).pow(2).sum(1) < (anchor - negative).pow(2).sum(1)).float().mean()
    return float(correct)


def train(
    *,
    pairs_dir: Path,
    model_name: str,
    epochs: int,
    out_dir: Path,
    register: bool,
) -> dict[str, Any]:
    import numpy as np
    import torch
    from nets.head import build_head, count_parameters
    from nets.registry import ModelRecord, register_model, weights_hash
    from safetensors.torch import save_file

    train_rows = _read_rows(pairs_dir / "train.jsonl")
    val_rows = _read_rows(pairs_dir / "val.jsonl")
    if not train_rows:
        raise SystemExit("нет train-пар — сначала B2 (mine_pairs)")
    texts = _texts(train_rows + val_rows)
    vectors = _embed(texts, model_name)
    dim = int(next(iter(vectors.values())).shape[0])
    torch.manual_seed(SEED)
    random.seed(SEED)
    np.random.seed(SEED)
    head = build_head(dim)
    params = count_parameters(head)
    if params > 1_000_000:
        raise SystemExit(f"голова {params} параметров > 1M (ADR-0019)")
    optimizer = torch.optim.AdamW(head.parameters(), lr=LR)
    best_val, best_state, patience = -1.0, None, 0
    for epoch in range(1, epochs + 1):
        head.train()
        permutation = list(range(len(train_rows)))
        random.Random(SEED + epoch).shuffle(permutation)  # noqa: S311 — seed фиксирован
        anchor = head(_tensor([train_rows[i] for i in permutation], vectors, "anchor_text"))
        positive = head(_tensor([train_rows[i] for i in permutation], vectors, "positive_text"))
        negative = head(_tensor([train_rows[i] for i in permutation], vectors, "negative_text"))
        loss = torch.nn.functional.triplet_margin_loss(anchor, positive, negative, margin=MARGIN)
        optimizer.zero_grad()
        loss.backward()  # type: ignore[no-untyped-call]
        optimizer.step()
        head.eval()
        score = _accuracy(val_rows, vectors, head)
        if score > best_val:
            best_val, best_state, patience = score, {k: v.clone() for k, v in head.state_dict().items()}, 0
        else:
            patience += 1
            if patience >= 3:
                break
    if best_state is not None:
        head.load_state_dict(best_state)
    out_dir.mkdir(parents=True, exist_ok=True)
    weights_path = out_dir / "head.safetensors"
    save_file({key: value.contiguous() for key, value in head.state_dict().items()}, str(weights_path))
    train_hash = hashlib.sha256((pairs_dir / "train.jsonl").read_bytes()).hexdigest()
    record = ModelRecord(
        name="er-head",
        version=datetime.now(UTC).strftime("%Y%m%d%H%M%S"),
        kind="mlp_scorer",
        params=params,
        weights_sha256=weights_hash(weights_path),
        weights_format="safetensors",
        target_machine="cpu",
        metrics=[],
        train_data_hash=train_hash,
        trained_at=datetime.now(UTC).isoformat(timespec="seconds"),
        code_version=platform.python_version(),
        seed=SEED,
        max_length_p99=None,
        plumbing_only=True,
        base_encoder={"name": model_name, "dim": dim, **_encoder_provenance(model_name)},
    )
    meta = {
        "base_encoder": model_name,
        "base_encoder_provenance": _encoder_provenance(model_name),
        "dim": dim,
        "params": params,
        "val_triplet_accuracy": round(best_val, 4),
        "train_pairs": len(train_rows),
        "val_pairs": len(val_rows),
        "margin": MARGIN,
        "lr": LR,
        "seed": SEED,
    }
    (out_dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if register:
        register_model(record, registry_path=ROOT / "models" / "registry.json")
    return {"record": record, "meta": meta, "weights": str(weights_path)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Обучение ER-головы (frozen encoder + MLP ≤1M)")
    parser.add_argument("--pairs", default="data/artifacts/pairs")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--epochs", type=int, default=20)
    parser.add_argument("--out", default="models/er-head/current")
    parser.add_argument("--register", action="store_true")
    args = parser.parse_args(argv)
    result = train(
        pairs_dir=Path(args.pairs),
        model_name=args.model,
        epochs=args.epochs,
        out_dir=Path(args.out),
        register=args.register,
    )
    meta = result["meta"]
    print(f"head: {result['weights']} | params: {meta['params']} | val: {meta['val_triplet_accuracy']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
