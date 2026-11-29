"""Тесты фаз P3/P4/P6: prevalence-справочник, черновики лексиконов, дифф снапшотов."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PY = sys.executable  # интерпретатор текущего окружения (CI создаёт его без oncocore/venv)
NOW = "2026-11-29T12:00:00+00:00"


def _run(*args: str, cwd: Path = PROJECT_ROOT) -> subprocess.CompletedProcess:
    return subprocess.run([PY, *args], cwd=cwd, capture_output=True, text=True,
                          check=True)


def _emit(out: Path, genes: str = "EGFR,KRAS", prevalence: Path | None = None) -> Path:
    cmd = [str(PROJECT_ROOT / "scripts" / "make_snapshot.py"),
           "--out", str(out), "--now", NOW, "--genes", genes, "--pretty"]
    if prevalence:
        cmd += ["--prevalence", str(prevalence)]
    _run(*cmd)
    return out


# ---------------------------------------------------------------------------
def test_prevalence_placeholder_and_known(tmp_path):
    handbook = tmp_path / "biomarker_prevalence_ru.json"
    handbook.write_text(json.dumps({
        "schema_version": "1.0",
        "entries": [
            {"biomarker_code": "msi_h", "cancer_type": "CRC", "status": "placeholder",
             "source": {"citation": "TODO_HUMAN: нужны популяционные данные РФ"}},
            {"biomarker_code": "egfr_mut", "cancer_type": "LUAD", "status": "known",
             "value": 12.5, "n": 300, "unit": "%",
             "source": {"citation": "Demo citation (P4 test)", "year": 2026,
                        "population": "RU"}},
        ],
    }, ensure_ascii=False), encoding="utf-8")
    snap = json.loads(_emit(tmp_path / "snap.json", prevalence=handbook)
                      .read_text(encoding="utf-8"))
    assert len(snap["biomarkers"]) == 2
    ph = next(e for e in snap["biomarkers"] if e["status"] == "placeholder")
    assert "value" not in ph, "placeholder-запись не может нести значение (МП §0)"
    kn = next(e for e in snap["biomarkers"] if e["status"] == "known")
    assert kn["value"] == 12.5 and kn["n"] == 300
    assert any(k.startswith("kb_assets:biomarker_prevalence_ru.json")
               for k in snap["input_hashes"])
    # снапшот по-прежнему валиден по контракту v1
    from jsonschema import Draft202012Validator
    schema = json.loads((PROJECT_ROOT / "schemas" / "oncocore-snapshot-v1.schema.json")
                        .read_text(encoding="utf-8"))
    errs = list(Draft202012Validator(schema).iter_errors(snap))
    assert not errs, errs[:3]


def test_prevalence_placeholder_with_value_is_dropped(tmp_path):
    handbook = tmp_path / "p.json"
    handbook.write_text(json.dumps({
        "schema_version": "1.0",
        "entries": [{"biomarker_code": "hrd", "cancer_type": "OV",
                     "status": "placeholder", "value": 23.0,
                     "source": {"citation": "нет источника — нельзя"}}],
    }, ensure_ascii=False), encoding="utf-8")
    snap = json.loads(_emit(tmp_path / "snap.json", prevalence=handbook)
                      .read_text(encoding="utf-8"))
    assert snap["biomarkers"] == [], "placeholder с value обязан отбрасываться эмиттером"


# ---------------------------------------------------------------------------
def test_lexicon_draft_luad(tmp_path):
    out = tmp_path / "luad.lexicon.yml"
    _run(str(PROJECT_ROOT / "scripts" / "make_lexicon_draft.py"),
         "--cancer-type", "LUAD", "--out", str(out))
    text = out.read_text(encoding="utf-8")
    assert "review_status: TODO_HUMAN" in text
    assert "vertical: luad" in text
    assert "biomarkers:" in text
    for marker in ("egfr", "egfr_t790m", "kras_g12c", "alk"):
        assert marker in text, f"маркер {marker} должен попасть в черновик LUAD"
    assert "ЧЕРНОВИК" in text and "онколог" in text


def test_lexicon_draft_agnostic_only_for_unknown(tmp_path):
    out = tmp_path / "other.lexicon.yml"
    _run(str(PROJECT_ROOT / "scripts" / "make_lexicon_draft.py"),
         "--cancer-type", "ZZZ", "--out", str(out))
    text = out.read_text(encoding="utf-8")
    assert "review_status: TODO_HUMAN" in text


# ---------------------------------------------------------------------------
def test_snapshot_diff_reports_added_target(tmp_path):
    s1 = _emit(tmp_path / "s1.json", genes="EGFR")
    s2 = _emit(tmp_path / "s2.json", genes="EGFR,KRAS")
    r = _run(str(PROJECT_ROOT / "scripts" / "snapshot_diff.py"),
             "--old", str(s1), "--new", str(s2), "--json")
    report = json.loads(r.stdout)
    assert report["targets_added"] == ["KRAS"]
    assert report["targets_removed"] == []
    assert report["facts_added"]


def test_snapshot_diff_same_input_is_empty(tmp_path):
    s1 = _emit(tmp_path / "s1.json")
    s2 = _emit(tmp_path / "s2.json")
    r = _run(str(PROJECT_ROOT / "scripts" / "snapshot_diff.py"),
             "--old", str(s1), "--new", str(s2), "--json")
    report = json.loads(r.stdout)
    assert report["targets_added"] == [] and report["facts_changed"] == []
