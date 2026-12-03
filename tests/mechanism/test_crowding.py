"""M4: crowding считает независимые программы II/III, дубли не растит (program_key)."""

from __future__ import annotations

from radar.mechanism.crowding import crowding, program_phases

RULES = {"high_gt": 2, "medium_gt": 0, "source": "test", "as_of": "2026-12-03"}


def test_counts_other_programs_by_gene_and_phase() -> None:
    genes = {"p1": ["AR"], "p2": ["AR"], "p3": ["AR"], "p4": ["BRCA1"]}
    phases = {"p1": {"phase2"}, "p2": {"phase3"}, "p3": {"phase2"}, "p4": {"phase2"}}
    out = crowding(genes, phases, RULES)
    assert out["p1"]["count"] == 2 and out["p1"]["level"] == "medium"
    assert out["p4"]["level"] == "low"


def test_unknown_phase_is_not_guessed() -> None:
    out = crowding({"p1": ["AR"], "p2": ["AR"]}, {"p1": {"phase2"}, "p2": set()}, RULES)
    assert out["p2"] == {"level": "unknown", "count": None, "reason": "нет мишени/фазы II–III/опухоли"}


def test_duplicate_records_of_same_program_do_not_grow_count() -> None:
    """C14/C1: две записи одной программы — одна программа; счётчик не растёт."""
    resolve = {"program_key": {"r1": "p1", "r1-dup": "p1", "r2": "p2"}}
    normalized = {
        "r1": {"fields": {"phase": "phase2"}},
        "r1-dup": {"fields": {"phase": "phase2"}},
        "r2": {"fields": {"phase": "phase3"}},
    }
    phases = program_phases(resolve, normalized)
    assert phases == {"p1": {"phase2"}, "p2": {"phase3"}}
    out = crowding({"p1": ["AR"], "p2": ["AR"]}, phases, RULES)
    assert out["p1"]["count"] == 1
    assert out["p2"]["count"] == 1
