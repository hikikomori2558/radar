"""Контракт снапшота v2 (ADR-0017): детерминизм, схема, targets≡v1, match сохранён.

Каждая проверка — свойство артефакта, а не реализации: v1-путь не меняется,
rule_index не теряет match (N-1), alteration_class не коэрсит неизвестное,
drug_index — только sensitivity, prevalence пуст и строг, лицензии D-16 покрыты.
"""
import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
NOW = "2026-11-29T12:00:00+00:00"
GENES = "EGFR,BRCA1,BRCA2"


def _emit(out: Path, schema: str) -> Path:
    cmd = [sys.executable,  # интерпретатор текущего окружения (CI без oncocore/venv)
           str(PROJECT_ROOT / "scripts" / "make_snapshot.py"),
           "--out", str(out), "--now", NOW, "--genes", GENES, "--schema", schema]
    subprocess.run(cmd, check=True, cwd=PROJECT_ROOT, capture_output=True, text=True)
    return out


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    d = tmp_path_factory.mktemp("snap_v2")
    v1 = json.loads(_emit(d / "v1.json", "1").read_text(encoding="utf-8"))
    v2 = json.loads(_emit(d / "v2.json", "2").read_text(encoding="utf-8"))
    return v1, v2


def test_deterministic(tmp_path):
    a = _emit(tmp_path / "a.json", "2").read_bytes()
    b = _emit(tmp_path / "b.json", "2").read_bytes()
    assert a == b  # один вход + один --now → байт-в-байт один выход (П9)


def test_schema_valid(built):
    from jsonschema import Draft202012Validator

    schema = json.loads(
        (PROJECT_ROOT / "schemas" / "oncocore-snapshot-v2.schema.json").read_text(encoding="utf-8"))
    errors = list(Draft202012Validator(schema).iter_errors(built[1]))
    assert not errors, errors[:3]


def _scrub_snapshot_ids(node) -> None:
    if isinstance(node, dict):
        node.pop("snapshot_id", None)
        for value in node.values():
            _scrub_snapshot_ids(value)
    elif isinstance(node, list):
        for value in node:
            _scrub_snapshot_ids(value)


def test_targets_v1_equals_v2(built):
    """Факты и провенанс targets совпадают; различается только собственный snapshot_id."""
    v1 = copy.deepcopy(built[0]["targets"])
    v2 = copy.deepcopy(built[1]["targets"])
    _scrub_snapshot_ids(v1)
    _scrub_snapshot_ids(v2)
    assert v1 == v2


def test_rule_index_keeps_match(built):
    rules = {r["rule_id"]: r for r in built[1]["rule_index"]}
    prad = rules["PRAD-HRD"]
    assert prad["match"]["genes"] == ["BRCA1", "BRCA2", "ATM"]  # N-1: match не потерян
    assert prad["alteration_class"] == "lof"  # variant_or_cnv_lof → lof
    assert prad["gene_set"] == ["ATM", "BRCA1", "BRCA2"]
    assert prad["verified_by"] is None  # экспертного ревью не было (W2.5)
    assert prad["source_doc"] == "minzdrav_ru_onco"
    assert all(r["match"] for r in built[1]["rule_index"])


def test_alteration_class_no_coercion(built):
    rules = {r["rule_id"]: r for r in built[1]["rule_index"]}
    assert rules["LUAD-EGFR-del19"]["alteration_class"] == "variant"  # hgvsp_regex
    assert rules["AG-NTRK"]["alteration_class"] == "fusion"
    assert rules["AG-MSI"]["alteration_class"] == "flag"
    assert rules["BRCA-HER2-amp"]["alteration_class"] == "cnv"
    assert rules["AG-HRD"]["alteration_class"] == "flag"  # flag_or


def test_drug_index_only_sensitivity_and_combinations(built):
    idx = built[1]["drug_index_ru"]
    assert isinstance(idx, dict) and idx
    rated = {rid for entry in idx.values() for rid in entry["rule_ids"]}
    resistant = {r["rule_id"] for r in built[1]["rule_index"] if r["effect"] == "resistance"}
    assert not (rated & resistant)  # только sensitivity
    combos = [key for key, entry in idx.items() if entry.get("note") == "combination"]
    assert combos and all("+" in key for key in combos)
    assert all(key == key.lower() for key in idx)  # МНН — нижний регистр


def test_biomarker_vocab(built):
    vocab = built[1]["biomarker_vocab"]
    genes = {g["symbol"]: g for g in vocab["genes"]}
    assert genes["BRCA1"]["aliases"] == ["BRCA1/2"]
    assert "HRD" in genes["BRCA1"]["sets"]
    assert {"msi_h", "hrr", "tmb_h"} <= {f["token"] for f in vocab["flags"]}
    assert any(p["polarity"] == "negative" for p in vocab["patterns"])
    assert any(p["lang"] == "ru" for p in vocab["patterns"])


def test_prevalence_empty_strict(built):
    payload = built[1]
    assert payload["prevalence"] == []  # W2: данных нет — раздел пуст, не выдуман
    assert payload["counts"]["rule_index_total"] == len(payload["rule_index"])
    assert payload["counts"]["drugs_total"] == len(payload["drug_index_ru"])


def test_no_unclear_license_assets(built):
    """D-16: каждый вход покрыт лицензией; COSMIC — excluded (только хэш)."""
    payload = built[1]
    mapping = {
        "kb:cancer_drivers": "kb_assets", "kb:pathways": "kb_assets",
        "kb:grch38": "ncbi", "kb:sbs_signatures": "cosmic",
    }
    for key in payload["input_hashes"]:
        license_key = "kb_assets" if key.startswith("kb_assets:") else mapping[key]
        assert license_key in payload["licenses"], key
    assert payload["licenses"]["cosmic"]["license"].startswith("excluded")
    assert "SBS_SIGNATURE" not in json.dumps(
        {k: v for k, v in payload.items() if k != "input_hashes"}, ensure_ascii=False)
