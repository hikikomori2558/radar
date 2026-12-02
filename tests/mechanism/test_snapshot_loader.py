"""W2-загрузчик (MECHANISM_PLAN §W2.3, ADR-0016/0017): v1+v2, индексы,

деградация, шим плагина и паритет вендор-копии.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

SID = "a" * 64
REPO = Path(__file__).resolve().parents[2]


def _fact(gene: str, sid: str) -> dict:
    return {
        "key": "target.role",
        "value": "oncogene",
        "unit": None,
        "method": "kb",
        "tool_version": "1.0.0",
        "computed_at": "2026-11-29T12:00:00+00:00",
        "status": "known",
        "provenance": [
            {
                "source_id": "oncocore_kb",
                "record_locator": f"kb://{gene}",
                "ingest_date": "2026-11-29",
                "raw_sha256": "c" * 64,
                "snapshot_id": sid,
            }
        ],
    }


def _envelope(schema_version: str) -> dict:
    return {
        "schema_version": schema_version,
        "snapshot_id": SID,
        "generated_at": "2026-11-29T12:00:00+00:00",
        "tool": {"name": "oncocore", "version": "1.0.0", "kb_version": "0.1.0", "kb_date": "2026-11-29"},
        "input_hashes": {"kb:cancer_drivers": "b" * 64},
        "licenses": {},
        "targets": {"EGFR": {"gene": "EGFR", "facts": [_fact("EGFR", SID)]}},
        "resistance_rules": [{"rule_id": "R-1", "effect": "resistance"}],
        "counts": {},
    }


def _v1_fixture(tmp_path: Path) -> Path:
    path = tmp_path / "v1.json"
    path.write_text(json.dumps(_envelope("1.0")), encoding="utf-8")
    return path


PRAD_RULE = {
    "rule_id": "PRAD-HRD",
    "scope": "nosology",
    "cancer_type": "PRAD",
    "icd10": "C61",
    "gene_set": ["BRCA1", "BRCA2", "ATM"],
    "alteration_class": "lof",
    "effect": "sensitivity",
    "drugs_ru": ["олапариб"],
    "source_doc": "minzdrav_ru_onco",
    "source_version": "2026.11-onco-v1",
    "verified_by": None,
    "match": {"type": "variant_or_cnv_lof", "genes": ["BRCA1", "BRCA2", "ATM"]},
}


def _v2_fixture(tmp_path: Path) -> Path:
    fixture = {
        **_envelope("2.0"),
        "targets": {"AR": {"gene": "AR", "facts": [_fact("AR", SID)]}},
        "rule_index": [
            PRAD_RULE,
            {
                "rule_id": "AG-HRD",
                "scope": "agnostic",
                "cancer_type": None,
                "icd10": None,
                "gene_set": ["BRCA1", "BRCA2"],
                "alteration_class": "flag",
                "effect": "sensitivity",
                "therapy_class": "PARP-ингибиторы",
                "source_doc": "minzdrav_ru_onco",
                "source_version": "2026.11-onco-v1",
                "verified_by": None,
                "match": {"type": "flag_or", "any": [{"type": "flag", "flag": "hrd_status", "equals": "HRD+"}]},
            },
        ],
        "drug_index_ru": {"олапариб": {"rule_ids": ["PRAD-HRD"], "therapy_classes": ["PARP-ингибиторы"]}},
        "biomarker_vocab": {
            "genes": [{"symbol": "BRCA1", "aliases": ["BRCA1/2"], "sets": ["HRD"]}],
            "flags": [{"token": "msi_h"}],
            "patterns": [],
        },
        "prevalence": [],
    }
    path = tmp_path / "v2.json"
    path.write_text(json.dumps(fixture), encoding="utf-8")
    return path


def test_v2_accepted_and_rule_index_keeps_match(tmp_path: Path) -> None:
    """ADR-0017/N-1: v2 читается; rule_index ХРАНИТ match-объекты (не «плоские» правила)."""
    from radar.mechanism.snapshot import load_index, load_snapshot

    snap = load_snapshot(_v2_fixture(tmp_path))
    assert snap["schema_version"] == "2.0"
    assert snap["rule_index"][0]["match"] == {"type": "variant_or_cnv_lof", "genes": ["BRCA1", "BRCA2", "ATM"]}
    index = load_index(_v2_fixture(tmp_path))
    assert index.available and index.by_cancer_gene[("PRAD", "BRCA1")] == ["PRAD-HRD"]
    assert index.by_token.get("hrr") == ["AG-HRD"]  # flag_or → рекурсивный сбор флагов
    assert index.by_drug["олапариб"] == ["PRAD-HRD"]


def test_v1_accepted_and_9x_rejected(tmp_path: Path) -> None:
    from radar.mechanism.snapshot import SnapshotError, load_snapshot

    assert load_snapshot(_v1_fixture(tmp_path))["schema_version"] == "1.0"
    broken = tmp_path / "bad.json"
    payload = {**json.loads(_v1_fixture(tmp_path).read_text()), "schema_version": "9.9"}
    broken.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(SnapshotError):
        load_snapshot(broken)


def test_missing_snapshot_is_degradation_not_exception() -> None:
    """Отсутствие файла — available=False с ошибкой, не исключение (rule-only деградация)."""
    from radar.mechanism.snapshot import load_index

    index = load_index(Path("/nonexistent/snapshot.json"))
    assert index.available is False and index.error


def test_indexes_by_cancer_gene_and_drug(tmp_path: Path) -> None:
    """Индексы M3/M5: (cancer_type, gene) → правила; МНН → правила."""
    from radar.mechanism.snapshot import load_index, rules_for

    index = load_index(_v2_fixture(tmp_path))
    # нозологическое по (PRAD, гены) + agnostic по генам — честная семантика
    rules = rules_for(index, "PRAD", ["BRCA1", "ATM"])
    assert [r["rule_id"] for r in rules] == ["AG-HRD", "PRAD-HRD"]
    assert rules[0]["verified_by"] is None  # W2.5: эксперт-ревью не проводилось
    unknown_cancer = rules_for(index, "LUAD", ["BRCA1"])  # опухоль не совпала
    assert all(r["rule_id"] == "AG-HRD" for r in unknown_cancer)  # agnostic только


def _plugin_path() -> None:
    import sys

    path = str(REPO / "oncocore-facts" / "src")
    if path not in sys.path:
        sys.path.insert(0, path)


def test_plugin_shim_uses_radar_loader(tmp_path: Path) -> None:
    """ADR-0017 §6: плагин — на ЕДИНСТВЕННОМ загрузчике; v2 для него не чужой."""
    _plugin_path()
    import oncocore_facts.snapshot as plugin_snapshot

    assert plugin_snapshot._RADAR_LOADER is True, "шим обязан уходить в radar.mechanism.snapshot"
    snap = plugin_snapshot.load_snapshot(_v2_fixture(tmp_path), strict_provenance=False)
    assert snap["schema_version"] == "2.0"  # без шима плагин молча деградировал бы на v2


def test_vendor_copy_same_verdicts(tmp_path: Path) -> None:
    """Паритет: вендор-копия ≡ радарный загрузчик (v1 ок; 9.9 — ошибка у обоих)."""
    _plugin_path()
    from oncocore_facts._vendored_snapshot import load_snapshot as vendor_load
    from radar.mechanism.snapshot import SnapshotError, load_snapshot

    v1 = _v1_fixture(tmp_path)
    assert vendor_load(v1)["schema_version"] == load_snapshot(v1)["schema_version"] == "1.0"
    broken = tmp_path / "bad.json"
    payload = {**json.loads(v1.read_text()), "schema_version": "9.9"}
    broken.write_text(json.dumps(payload), encoding="utf-8")
    # классы разные (radar vs vendor), база одна — RuntimeError
    with pytest.raises(RuntimeError):
        vendor_load(broken)
    with pytest.raises(SnapshotError):
        load_snapshot(broken)


def test_no_oncocore_backend_import() -> None:
    """ADR-0016: загрузчик НЕ импортирует oncocore.backend (граница MBE)."""
    import sys

    assert not any(name.startswith("oncocore.backend") for name in sys.modules)
