"""M7: новизна механизма — новая мишень и новый класс для РФ-практики."""

from __future__ import annotations

from radar.issue.novelty import portfolio_targets, program_novelty
from radar.resolve.molecules import MoleculeIndex

INDEX = MoleculeIndex(
    names={"zx 1": "mol-1", "zx 2": "mol-2"},
    available=True,
    targets={"mol-1": ["AR"], "mol-2": ["ATM"]},
)


def test_portfolio_targets_from_snapshot_a() -> None:
    side = {
        "r1": {"fields": {"interventions": [{"name": "ZX-1"}, {"name": "unknown"}]}},
        "r2": {"fields": {"interventions": ["ZX-2"]}},
    }
    assert portfolio_targets(side, INDEX) == {"AR", "ATM"}


def test_new_target_and_new_class_marked() -> None:
    programs = {
        "p-new": {"status": "ok", "genes": ["BRCA1"], "rules": [{}]},
        "p-class": {"status": "no_rules", "genes": ["AR"], "rules": []},
        "p-known": {"status": "ok", "genes": ["ATM"], "rules": [{}]},
        "p-unknown": {"status": "no_targets", "genes": [], "rules": []},
    }
    out = program_novelty(programs, {"AR", "ATM"})
    assert out["programs"]["p-new"]["new_targets"] == ["BRCA1"]
    assert out["programs"]["p-new"]["new_class"] is False
    assert out["programs"]["p-class"]["new_class"] is True
    assert out["programs"]["p-class"]["new_targets"] == []
    assert "p-known" not in out["programs"]
    assert "p-unknown" not in out["programs"]
    assert out["new_target_programs"] == ["p-new"]
    assert out["new_class_programs"] == ["p-class"]


def test_no_targets_does_not_invent_novelty() -> None:
    out = program_novelty({"p": {"status": "no_targets", "genes": []}}, set())
    assert out["programs"] == {} and out["new_target_programs"] == []
