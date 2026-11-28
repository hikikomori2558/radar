"""Self-labeled набор когорт (F4.10): валидность данных и работоспособность эвала."""

from __future__ import annotations

import json
from pathlib import Path

from scripts.eval_cohort_extraction import evaluate

GOLDEN = Path("data/golden/cohort_extraction.jsonl")


def test_dataset_shape_and_status() -> None:
    """≥40 строк, у каждой — текст, язык, разметка и честный статус EXPLORATORY."""
    rows = [json.loads(line) for line in GOLDEN.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(rows) >= 40
    assert {row["lang"] for row in rows} == {"en", "ru"}
    for row in rows:
        assert row["label_status"] == "EXPLORATORY"
        assert row["labeler"] == "author-team"
        assert row["text"].strip()
        assert row["labels"]


def test_eval_produces_exploratory_metrics() -> None:
    """Эвал считает метрики со статусом EXPLORATORY и n из набора."""
    metrics = evaluate()
    assert metrics, "эвал не вернул ни одной метрики"
    assert all(m.status.value == "exploratory" for m in metrics.values())
    ds = metrics["disease_state"]
    assert ds.n is not None and ds.n >= 15
    # значения не «красивее» факта: точность 1.0 допустима на dev, но помечена в отчёте
    assert ds.value is not None
