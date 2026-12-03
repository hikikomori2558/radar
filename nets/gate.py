"""Гейт деплоя микросетей (МП П5, §12, §S2): same-set + paired bootstrap.

Без эталона (EVIDENCE, n ≥ 150, worst-class ≥ 0.25, per-class n ≥ 15) —
GateVerdict.NOT_EVALUABLE: сервисная ветка остаётся rule-only, и это
ЗАФИКСИРОВАНО в цепи (GateVerdictRecord; float'ы сериализуются строками).
"""

from __future__ import annotations

import json
import math
import random
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date

from contracts.enums import ChainRecordType, GateVerdict
from contracts.metrics import MIN_GATE_N, MIN_INTERPRETABLE_N, GateVerdictRecord, MetricRecord
from radar.provenance.chain import HashChain

BOOTSTRAP_N = 2000
MIN_DELTA = 0.05
MIN_P_POSITIVE = 0.95
MIN_WORST_CLASS_F1 = 0.25


@dataclass
class GateResult:
    gate_id: str
    verdict: GateVerdict
    reason: str
    metrics: list[MetricRecord]
    fail_path: str  # что делает система при FAIL (П10)
    measured_at: date = field(default_factory=date.today)

    def record(self) -> GateVerdictRecord:
        return GateVerdictRecord(
            gate_id=self.gate_id,
            verdict=self.verdict,
            metrics=self.metrics,
            fail_path=self.fail_path,
            measured_at=self.measured_at,
        )


def deploy_gate(
    candidate_metric: MetricRecord | None,
    served_metric: MetricRecord | None,
    paired_scores: list[tuple[float, float]] | None = None,
    gate_id: str = "P5-model-deploy",
    chain: HashChain | None = None,
    *,
    baseline_is_rule_only: bool = False,
    per_class_n: dict[str, int] | None = None,
    worst_class_f1: float | None = None,
    measured_at: date | None = None,
) -> GateResult:
    """Решение о замене сервисной модели.

    paired_scores — метрики кандидата и текущей на ОДНОМ наборе (same-set);
    парный bootstrap 2000 ресэмплов; деплой при Δ ≥ 0.05 и P(Δ>0) ≥ 0.95.
    `baseline_is_rule_only=True` — первый деплой: эталон не модель реестра, а
    воспроизводимый rule-only baseline (его метрика всё равно EVIDENCE/n≥150).
    """
    fail_path = "остаёмся на текущей модели; кандидат архивируется (не удаляется); FAIL пишется в цепь"
    if candidate_metric is None or served_metric is None:
        return _result(
            gate_id,
            GateVerdict.NOT_EVALUABLE,
            "нет эталона или метрики кандидата/сервисной",
            metrics=[],
            fail_path=fail_path,
            chain=chain,
            measured_at=measured_at,
        )
    checks: list[tuple[bool, str, list[MetricRecord]]] = [
        (
            not candidate_metric.gate_allowed,
            f"метрика кандидата не допущена в гейт (status={candidate_metric.status.value}, n={candidate_metric.n})",
            [candidate_metric],
        ),
        (
            not baseline_is_rule_only and not served_metric.gate_allowed,
            f"метрика сервисной модели не EVIDENCE n≥{MIN_GATE_N} "
            f"(status={served_metric.status.value}, n={served_metric.n})",
            [candidate_metric, served_metric],
        ),
        (
            per_class_n is not None and any(n < MIN_INTERPRETABLE_N for n in per_class_n.values()),
            f"per-class n < {MIN_INTERPRETABLE_N}: {per_class_n}",
            [candidate_metric, served_metric],
        ),
        (
            worst_class_f1 is not None and (not math.isfinite(worst_class_f1) or worst_class_f1 < MIN_WORST_CLASS_F1),
            f"worst-class F1={worst_class_f1} < {MIN_WORST_CLASS_F1} (МП П5)",
            [candidate_metric, served_metric],
        ),
        (
            paired_scores is None or len(paired_scores) < MIN_GATE_N,
            f"same-set выборка n={len(paired_scores or [])} < {MIN_GATE_N} (П5)",
            [candidate_metric, served_metric],
        ),
        (
            paired_scores is not None
            and not all(math.isfinite(candidate) and math.isfinite(served) for candidate, served in paired_scores),
            "same-set содержит NaN/inf — метрика не интерпретируема",
            [candidate_metric, served_metric],
        ),
    ]
    failed = next((item for item in checks if item[0]), None)
    if failed is not None:
        return _result(
            gate_id,
            GateVerdict.NOT_EVALUABLE,
            failed[1],
            metrics=failed[2],
            fail_path=fail_path,
            chain=chain,
            measured_at=measured_at,
        )
    assert paired_scores is not None  # проверено выше
    deltas = bootstrap_deltas(paired_scores)
    mean_delta = sum(deltas) / len(deltas)
    p_positive = sum(1 for d in deltas if d > 0) / len(deltas)
    ok = mean_delta >= MIN_DELTA and p_positive >= MIN_P_POSITIVE
    return _result(
        gate_id,
        GateVerdict.PASS if ok else GateVerdict.FAIL,
        f"Δ={mean_delta:.3f} (порог {MIN_DELTA}), P(Δ>0)={p_positive:.3f} (порог {MIN_P_POSITIVE})",
        metrics=[candidate_metric, served_metric],
        fail_path=fail_path,
        chain=chain,
        measured_at=measured_at,
    )


def _result(
    gate_id: str,
    verdict: GateVerdict,
    reason: str,
    *,
    metrics: list[MetricRecord],
    fail_path: str,
    chain: HashChain | None,
    measured_at: date | None,
) -> GateResult:
    res = GateResult(gate_id, verdict, reason, metrics, fail_path, measured_at or date.today())
    _log(chain, res)
    return res


def bootstrap_deltas(paired: list[tuple[float, float]], seed: int = 42, n_resamples: int = BOOTSTRAP_N) -> list[float]:
    """Парный bootstrap с фиксированным seed (детерминизм П9); не криптография."""
    rng = random.Random(seed)  # noqa: S311 — фиксированный seed для детерминизма, не криптография
    n = len(paired)
    deltas: list[float] = []
    for _ in range(n_resamples):
        idx = [rng.randrange(n) for _ in range(n)]
        cand = sum(paired[i][0] for i in idx) / n
        serv = sum(paired[i][1] for i in idx) / n
        deltas.append(cand - serv)
    return deltas


def _log(chain: HashChain | None, res: GateResult) -> None:
    if chain is None:
        return
    payload = res.record().model_dump(mode="json")
    # цепь запрещает float: метрики (value/ci) — строками, как Decimal (П9)
    safe = json.loads(json.dumps(payload), parse_float=str)
    safe["reason"] = res.reason
    chain.append(ChainRecordType.GATE_VERDICT, safe)


def worst_class_f1_checker(f1_by_class: dict[str, float]) -> Callable[[], float]:
    return lambda: min(f1_by_class.values()) if f1_by_class else MIN_WORST_CLASS_F1
