"""Автоотчёт эвала (МП §12): метрики со статусами и CI, провалы, fail-path.

Отчёт генерируется из реестра + гейтов; метрика без статуса/n не попадает
(контракт MetricRecord); «красивая метрика» помечается (AUC>0.95, P=1.0, R=1.0).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from contracts.enums import GateVerdict
from contracts.metrics import GateVerdictRecord, MetricRecord
from radar.provenance.atomic import atomic_write_text


def _suspicious(m: MetricRecord) -> str | None:
    """«Красивая метрика вызывает подозрение» (МЗ §43, МП П8)."""
    if m.value is None:
        return None
    name = m.name.lower()
    if m.value > 0.95 and ("auc" in name or "precision" in name or "recall" in name):
        return f"значение {m.value} близко к 1.0 — искать утечку (П8)"
    if m.value == 1.0 and (m.n is None or m.n < 150):
        return "P=1.0/R=1.0 при малой n — проверь подвыборку (МЗ §43)"
    return None


@dataclass
class EvalReport:
    records: list[MetricRecord]
    gates: list[GateVerdictRecord]
    suspicious: list[str]
    fail_paths: list[str]

    def render_markdown(self) -> str:
        lines: list[str] = [
            "# Автоотчёт эвала",
            "",
            "| metric | status | n | value | CI | note |",
            "|---|---|---|---|---|---|",
        ]
        for m in self.records:
            ci = f"[{m.ci_low}…{m.ci_high}]" if m.ci_low is not None and m.ci_high is not None else "—"
            note = m.note or _suspicious(m) or "—"
            lines.append(f"| {m.metric_id} | {m.status.value} | {m.n} | {m.value} | {ci} | {note} |")
        lines.append("")
        lines.append("## Гейты")
        lines.extend(f"- {g.gate_id}: **{g.verdict.value}** (fail-path: {g.fail_path})" for g in self.gates)
        if self.suspicious:
            lines.append("")
            lines.append("## ⚠ Подозрительные метрики (П8)")
            lines.extend(f"- {s}" for s in self.suspicious)
        lines.append("")
        lines.append("## Что делает система при FAIL")
        lines.extend(f"- {fp}" for fp in self.fail_paths)
        return "\n".join(lines)

    def write(self, out_path: Path) -> Path:
        atomic_write_text(out_path, self.render_markdown() + "\n")
        return out_path


def build_report(records: list[MetricRecord], gates: list[GateVerdictRecord]) -> EvalReport:
    suspicious: list[str] = []
    for m in records:
        note = _suspicious(m)
        if note:
            suspicious.append(f"{m.metric_id}: {note}")
    fail_paths = [g.fail_path for g in gates if g.verdict is not GateVerdict.PASS]
    # метрики без статуса/n не попадают — контракт гарантирует; здесь — фильтр на всякий случай
    valid = [m for m in records if m.value is None or (m.n is not None)]
    return EvalReport(records=valid, gates=gates, suspicious=suspicious, fail_paths=fail_paths)
