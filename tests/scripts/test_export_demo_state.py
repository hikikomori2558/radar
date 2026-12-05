"""Экспортёр state.json: meta из аргументов, источники — манифесты срезов A/B из дат прогона, честный отказ."""

from __future__ import annotations

import json
from pathlib import Path

from scripts.export_demo_state import build_state, main, parse_args


def _write(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def _manifest(ctgov_count: int) -> dict[str, object]:
    return {
        "sources": [
            {
                "source_id": "ctgov",
                "status": "ok",
                "record_count": ctgov_count,
                "how_obtained": "api",
                "file_sha256": "s",
            },
            {
                "source_id": "nmpa",
                "status": "unavailable",
                "record_count": 0,
                "how_obtained": "waf_blocked",
                "file_sha256": "",
            },
        ]
    }


def _fixture(root: Path) -> tuple[Path, Path]:
    """Минимальный прогон + два среза: (run_dir, snapshots_dir)."""
    run = root / "run"
    steps = run / "steps"
    _write(
        run / "run_result.json",
        {
            "run_id": "run-x",
            "model_status": {"status": "served"},
            "chain_tip": "abc",
            "mechanism_status": {"snapshot": "ok"},
            "enrich_status": {},
        },
    )
    _write(
        steps / "issue.json",
        {
            "issue": {
                "sections": {
                    "phase1": [
                        {
                            "title": "T",
                            "events": [
                                {
                                    "record_id": "NCT1",
                                    "event_kind": "new",
                                    "molecule": {"label": "M", "mol_id": "m1"},
                                    "dates": {},
                                    "source_ids": ["ctgov"],
                                }
                            ],
                        }
                    ]
                },
                "selected_programs": ["p1"],
                "priority_changes": [],
                "unresolved_signals": [],
                "unavailable_sources": [],
                "honest_shortage": None,
            }
        },
    )
    _write(
        steps / "diff.json",
        {
            "from": "2026-10-31",
            "to": "2026-12-03",
            "new": [{"record_id": "NCT2"}],
            "changed": 1,
            "unavailable_sources": ["nmpa"],
        },
    )
    _write(steps / "resolve.json", {"mol_labels": {"p1": "M"}, "rights_status": {"p1": "unknown"}, "clusters": []})
    _write(
        steps / "decide.json",
        {
            "decisions": {
                "p1": {
                    "action": "watch",
                    "primary_basis": "b",
                    "primary_risk": "r",
                    "revisit_condition": "",
                    "triggered_rule_ids": [],
                    "facts": {"competitor_count": 3, "launch_year": 2028, "comparable": True, "revenue_base": "x"},
                }
            }
        },
    )
    _write(
        steps / "cohort.json",
        {"cohorts": {"p1": {"algebra_mode": "additive", "cohort": {"biomarkers": {"BRCA": {"status": "known"}}}}}},
    )
    _write(steps / "competitors.json", {"world_programs_count": 10, "rf_data_available": False, "gaps": []})
    _write(steps / "ingest.json", {"from": {"records": {"a": 1}}, "to": {"records": {"a": 1, "b": 2}}})
    _write(
        steps / "dossier.json",
        {"dossiers": {"p1": {"molecule": "M", "evidence": {"grade": "C"}, "as_of": "2026-12-03"}}},
    )
    _write(steps / "mechanism.json", {})
    snaps = root / "snapshots"
    _write(snaps / "2026-10-31" / "manifest.json", _manifest(201))
    _write(snaps / "2026-12-03" / "manifest.json", _manifest(244))
    return run, snaps


def test_build_state_meta_and_sources(tmp_path: Path) -> None:
    run, snaps = _fixture(tmp_path)
    state = build_state(run, snaps, code_ref="radar-prod:test", loaded="2026-12-05 10:00")
    assert state["meta"]["code"] == "radar-prod:test"
    assert state["meta"]["loaded"] == "2026-12-05 10:00"
    assert state["meta"]["run_id"] == "run-x"
    # B — «to», A — «from» из diff прогона: счётчики взяты из разных манифестов
    assert state["sources"]["b"]["ctgov"]["count"] == 244
    assert state["sources"]["a"]["ctgov"]["count"] == 201
    assert state["sources"]["b"]["nmpa"]["status"] == "unavailable"
    assert state["counts"] == {
        "records_a": 1,
        "records_b": 2,
        "diff_new": 1,
        "diff_changed": 1,
        "programs": 1,
        "clusters": 0,
        "candidates": None,
    }
    selected = state["issue"]["selected"][0]
    assert selected["pid"] == "p1" and selected["label"] == "M" and selected["has_dossier"] is True
    assert state["issue"]["sections"][0]["count"] == 1
    assert state["dossiers"]["p1"]["evidence_json"] == json.dumps({"grade": "C"}, ensure_ascii=False)


def test_main_writes_file_and_returns_0(tmp_path: Path) -> None:
    run, snaps = _fixture(tmp_path)
    out = tmp_path / "out" / "state.json"
    rc = main(
        [
            "--run-dir",
            str(run),
            "--out",
            str(out),
            "--snapshots-dir",
            str(snaps),
            "--code-ref",
            "x",
            "--loaded",
            "2026-12-05 10:00",
        ]
    )
    assert rc == 0
    assert json.loads(out.read_text(encoding="utf-8"))["meta"]["code"] == "x"


def test_main_missing_manifest_returns_2(tmp_path: Path, capsys) -> None:
    run, _snaps = _fixture(tmp_path)
    out = tmp_path / "state.json"
    rc = main(
        [
            "--run-dir",
            str(run),
            "--out",
            str(out),
            "--snapshots-dir",
            str(tmp_path / "no-snapshots"),
            "--loaded",
            "2026-12-05 10:00",
        ]
    )
    assert rc == 2
    assert not out.exists()
    assert "ошибка экспорта" in capsys.readouterr().err


def test_code_ref_from_env(monkeypatch) -> None:
    monkeypatch.setenv("RADAR_CODE_REF", "env-ref")
    assert parse_args(["--run-dir", "r", "--out", "o"]).code_ref == "env-ref"
