"""Тесты eval/report.py (хвост DoD п.11, вердикт EVAL): статусы, подозрительные, fail-path."""

from __future__ import annotations

from datetime import date

from contracts.enums import GateVerdict, MetricStatus
from contracts.metrics import GateVerdictRecord, MetricRecord

from eval.report import build_report


def _metric(status: MetricStatus, n: int | None, value: float | None, name: str = "m") -> MetricRecord:
    return MetricRecord(
        metric_id="x", name=name, status=status, n=n, value=value, measured_at=date(2026, 11, 28), phase="Ф7"
    )


def _gate(verdict: GateVerdict) -> GateVerdictRecord:
    return GateVerdictRecord(
        gate_id="g1",
        verdict=verdict,
        metrics=[],
        fail_path="остаёмся на текущей модели; FAIL пишется в цепь",
        measured_at=date(2026, 11, 28),
    )


def test_report_lists_metrics_with_status_and_n() -> None:
    rec = _metric(MetricStatus.EVIDENCE, 180, 0.9)
    report = build_report([rec], [])
    assert report.records == [rec]
    md = report.render_markdown()
    assert "| x | evidence | 180 | 0.9 |" in md


def test_report_flags_suspicious_perfect_metrics() -> None:
    """П8: P=1.0 при малой n помечается; AUC>0.95 помечается."""
    perfect = _metric(MetricStatus.AGREEMENT, 20, 1.0, name="доля дублей")  # без «precision»: второй сценарий
    auc = _metric(MetricStatus.EVIDENCE, 200, 0.97, name="kev auc")
    report = build_report([perfect, auc], [])
    assert any("проверь подвыборку" in s for s in report.suspicious)
    assert any("искать утечку" in s for s in report.suspicious)
    assert "⚠ Подозрительные метрики" in report.render_markdown()


def test_report_fail_paths_for_non_pass_gates() -> None:
    """Fail-path перечисляется для FAIL/NOT_EVALUABLE, но не для PASS (МП П10)."""
    report = build_report([], [_gate(GateVerdict.FAIL), _gate(GateVerdict.PASS)])
    assert report.fail_paths == ["остаёмся на текущей модели; FAIL пишется в цепь"]
    assert "Что делает система при FAIL" in report.render_markdown()


def test_report_metrics_without_value_pass_through() -> None:
    """Метрика без значения (только план) не исключается; контракт уже отсёк value-без-n."""
    plan = _metric(MetricStatus.EXPLORATORY, None, None, name="планируемая")
    report = build_report([plan], [])
    assert report.records == [plan]


def test_report_write(tmp_path: object) -> None:
    from pathlib import Path

    report = build_report([], [])
    out = report.write(Path(str(tmp_path)) / "eval-report.md")  # type: ignore[arg-type]
    assert out.exists()
    assert "Автоотчёт эвала" in out.read_text(encoding="utf-8")
