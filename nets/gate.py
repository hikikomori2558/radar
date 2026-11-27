"""Гейт деплоя микросетей (МП П5, §12, §S2): same-set + paired bootstrap.

Без эталона (EVIDENCE, n ≥ 150, worst-class ≥ 0.25) — GateVerdict.NOT_EVALUABLE:
сервисная ветка остаётся rule-only, и это ЗАФИКСИРОВАНО в реестре и отчёте.
"""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass

from contracts.enums import GateVerdict
from contracts.metrics import MIN_GATE_N, MetricRecord
from radar.provenance.chain import ChainRecordType, HashChain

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


def deploy_gate(
    candidate_metric: MetricRecord | None,
    served_metric: MetricRecord | None,
    paired_scores: list[tuple[float, float]] | None = None,
    gate_id: str = "P5-model-deploy",
    chain: HashChain | None = None,
) -> GateResult:
    """Решение о замене сервисной модели.

    paired_scores — метрики кандидата и текущей на ОДНОМ наборе (same-set);
    парный bootstrap 2000 ресэмплов; деплой при Δ ≥ 0.05 и P(Δ>0) ≥ 0.95.
    """
    fail_path = "остаёмся на текущей модели; кандидат архивируется (не удаляется); FAIL пишется в цепь"
    if candidate_metric is None or served_metric is None:
        res = GateResult(
            gate_id, GateVerdict.NOT_EVALUABLE, "нет эталона или метрики кандидата/сервисной", [], fail_path
        )
        _log(chain, res)
        return res
    if not candidate_metric.gate_allowed:
        res = GateResult(
            gate_id,
            GateVerdict.NOT_EVALUABLE,
            f"метрика кандидата не допущена в гейт (status={candidate_metric.status.value}, n={candidate_metric.n})",
            [candidate_metric],
            fail_path,
        )
        _log(chain, res)
        return res
    if paired_scores is None or len(paired_scores) < MIN_GATE_N:
        res = GateResult(
            gate_id,
            GateVerdict.NOT_EVALUABLE,
            f"same-set выборка n={len(paired_scores or [])} < {MIN_GATE_N} (П5)",
            [candidate_metric, served_metric],
            fail_path,
        )
        _log(chain, res)
        return res
    deltas = bootstrap_deltas(paired_scores)
    mean_delta = sum(deltas) / len(deltas)
    p_positive = sum(1 for d in deltas if d > 0) / len(deltas)
    ok = mean_delta >= MIN_DELTA and p_positive >= MIN_P_POSITIVE
    res = GateResult(
        gate_id,
        GateVerdict.PASS if ok else GateVerdict.FAIL,
        f"Δ={mean_delta:.3f} (порог {MIN_DELTA}), P(Δ>0)={p_positive:.3f} (порог {MIN_P_POSITIVE})",
        [candidate_metric, served_metric],
        fail_path,
    )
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
    if chain is not None:
        chain.append(
            ChainRecordType.GATE_VERDICT,
            {"gate_id": res.gate_id, "verdict": res.verdict.value, "reason": res.reason, "fail_path": res.fail_path},
        )


def worst_class_f1_checker(f1_by_class: dict[str, float]) -> Callable[[], float]:
    return lambda: min(f1_by_class.values()) if f1_by_class else MIN_WORST_CLASS_F1
