"""Eval ER-головы на cluster-split test и деплой-гейт П5 (B4).

Baseline — замороженный энкодер (text-only cosine, без ID): первый деплой
идёт против rule-only baseline (`baseline_is_rule_only=True`). Кандидат
сравнивается на ОДНИХ парах; paired bootstrap по correctness. PASS →
`promote_model` (веса/порог/gate_id); FAIL/NOT_EVALUABLE → кандидат остаётся
plumbing, вердикт пишется в цепь.

Запуск: uv run python scripts/eval_er_head.py --pairs data/artifacts/pairs
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any, cast

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from typing import TYPE_CHECKING  # noqa: E402

from contracts.enums import GateVerdict, MetricStatus  # noqa: E402
from contracts.metrics import MetricRecord  # noqa: E402
from nets.gate import bootstrap_deltas, deploy_gate  # noqa: E402
from nets.registry import promote_model  # noqa: E402
from radar.paths import project_root  # noqa: E402
from radar.provenance.chain import HashChain  # noqa: E402

if TYPE_CHECKING:
    import numpy as np

CLASS_RE = re.compile(r"^(?:ictrp|ctgov|chictr|jrct):([A-Za-z]+)")


def _rows(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _embed(texts: list[str], model_name: str) -> dict[str, np.ndarray]:
    import numpy as np
    from sentence_transformers import SentenceTransformer

    model = SentenceTransformer(model_name)
    vectors = model.encode(texts, batch_size=32, normalize_embeddings=True, show_progress_bar=False)
    return {text: np.asarray(vector, dtype=np.float32) for text, vector in zip(texts, vectors, strict=True)}


def _stack(rows: list[dict[str, Any]], vectors: dict[str, np.ndarray], key: str) -> np.ndarray:
    import numpy as np

    return np.stack([vectors[row[key]] for row in rows])


def _head_scores(
    rows: list[dict[str, Any]], vectors: dict[str, np.ndarray], head: Any
) -> tuple[np.ndarray, np.ndarray]:
    import torch

    with torch.no_grad():
        anchor = head(torch.tensor(_stack(rows, vectors, "anchor_text"))).numpy()
        positive = head(torch.tensor(_stack(rows, vectors, "positive_text"))).numpy()
        negative = head(torch.tensor(_stack(rows, vectors, "negative_text"))).numpy()
    return (anchor * positive).sum(1), (anchor * negative).sum(1)


def _cosine_scores(rows: list[dict[str, Any]], vectors: dict[str, np.ndarray]) -> tuple[np.ndarray, np.ndarray]:
    anchor = _stack(rows, vectors, "anchor_text")
    positive = _stack(rows, vectors, "positive_text")
    negative = _stack(rows, vectors, "negative_text")
    return (anchor * positive).sum(1), (anchor * negative).sum(1)


def _candidate(registry_path: Path) -> dict[str, Any]:
    registry = json.loads(registry_path.read_text(encoding="utf-8"))
    entries = [e for e in registry.get("er-head", []) if e.get("plumbing_only")]
    if not entries:
        raise SystemExit("нет plumbing-кандидата er-head: сначала train_head --register")
    return cast(dict[str, Any], entries[-1])


def _margin_pairs(cand_pos: Any, cand_neg: Any, base_pos: Any, base_neg: Any) -> list[tuple[float, float]]:
    """Парные margins (pos−neg): непрерывная метрика вместо 0/1 для bootstrap."""
    return [
        (float(cp - cn), float(bp - bn)) for cp, cn, bp, bn in zip(cand_pos, cand_neg, base_pos, base_neg, strict=True)
    ]


def _class_of(anchor_id: str) -> str:
    match = CLASS_RE.match(anchor_id)
    return match.group(1).upper() if match else "OTHER"


def evaluate(*, pairs_dir: Path, registry_path: Path, chain_path: Path) -> dict[str, Any]:  # noqa: PLR0915
    from nets.head import build_head
    from safetensors.torch import load_file

    test_rows = _rows(pairs_dir / "test.jsonl")
    if not test_rows:
        raise SystemExit("нет test-пар — стоп-гейт B2 не пройден")
    entry = _candidate(registry_path)
    weights = project_root() / str(entry.get("weights_path") or "models/er-head/current/head.safetensors")
    meta_path = weights.parent / "meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    model_name = str((entry.get("base_encoder") or {}).get("name") or meta.get("base_encoder"))
    dim = int((entry.get("base_encoder") or {}).get("dim") or meta.get("dim") or 0)
    if not model_name or not dim:
        raise SystemExit("в записи кандидата нет base_encoder name/dim")
    texts = sorted({row[key] for row in test_rows for key in ("anchor_text", "positive_text", "negative_text")})
    vectors = _embed(texts, model_name)
    head = build_head(dim)
    head.load_state_dict(load_file(str(weights)))
    head.eval()

    cand_pos, cand_neg = _head_scores(test_rows, vectors, head)
    base_pos, base_neg = _cosine_scores(test_rows, vectors)
    cand_ok = cand_pos > cand_neg
    base_ok = base_pos > base_neg
    cand_margin = cand_pos - cand_neg
    base_margin = base_pos - base_neg
    accuracy = float(cand_ok.mean())
    baseline_accuracy = float(base_ok.mean())
    classes = Counter(_class_of(row["anchor_id"]) for row in test_rows)
    per_class_n = dict(sorted(classes.items()))
    per_class_acc = {
        name: float(cand_ok[[i for i, row in enumerate(test_rows) if _class_of(row["anchor_id"]) == name]].mean())
        for name in classes
    }
    worst = min((acc for name, acc in per_class_acc.items() if classes[name] >= 15), default=None)
    measured = date.today()
    candidate_metric = MetricRecord(
        metric_id=f"er-head-{entry['version']}",
        name="er-head test accuracy",
        status=MetricStatus.EVIDENCE,
        n=len(test_rows),
        value=round(accuracy, 6),
        measured_at=measured,
        phase="B4-ER",
    )
    baseline_metric = MetricRecord(
        metric_id="er-baseline-frozen-cosine",
        name="frozen encoder cosine accuracy",
        status=MetricStatus.EVIDENCE,
        n=len(test_rows),
        value=round(baseline_accuracy, 6),
        measured_at=measured,
        phase="B4-ER",
    )
    paired = [(1.0 if c else 0.0, 1.0 if b else 0.0) for c, b in zip(cand_ok, base_ok, strict=True)]
    margin_pairs = _margin_pairs(cand_pos, cand_neg, base_pos, base_neg)
    margin_deltas = bootstrap_deltas(margin_pairs)
    result = deploy_gate(
        candidate_metric,
        baseline_metric,
        paired_scores=paired,
        chain=HashChain(chain_path),
        baseline_is_rule_only=True,
        per_class_n=per_class_n,
        worst_class_f1=worst,
        measured_at=measured,
    )
    summary: dict[str, Any] = {
        "candidate": entry["version"],
        "n": len(test_rows),
        "accuracy": round(accuracy, 4),
        "baseline_accuracy": round(baseline_accuracy, 4),
        "mean_margin": round(float(cand_margin.mean()), 4),
        "baseline_mean_margin": round(float(base_margin.mean()), 4),
        "margin_delta": round(sum(margin_deltas) / len(margin_deltas), 4),
        "per_class_n": per_class_n,
        "per_class_accuracy": {k: round(v, 4) for k, v in per_class_acc.items()},
        "worst_class_accuracy": round(worst, 4) if worst is not None else None,
        "verdict": result.verdict.value,
        "reason": result.reason,
    }
    if result.verdict is GateVerdict.PASS:
        threshold = 0.5
        val_path = pairs_dir / "val.jsonl"
        import numpy as np

        if val_path.exists():
            val_rows = _rows(val_path)
            if val_rows:
                missing = sorted(
                    {row[key] for row in val_rows for key in ("anchor_text", "positive_text", "negative_text")}
                    - set(vectors)
                )
                val_vectors = {**vectors, **_embed(missing, model_name)} if missing else vectors
                pos, _ = _head_scores(val_rows, val_vectors, head)
                threshold = round(float(np.quantile(pos, 0.1)), 6)
        promoted = promote_model(
            "er-head",
            str(entry["version"]),
            result,
            registry_path=registry_path,
            score_threshold=threshold,
            weights_path=str(weights.relative_to(project_root())),
            head_arch={"dim": dim, "hidden": 256, "out": 128},
        )
        summary["score_threshold"] = promoted.score_threshold
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Eval ER-головы + гейт П5")
    parser.add_argument("--pairs", default="data/artifacts/pairs")
    parser.add_argument("--registry", default=str(project_root() / "models" / "registry.json"))
    parser.add_argument("--chain", default=str(project_root() / "data" / "run" / "chain.jsonl"))
    parser.add_argument("--report", default="")
    args = parser.parse_args(argv)
    summary = evaluate(pairs_dir=Path(args.pairs), registry_path=Path(args.registry), chain_path=Path(args.chain))
    if args.report:
        Path(args.report).write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if summary["verdict"] == GateVerdict.PASS.value else 1


if __name__ == "__main__":
    sys.exit(main())
