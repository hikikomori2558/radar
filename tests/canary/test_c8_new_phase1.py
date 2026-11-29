"""C8 (FIX F2): новая I-фазная запись в B → сигнал в разделе «I фаза»."""

from __future__ import annotations

from pathlib import Path

import pytest
from radar.ingest.fixtures import snapshot_a, snapshot_b
from radar.ingest.loader import write_snapshot
from radar.provenance.chain import HashChain


@pytest.mark.canary
def test_c8_new_phase1_lands_in_section(tmp_path: Path) -> None:
    """T10 (новый протокол Ф1, только в B) → сигнал в «I фаза» (приёмка F2)."""
    from radar.pipeline import run_pipeline as _run

    root = tmp_path
    write_snapshot(root / "A", *snapshot_a())
    write_snapshot(root / "B", *snapshot_b())
    res = _run(root / "A", root / "B", out_dir=root / "run", chain=HashChain(root / "c.jsonl"), run_id="c8")
    issue_payload = res.step_outputs["issue"]["issue"]
    phase1 = issue_payload["sections"].get("I фаза", [])
    assert phase1, "новая I-фазная запись не попала в «I фаза»"
    assert any(event["event_kind"] == "phase1_new_protocol" for signal in phase1 for event in signal["events"])
