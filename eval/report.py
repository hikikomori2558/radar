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
class CanaryRow:
    """Строка canary-таблицы отчёта (FIX F9.5): канарейка → тест → статус."""

    canary_id: str  # C1..C18
    what: str
    test: str  # селектор pytest
    level: str  # pipeline | eval  (через run_pipeline или канарейка эвала)
    mutation: str | None = None  # mutation_id в реестре scripts/mutate.py

    def render(self) -> str:
        mut = f" · мутация `{self.mutation}`" if self.mutation else ""
        return f"| {self.canary_id} | {self.what} | {self.level} | `{self.test}`{mut} |"


# FIX F9.5: канарейки C1–C10 (issue #59) — таблица идёт в каждый отчёт;
# статус «зелёная» — факт CI (make test), здесь — ЧТО и ГДЕ проверяется.
CANARY_TABLE: list[CanaryRow] = [
    CanaryRow(
        "C1",
        "идентичный дубль — программы/demand не меняются",
        "tests/canary/test_canaries_full.py::test_c1_duplicate_does_not_inflate",
        "pipeline",
        "c1-merge",
    ),
    CanaryRow(
        "C2",
        "вложенная когорта не растит итог",
        "tests/canary/test_canaries_full.py::test_c2_nested_cohort_no_growth",
        "pipeline",
        "c2-duplicate-cohort",
    ),
    CanaryRow(
        "C3",
        "будущее не протекает (шаги ниже ingest идентичны)",
        "tests/canary/test_canaries_full.py::test_c3_future_ingest_does_not_change_hashes",
        "pipeline",
        "c3-future-filter",
    ),
    CanaryRow(
        "C4",
        "негатив → deprioritize + R-negative-outcome",
        "tests/canary/test_canaries_full.py::test_c4_negative_outcome_deprioritizes",
        "pipeline",
        "c4-negative",
    ),
    CanaryRow(
        "C5",
        "недоступный источник виден в выпуске и досье",
        "tests/canary/test_canaries_full.py::test_c5_unavailable_source_visible",
        "pipeline",
        "c5-unavailable",
    ),
    CanaryRow(
        "C6",
        "плацебо: шумовые метки дают baseline",
        "tests/canary/test_c6_placebo.py::test_c6_placebo_noise_yields_no_known",
        "eval",
    ),
    CanaryRow(
        "C7",
        "смена цены → ровно calc-ветка",
        "tests/canary/test_canaries_full.py::test_c7_price_change_recomputes_exactly_calc_branch",
        "pipeline",
        "c7-price-branch",
    ),
    CanaryRow(
        "C8",
        "новая I-фаза попадает в раздел «I фаза»",
        "tests/canary/test_c8_new_phase1.py::test_c8_new_phase1_lands_in_section",
        "pipeline",
        "f2-classifier",
    ),
    CanaryRow(
        "C9",
        "безымянные записи — unresolved, не программы",
        "tests/canary/test_canaries_full.py::test_c9_unnamed_records_do_not_inflate_programs",
        "pipeline",
        "c9-unresolved",
    ),
    CanaryRow(
        "C10",
        "год запуска меняет horizon_total и решение",
        "tests/canary/test_canaries_full.py::test_c10_launch_year_changes_horizon_and_action",
        "pipeline",
        "c10-launch-year",
    ),
    CanaryRow(
        "C11",
        "нет мишени/снапшота/правил → WATCH",
        "tests/canary/test_canaries_mechanism.py::test_c11_no_targets_caps_watch",
        "decide",
    ),
    CanaryRow(
        "C12",
        "непроверенное правило → WATCH",
        "tests/canary/test_canaries_mechanism.py::test_c12_unverified_rule_caps_watch",
        "decide",
        "m-verified",
    ),
    CanaryRow(
        "C13",
        "prevalence known только с citation",
        "tests/canary/test_canaries_mechanism.py::test_c13_prevalence_requires_citation",
        "mechanism",
        "m-prevalence-source",
    ),
    CanaryRow(
        "C14",
        "записи одной программы не растят crowding",
        "tests/canary/test_canaries_mechanism.py::test_c14_duplicate_records_do_not_grow_crowding",
        "mechanism",
        "m-crowding-records",
    ),
    CanaryRow(
        "C15",
        "нет положительного биомаркера → нет prevalence-листа",
        "tests/canary/test_canaries_mechanism.py::test_c15_negative_biomarker_does_not_unlock_leaf",
        "mechanism",
        "m-skip-exclusion",
    ),
    CanaryRow(
        "C16",
        "смена снапшота инвалидирует mechanism",
        "tests/canary/test_canaries_mechanism.py::test_c16_snapshot_change_invalidates_mechanism",
        "pipeline",
        "m-mechanism-cache",
    ),
    CanaryRow(
        "C17",
        "нет численности → not_defined",
        "tests/canary/test_canaries_mechanism.py::test_c17_missing_cohort_size_is_not_defined",
        "calc",
        "m-eligible-default",
    ),
    CanaryRow(
        "C18",
        "мишени программы — join по молекуле",
        "tests/canary/test_canaries_mechanism.py::test_c18_target_join_uses_molecule_targets",
        "mechanism",
    ),
    CanaryRow(
        "C19",
        "M7: новая мишень/класс в выпуске",
        "tests/canary/test_canaries_mechanism.py::test_c19_novelty_flags_new_target_and_class",
        "issue",
        "m-novelty",
    ),
]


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
        lines.append("## Канарейки C1–C18 (МП §12, issue #59)")
        lines.append("")
        lines.append("| id | что проверяет | уровень | тест · мутация |")
        lines.append("|---|---|---|---|")
        lines.extend(row.render() for row in CANARY_TABLE)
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
