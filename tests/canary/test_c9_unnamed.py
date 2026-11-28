"""C9 (FIX F6.2): N безымянных записей не меняют число конкурентов/программ."""

from __future__ import annotations

from pathlib import Path

import pytest
from radar.ingest.fixtures import snapshot_a
from radar.ingest.loader import load_snapshot_mapped, write_snapshot
from radar.normalize.engine import normalize_all
from radar.resolve.engine import resolve


def _snap(tmp_path: Path, records: list) -> Path:
    manifest, _recs = snapshot_a()
    write_snapshot(tmp_path / "A", manifest, records)
    return tmp_path / "A"


@pytest.mark.canary
def test_c9_unnamed_records_do_not_inflate_programs(tmp_path: Path) -> None:
    """Добавление N безымянных записей (без интервенций) — число программ то же (F6.2)."""
    _, records = snapshot_a()
    base = resolve(normalize_all(load_snapshot_mapped(_snap(tmp_path / "base", records)).mapped))
    base_programs = len(set(base.program_key.values()))

    nameless = [
        records[0].model_copy(
            update={"record_id": f"NAMELESS-{i}", "payload": {"NCTId": f"NCT-N{i}", "Interventions": []}}
        )
        for i in range(5)
    ]
    inflated = resolve(normalize_all(load_snapshot_mapped(_snap(tmp_path / "plus", [*records, *nameless])).mapped))
    assert len(set(inflated.program_key.values())) == base_programs  # C9: раздувания нет
    assert len(inflated.unresolved) >= 5  # безымянные видимы как unresolved, не потеряны
