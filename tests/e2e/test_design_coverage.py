"""W0-g (D-03a): набор покрытия дизайна фикстур — грейд по РЕАЛЬНОМУ дизайну.

Три записи по полям CT.gov v2 (allocation/masking/InterventionModel):
рандомизированное (T11), однорукавное (T12), дизайн неизвестен (T13).
Пер-программный evidence обязан их различать — не все grade=null.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from radar.ingest.fixtures import SNAPSHOT_A, SNAPSHOT_B, snapshot_a, snapshot_b
from radar.ingest.loader import write_snapshot
from radar.pipeline import run_pipeline

REFERENCE = "data/fixtures/reference"


@pytest.fixture
def run_res(tmp_path: Path):
    root = tmp_path / "snaps"
    write_snapshot(root / SNAPSHOT_A, *snapshot_a())
    write_snapshot(root / SNAPSHOT_B, *snapshot_b())
    return run_pipeline(
        root / SNAPSHOT_A, root / SNAPSHOT_B, reference_dir=REFERENCE, out_dir=tmp_path / "run", run_id="w0g"
    )


def test_designs_are_distinguished(run_res) -> None:
    programs = run_res.step_outputs["evidence"]["programs"]
    # рандомизированное (контроль неизвестен) → C; однорукавное → D; неизвестное → None
    assert run_res.decisions[_pk(run_res, "T11")]["facts"]["evidence_grade"] == "C"
    assert run_res.decisions[_pk(run_res, "T12")]["facts"]["evidence_grade"] == "D"
    single = programs[_pk(run_res, "T12")]["primary"]
    assert single["randomized"] is False and single["single_arm"] is True, "однорукавное"
    unknown = programs[_pk(run_res, "T13")]["primary"]
    assert unknown["randomized"] is None and programs[_pk(run_res, "T13")]["grade"] is None, (
        "дизайн неизвестен — None, не выдумка"
    )


def _pk(res, rid: str) -> str:
    return res.step_outputs["resolve"]["program_key"][rid]
