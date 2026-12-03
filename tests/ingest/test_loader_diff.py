"""Loader, mappings, diff против golden, point-in-time C3 (МП §7)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from contracts.snapshot import SourceStatus
from radar.ingest.diff import diff_mapped
from radar.ingest.fixtures import SNAPSHOT_A, snapshot_a, write_fixtures
from radar.ingest.loader import (
    SnapshotError,
    filter_as_of,
    load_mapping,
    load_snapshot,
    load_snapshot_mapped,
    raw_records_jsonl,
    write_snapshot,
)

GOLDEN = Path("data/golden/diff_A_to_B.json")


@pytest.fixture(scope="module")
def fixture_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Фикстуры пишутся во временный каталог один раз на модуль."""
    root = tmp_path_factory.mktemp("snapshots")
    write_fixtures(str(root))
    return root


def test_fixtures_write_deterministic(tmp_path: Path) -> None:
    """Побайтная воспроизводимость: двойная генерация → одинаковые sha256 (МП П9)."""
    h1 = write_fixtures(str(tmp_path / "x"))
    h2 = write_fixtures(str(tmp_path / "y"))
    assert h1 == h2


def test_all_eleven_cases_present(fixture_dir: Path) -> None:
    """Все 11 случаев МП §7 покрыты фикстурами."""
    snap = load_snapshot(fixture_dir / "A")
    ids = set(snap.records.keys())
    # 1: молекула ZX-1042 US + Zexenol JP (T1a/T1b); 2a: T1b с SecondaryId
    assert {"T1a", "T1b"} <= ids
    assert snap.records["T1b"].payload.get("SecondaryId") == "NCT-ZX1042-01"
    # 2b: без вторичного ID — T2a/T2b совпадают по тексту
    assert snap.records["T2a"].payload["Title"] == snap.records["T2b"].payload["Title"]
    assert "SecondaryId" not in snap.records["T2b"].payload
    # 3: совмещённые фазы сохраняются как есть
    assert snap.records["T3a"].payload["Phase"] == "1/2"
    assert snap.records["T3b"].payload["Phase"] == "2/3"
    # 4: terminated с причиной; withdrawn
    assert snap.records["T4a"].payload["OverallStatus"] == "terminated"
    assert snap.records["T4a"].payload.get("StatusReason") == "слабая эффективность"
    assert snap.records["T4b"].payload["OverallStatus"] == "withdrawn"
    # 6: две когорты одной программы
    assert {"T6a", "T6b"} <= ids
    # 7: пересекающиеся когорты (BRCA+ внутри mCRPC)
    assert "BRCA1/2" in snap.records["T7"].payload["EligibilityCriteria"]
    # 8: CN недоступен
    assert "nmpa" in snap.unavailable_sources()
    # 9: противоречие реестров
    assert snap.records["T9a"].payload["EnrollmentCount"] == 120
    assert snap.records["T9b"].payload["EnrollmentCount"] == 150
    # 10: клеточный продукт
    assert "CAR-T" in snap.records["T8"].payload["Title"]
    # 11: рег-события approval/refusal/withdrawal
    actions = {r.record_id: r.payload.get("Action") for r in snap.records.values() if r.kind == "reg_event"}
    assert actions == {"R-1": "approval", "R-2": "refusal", "R-3": "withdrawal"}
    assert snap.records["R-2"].source_id == "pmda"  # JP
    # nmpa-файл отсутствует
    assert not (fixture_dir / "A" / "nmpa").exists()


def test_load_snapshot_validates(fixture_dir: Path, tmp_path: Path) -> None:
    snap = load_snapshot(fixture_dir / "A")
    assert snap.snapshot_id == SNAPSHOT_A
    assert len(snap.records) > 15
    # подделка хэша источника — SnapshotError
    forged = tmp_path / "A" / "ctgov" / "records.jsonl"
    forged.parent.mkdir(parents=True, exist_ok=True)
    forged.write_text("garbage\n", encoding="utf-8")
    src_manifest = (fixture_dir / "A" / "manifest.json").read_text(encoding="utf-8")
    (tmp_path / "A" / "manifest.json").write_text(src_manifest, encoding="utf-8")
    with pytest.raises(SnapshotError, match="sha256"):
        load_snapshot(tmp_path / "A")


