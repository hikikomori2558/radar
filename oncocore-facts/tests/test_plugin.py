"""Тесты RADAR-плагина oncocore-facts (P2 / ADR-0012).

Покрывается обещанная канарейка C8: факт без provenance НЕ проходит в досье.
В окружении радара плагин возвращает настоящие pydantic-модели EnrichmentFact;
в автономных тестах — совместимый стаб (см. stub_contracts/).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

PKG_ROOT = Path(__file__).resolve().parent.parent
RADAR_ROOT = Path(__file__).resolve().parents[3]

# стаб контрактов только если настоящий `contracts` недоступен
try:
    import contracts  # noqa: F401
    WITH_RADAR = True
except ImportError:
    sys.path.insert(0, str(PKG_ROOT / "tests" / "stub_contracts"))
    WITH_RADAR = False
sys.path.insert(0, str(PKG_ROOT / "src"))

from oncocore_facts import OncoCoreEnricher, SnapshotError  # noqa: E402
from oncocore_facts.snapshot import load_snapshot  # noqa: E402


# W7-3: duck-typed доступ — в radar-env факты возвращаются pydantic-моделями
# EnrichmentFact, в автономном режиме — словарями той же формы
def _key(f):
    return f.key if hasattr(f, "key") else f["key"]


def _mol_id(f):
    return f.mol_id if hasattr(f, "mol_id") else f["mol_id"]


FIXTURE = {
    "schema_version": "1.0",
    "snapshot_id": "a" * 64,
    "generated_at": "2026-11-29T12:00:00+00:00",
    "tool": {"name": "oncocore", "version": "1.0.0",
             "kb_version": "0.1.0", "kb_date": "2026-11-29"},
    "input_hashes": {"kb:cancer_drivers": "b" * 64},
    "licenses": {},
    "targets": {
        "EGFR": {"gene": "EGFR", "facts": [
            {"key": "target.role", "value": "oncogene", "unit": None,
             "method": "onco_knowledge.CANCER_DRIVERS",
             "tool_version": "1.0.0", "computed_at": "2026-11-29T12:00:00+00:00",
             "status": "known",
             "provenance": [{"source_id": "oncocore_kb",
                             "record_locator": "oncocore://kb/drivers/EGFR",
                             "ingest_date": "2026-11-29",
                             "raw_sha256": "c" * 64, "snapshot_id": "a" * 64}]},
            {"key": "target.resistance.rules", "value": ["LUAD-EGFR-T790M"],
             "unit": None, "method": "minzdrav_onco_interpreter.kb_summary",
             "tool_version": "1.0.0", "computed_at": "2026-11-29T12:00:00+00:00",
             "status": "known",
             "provenance": [{"source_id": "kr_rf_russco",
                             "record_locator": "minzdrav_ru_onco.json@2026.11-onco-v1",
                             "ingest_date": "2026-11-29",
                             "raw_sha256": "d" * 64, "snapshot_id": "a" * 64}]},
        ]},
        "TP53": {"gene": "TP53", "facts": [
            {"key": "target.role", "value": "tsg", "unit": None,
             "method": "onco_knowledge.CANCER_DRIVERS",
             "tool_version": "1.0.0", "computed_at": "2026-11-29T12:00:00+00:00",
             "status": "known", "provenance": []},   # C8-нарушение: будет отброшен
            {"key": "target.length.aa", "value": 393, "unit": "aa",
             "method": "onco_knowledge.CANCER_DRIVERS",
             "tool_version": "1.0.0", "computed_at": "2026-11-29T12:00:00+00:00",
             "status": "known",
             "provenance": [{"source_id": "oncocore_kb",
                             "record_locator": "oncocore://kb/drivers/TP53",
                             "ingest_date": "2026-11-29",
                             "raw_sha256": "e" * 64, "snapshot_id": "a" * 64}]},
        ]},
    },
    "resistance_rules": [],
    "counts": {},
}


@pytest.fixture()
def snapshot_path(tmp_path):
    p = tmp_path / "oncocore-snapshot-v1.json"
    p.write_text(json.dumps(FIXTURE), encoding="utf-8")
    return p


def mol(mid="MOL-1", targets=("EGFR",)):
    return SimpleNamespace(mol_id=mid, targets=list(targets))


def test_missing_snapshot_is_rule_only_degradation(tmp_path):
    e = OncoCoreEnricher(snapshot_path=tmp_path / "nope.json")
    assert e.applicable(mol()) is False
    assert e.enrich(mol()) == []


def test_enrich_maps_facts_with_provenance(snapshot_path):
    e = OncoCoreEnricher(snapshot_path=snapshot_path)
    assert e.applicable(mol()) is True
    facts = e.enrich(mol())
    assert {_mol_id(f) for f in facts} == {"MOL-1"}
    keys = [_key(f) for f in facts]
    assert "EGFR.target.role" in keys and "EGFR.target.resistance.rules" in keys
    role = next(f for f in facts if _key(f) == "EGFR.target.role")
    if WITH_RADAR:
        assert role.kind == "COMPUTED" and role.provenance[0].snapshot_id == "a" * 64
        assert role.computed_at.isoformat().startswith("2026-11-29T12:00:00")
    else:
        assert role["kind"] == "COMPUTED"


def test_multi_target_molecule(snapshot_path):
    e = OncoCoreEnricher(snapshot_path=snapshot_path)
    facts = e.enrich(mol(targets=("EGFR", "TP53")))
    genes = {_key(f).split(".")[0] for f in facts}
    assert genes == {"EGFR", "TP53"}


def test_c8_canary_fact_without_provenance_never_passes(snapshot_path):
    """C8: факт без provenance не попадает в выход ни в каком виде."""
    e = OncoCoreEnricher(snapshot_path=snapshot_path)
    facts = e.enrich(mol(targets=("TP53",)))
    keys = [_key(f) for f in facts]
    assert "TP53.target.role" not in keys, "факт без provenance не проходит"
    assert keys == ["TP53.target.length.aa"], "валидный факт того же таргета проходит"
    assert any("TP53.target.role" in d for d in e.dropped)


def test_broken_snapshot_raises_snapshot_error(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({**FIXTURE, "schema_version": "9.9"}), encoding="utf-8")
    with pytest.raises(SnapshotError):
        load_snapshot(bad)


def test_target_symbol_mismatch_is_not_applicable(snapshot_path):
    e = OncoCoreEnricher(snapshot_path=snapshot_path)
    assert e.applicable(mol(targets=("BRAF",))) is False
    assert e.enrich(mol(targets=("BRAF",))) == []


def test_radar_load_enrichers_picks_plugin():
    """В окружении радара entry-point должен подхватить плагин (если установлен)."""
    try:
        from radar.plugins.loader import load_enrichers
    except ImportError:
        pytest.skip("radar-окружение недоступно (автономный прогон)")
    names = [type(e).__name__ for e in load_enrichers()]
    assert "OncoCoreEnricher" in names
