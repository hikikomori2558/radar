"""Метрики ER (МП §S2): попарные precision/recall + B-cubed, recall по hard negatives.

Метрики пишутся в реестр СО СТАТУСОМ И n (МП §11). Эталон — перекрёстные ID
(EVIDENCE-позитивы) + hard negatives; n пар в Ф2 < 15 → метрика не публикуется
в деплой-гейты (не интерпретируема), статус EXPLORATORY.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from contracts.enums import MetricStatus
from contracts.metrics import MetricRecord

ER_REFERENCE_PATH = Path("data/golden/er_reference.json")
MIN_INTERPRETABLE_N = 15


@dataclass
class ErMetrics:
    pair_precision: float
    pair_recall: float
    b_cubed_precision: float
    b_cubed_recall: float
    hard_negative_violations: list[tuple[str, str]]
    n_pairs: int
    review_queue_size: int
    publishable: bool


def load_reference(path: Path = ER_REFERENCE_PATH) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def _predicted_pairs(clusters: dict[str, list[str]]) -> set[tuple[str, str]]:
    pairs: set[tuple[str, str]] = set()
    for raw_members in clusters.values():
        members = sorted(raw_members)
        for i, a in enumerate(members):
            for b in members[i + 1 :]:
                pairs.add((a, b))
    return pairs


def evaluate(
    clusters: dict[str, list[str]],
    review_queue_size: int,
    reference: dict[str, Any] | None = None,
) -> ErMetrics:
    ref = reference or load_reference()
    positives = {tuple(sorted(p)) for p in ref["positives"]}
    hard_negatives = {tuple(sorted(p)) for p in ref["hard_negatives"]}
    predicted = _predicted_pairs(clusters)

    tp = len(predicted & positives)
    fp = len(predicted - positives)
    fn = len(positives - predicted)
    precision = tp / (tp + fp) if (tp + fp) else 1.0
    recall = tp / (tp + fn) if (tp + fn) else 1.0
    violations = sorted(hard_negatives & predicted)

    # B-cubed по кластерам против эталонных групп (reference.clusters)
    bc_p, bc_r = b_cubed(clusters, ref.get("clusters", {}))

    n_pairs = len(positives) + len(hard_negatives)
    return ErMetrics(
        pair_precision=precision,
        pair_recall=recall,
        b_cubed_precision=bc_p,
        b_cubed_recall=bc_r,
        hard_negative_violations=violations,
        n_pairs=n_pairs,
        review_queue_size=review_queue_size,
        publishable=n_pairs >= MIN_INTERPRETABLE_N,
    )


def b_cubed(predicted: dict[str, list[str]], gold: dict[str, list[str]]) -> tuple[float, float]:
    """B-cubed precision/recall: |pred∩gold| на элемент — размер КЛАСТЕРА того же разбиения.

    Для каждого элемента: precision = |pred_cluster ∩ gold_cluster(rid)| / |pred_cluster|,
    recall = то же / |gold_cluster|; усреднение по элементам.
    """
    pred_of: dict[str, str] = {r: k for k, members in predicted.items() for r in members}
    gold_of: dict[str, str] = {r: k for k, members in gold.items() for r in members}
    common = set(pred_of) & set(gold_of)
    if not common:
        return 0.0, 0.0
    p_sum = 0.0
    r_sum = 0.0
    for rid in common:
        pred_cluster = predicted.get(pred_of[rid], [])
        gold_cluster = gold.get(gold_of[rid], [])
        overlap = len(set(pred_cluster) & set(gold_cluster))
        p_sum += overlap / len(pred_cluster) if pred_cluster else 0.0
        r_sum += overlap / len(gold_cluster) if gold_cluster else 0.0
    n = len(common)
    return p_sum / n, r_sum / n


def to_metric_record(m: ErMetrics, measured_at: str, phase: str = "Ф2") -> MetricRecord:
    """Метрика со статусом и n; n < 15 → EXPLORATORY и не публикуется в гейты."""
    return MetricRecord(
        metric_id="er.pair_precision",
        name="ER pair precision (rule-only, must-link)",
        status=MetricStatus.EVIDENCE if m.publishable else MetricStatus.EXPLORATORY,
        n=m.n_pairs,
        value=m.pair_precision,
        measured_at=date.fromisoformat(measured_at),
        phase=phase,
        note=None if m.publishable else "n < 15: метрика не интерпретируема (МП §12); эталон когорт — TODO_HUMAN",
    )
