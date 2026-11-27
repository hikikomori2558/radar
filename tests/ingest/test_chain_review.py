"""Тесты по находкам ревью omni_review Ф1: коллизия формулы, None-переходы, гонка append."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest
from contracts.enums import ChainRecordType
from contracts.snapshot import SnapshotManifest, SnapshotSource, SourceStatus
from radar.ingest.diff import diff_mapped
from radar.ingest.loader import MappedSnapshot
from radar.provenance.chain import GENESIS_HASH, HashChain


def test_hash_formula_collision_resistance(tmp_path: Path) -> None:
    """Формула структурная: seq=12/type=X и seq=1/type=2X не дают один хэш."""
    c = HashChain(tmp_path / "c.jsonl")
    r1 = c.append(ChainRecordType.SNAPSHOT, {"n": 1})
    r2 = c.append(ChainRecordType.SNAPSHOT, {"n": 2})
    assert r1["prev_hash"] == GENESIS_HASH
    assert r2["prev_hash"] == r1["hash"]
    assert r1["hash"] != r2["hash"]
    ok, n, _errors = c.verify()
    assert ok and n == 2


def test_float_rejected_in_chain_data(tmp_path: Path) -> None:
    """Float в данных цепи запрещён (детерминизм П9): int/строки — можно."""
    c = HashChain(tmp_path / "c.jsonl")
    with pytest.raises(TypeError, match="float"):
        c.append(ChainRecordType.RUN, {"score": 0.95})
    c.append(ChainRecordType.RUN, {"score_int": 95})
    ok, _, _ = c.verify()
    assert ok


def test_seq_continuity_in_verify(tmp_path: Path) -> None:
    """Разрыв нумерации seq ловится verify (ревью Ф1 п.6)."""
    path = tmp_path / "c.jsonl"
    c = HashChain(path)
    c.append(ChainRecordType.SNAPSHOT, {"i": 1})
    c.append(ChainRecordType.SNAPSHOT, {"i": 2})
    lines = path.read_text(encoding="utf-8").splitlines()
    rec = json.loads(lines[1])
    rec["seq"] = 99
    # пересчёт хэша не делаем — verify обязан упасть на seq ДО проверки хэша
    lines[1] = json.dumps(rec, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    ok, _pos, errors = c.verify()
    assert not ok
    assert any("нумерации" in e for e in errors)


def test_interleaved_append_two_objects(tmp_path: Path) -> None:
    """Два объекта HashChain на один файл, чередование append — цепь остаётся валидной
    (flock-критический блок; межпроцессная гонка — интеграционный тест Ф6)."""
    path = tmp_path / "c.jsonl"
    c1, c2 = HashChain(path), HashChain(path)
    for i in range(5):
        (c1 if i % 2 == 0 else c2).append(ChainRecordType.RUN, {"i": i})
    ok, n, errors = c1.verify()
    assert ok and n == 5 and not errors
    assert c1.tip() == c2.tip()


def _snap(sid: str, day: int) -> SnapshotManifest:
    return SnapshotManifest(
        snapshot_id=sid,
        as_of_date=date(2026, 9, day),
        created_at=f"2026-09-{day:02d}T00:00:00+00:00",
        sources=[
            SnapshotSource(
                source_id="ctgov",
                coverage_from=None,
                coverage_to=None,
                status=SourceStatus.OK,
                record_count=1,
                file_sha256="0" * 64,
                how_obtained="synthetic",
                tool_version="t",
            )
        ],
        schema_version="1",
    )


def test_diff_reports_none_transitions() -> None:
    """Появление и исчезновение поля фиксируются явно (ревью Ф1 п.2)."""
    base = {"record_id": "R", "source_id": "ctgov", "kind": "trial"}
    ms_a = MappedSnapshot(
        manifest=_snap("2026-09-01", 1),
        mapped={"R": {**base, "status": "recruiting", "status_reason": "x"}},
    )
    ms_b = MappedSnapshot(
        manifest=_snap("2026-09-02", 2),
        mapped={"R": {**base, "status": "terminated"}},  # status_reason исчез
    )
    d = diff_mapped(ms_a, ms_b)
    fields = {c.record_id: c.changed_fields for c in d.changed}["R"]
    assert fields["status_reason"] == {"a": "x", "b": None}
    assert fields["status"] == {"a": "recruiting", "b": "terminated"}

    ms_c = MappedSnapshot(
        manifest=_snap("2026-09-03", 3),
        mapped={"R": {**base, "status": "terminated", "status_reason": "y"}},
    )
    d2 = diff_mapped(ms_b, ms_c)
    fields2 = {c.record_id: c.changed_fields for c in d2.changed}["R"]
    assert fields2["status_reason"] == {"a": None, "b": "y"}
    assert "status" not in fields2  # значение не изменилось — не элемент diff