def test_point_in_time_c3(fixture_dir: Path) -> None:
    """C3: P-1 (ingest 2026-10-05) не попадает в снимок A (as_of 2026-09-30)."""
    snap = load_snapshot(fixture_dir / "A")
    _accepted, leaked = filter_as_of(list(snap.records.values()), snap.as_of)
    assert [r.record_id for r in leaked] == ["P-1"]
    mapped = load_snapshot_mapped(fixture_dir / "A")
    assert "P-1" in mapped.dropped_future
    assert "P-1" not in mapped.mapped
    # в снимке B (as_of 2026-10-31) P-1 легален
    mapped_b = load_snapshot_mapped(fixture_dir / "B")
    assert "P-1" in mapped_b.mapped and "P-1" not in mapped_b.dropped_future


def test_diff_matches_golden(fixture_dir: Path) -> None:
    """Diff A→B байт-в-байт совпадает с golden, написанным до запуска (МП Ф1 приёмка)."""
    a = load_snapshot_mapped(fixture_dir / "A")
    b = load_snapshot_mapped(fixture_dir / "B")
    diff = diff_mapped(a, b)
    actual = diff.to_json()
    expected = GOLDEN.read_text(encoding="utf-8").strip()
    assert actual == expected, "diff не совпал с golden; править КОД или golden осознанно (не подгонку)"


def test_diff_deterministic(fixture_dir: Path) -> None:
    a = load_snapshot_mapped(fixture_dir / "A")
    b = load_snapshot_mapped(fixture_dir / "B")
    assert diff_mapped(a, b).to_json() == diff_mapped(a, b).to_json()


def test_write_and_reload_roundtrip(tmp_path: Path) -> None:
    manifest, recs = snapshot_a()
    write_snapshot(tmp_path, manifest, recs)
    snap = load_snapshot(tmp_path)
    assert raw_records_jsonl(recs) == raw_records_jsonl(list(snap.records.values()))
    # побайтное совпадение манифеста при повторной записи (детерминизм)
    write_snapshot(tmp_path / "again", manifest, recs)
    m1 = (tmp_path / "manifest.json").read_bytes()
    m2 = (tmp_path / "again" / "manifest.json").read_bytes()
    assert m1 == m2


def test_source_count_and_status_in_manifest(fixture_dir: Path) -> None:
    manifest = json.loads((fixture_dir / "A" / "manifest.json").read_text(encoding="utf-8"))
    nmpa = next(s for s in manifest["sources"] if s["source_id"] == "nmpa")
    assert nmpa["status"] == SourceStatus.UNAVAILABLE.value
    assert nmpa["record_count"] == 0
    ctgov = next(s for s in manifest["sources"] if s["source_id"] == "ctgov")
    assert ctgov["record_count"] > 0
    assert len(ctgov["file_sha256"]) == 64


def test_unknown_mapping_source_raises(tmp_path: Path) -> None:
    """mappings обязаны существовать для каждого источника снимка."""
    with pytest.raises(SnapshotError, match="mappings"):
        load_mapping("unknown_src", mappings_dir="radar/ingest/mappings")
    ok = load_mapping("ctgov")
    # F8.2: спецификация поля — словарь с путями v2 (первый) и v1 (запасной);
    # verified=true после сверки с живым ответом API v2 (NCT02794571)
    assert ok["verified"] is True
    assert ok["fields"]["registry_code"]["paths"] == [
        "protocolSection.identificationModule.nctId",
        "NCTId",
    ]
