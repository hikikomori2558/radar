"""Эвал rule-LF извлечения когорты на self-labeled наборе (F4.10, EXPLORATORY).

Набор: data/golden/cohort_extraction.jsonl — 44 текста (EN/RU), разметка авторов
команды (онколога не будет; см. docs/GOLDEN_LABELING.md). Метрики — EXPLORATORY:
это проверка правил, а не клиническая валидация; в деплой-гейт не идут.

Запуск: uv run python scripts/eval_cohort_extraction.py
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from contracts.base import FieldStatus
from contracts.enums import BiomarkerStatus, MetricStatus
from contracts.metrics import MetricRecord
from radar.cohort.extractor import extract_cohort
from tests.conftest import make_provenance

GOLDEN = Path("data/golden/cohort_extraction.jsonl")
REPORT = Path("eval/cohort_extraction_report.md")

SCALAR_FIELDS = ("disease_state", "metastasis", "hormone_sensitivity", "line_of_therapy", "progression_event")


def _scalar(predicted: object, status: FieldStatus, expected: object) -> bool:
    if expected == "conflict":
        return status is FieldStatus.CONFLICT
    if expected is None:
        return status is not FieldStatus.KNOWN
    return status is FieldStatus.KNOWN and predicted == expected


def evaluate() -> dict[str, MetricRecord]:
    rows = [json.loads(line) for line in GOLDEN.read_text(encoding="utf-8").splitlines() if line.strip()]
    prov = [make_provenance()]
    counters: dict[str, list[int]] = {}

    def bump(field: str, ok: bool) -> None:
        counters.setdefault(field, [0, 0])
        counters[field][1] += 1
        counters[field][0] += int(ok)

    for row in rows:
        ex = extract_cohort(row["text"], cohort_key_seed=row["text_id"], provenance=prov)
        labels = row["labels"]
        for field in SCALAR_FIELDS:
            if field not in labels:
                continue
            attr = getattr(ex.cohort, field)
            bump(field, _scalar(attr.value, attr.status, labels[field]))

        if "prior_therapy" in labels:
            got = sorted(ex.cohort.prior_therapy.value or [])
            bump(
                "prior_therapy",
                ex.cohort.prior_therapy.status is FieldStatus.KNOWN and got == sorted(labels["prior_therapy"]),
            )
        if "excluded_prior_therapy" in labels:
            got = sorted(ex.cohort.excluded_prior_therapy.value or [])
            bump("excluded_prior_therapy", got == sorted(labels["excluded_prior_therapy"]))
        if "excluded_biomarkers" in labels:
            got = sorted(ex.cohort.excluded_biomarkers.value or [])
            bump("excluded_biomarkers", got == sorted(labels["excluded_biomarkers"]))
        if "ecog" in labels:
            got = sorted(ex.cohort.ecog.value or [])
            bump("ecog", ex.cohort.ecog.status is FieldStatus.KNOWN and got == sorted(labels["ecog"]))
        for key, expected_status in labels.get("biomarkers", {}).items():
            field = ex.cohort.biomarkers.get(key)
            got = field.value.value if field is not None and field.status is FieldStatus.KNOWN and field.value else None
            bump(f"biomarker:{key}", got == BiomarkerStatus(expected_status).value)

    measured = date.today().isoformat()
    out: dict[str, MetricRecord] = {}
    for field, (ok, total) in sorted(counters.items()):
        # n < 15: метрика не интерпретируема — значение не публикуем (МП §12)
        interpretable = total >= 15
        out[field] = MetricRecord(
            metric_id=f"cohort_extraction.{field}.accuracy",
            name=f"rule-LF accuracy: {field} (self-labeled, EXPLORATORY)",
            status=MetricStatus.EXPLORATORY,
            n=total,
            value=round(ok / total, 4) if interpretable else None,
            measured_at=date.fromisoformat(measured),
            phase="Ф4",
            note=(
                "разметка авторов команды, не клиническая валидация; в гейт не идёт"
                if interpretable
                else f"n={total} < 15: не интерпретируема (МП §12); набл. {ok}/{total}"
            ),
        )
    return out


def render(metrics: dict[str, MetricRecord]) -> str:
    rows_count = sum(1 for line in GOLDEN.read_text(encoding="utf-8").splitlines() if line.strip())
    lines = [
        "# Эвал извлечения когорты (rule-LF, self-labeled)",
        "",
        f"Источник: `data/golden/cohort_extraction.jsonl` ({rows_count} текстов EN/RU, разметка",
        "авторов команды; онколог не выделен — см. `docs/GOLDEN_LABELING.md`).",
        "Статус всех метрик — **EXPLORATORY**: проверка правил, не клиническая валидация.",
        "",
        "| metric | n | value | note |",
        "|---|---|---|---|",
    ]
    lines.extend(f"| {m.metric_id} | {m.n} | {m.value} | {m.note} |" for m in metrics.values())
    total = [m for m in metrics.values() if m.n]
    mean = sum(m.value or 0.0 for m in total) / len(total) if total else 0.0
    lines.extend(["", f"Средняя точность по полям: **{mean:.3f}** (n полей = {len(total)})."])
    return "\n".join(lines)


def main() -> int:
    metrics = evaluate()
    REPORT.write_text(render(metrics) + "\n", encoding="utf-8")
    for m in metrics.values():
        print(f"{m.metric_id}: {m.value} (n={m.n})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
