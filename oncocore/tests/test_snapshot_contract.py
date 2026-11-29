"""Контрактные тесты снапшота знаний (P0 / ADR-0012, schema v1).

Инварианты:
1. Детерминизм: один вход (--now фиксирован) -> байт-в-байт один выход.
2. Валидность: снапшот проходит schemas/oncocore-snapshot-v1.schema.json.
3. Чувствительность к содержанию: мутация KB меняет snapshot_id (анти-стухневание).
4. Провенанс: хронология ingest_date >= publication_date >= event_date;
   snapshot_id во всех provenance совпадает с конвертом (как у радара ADR-0005).
5. Инвариант статусов: unavailable/unknown не несут value (инвариант Field радара).
"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

NOW = "2026-11-29T12:00:00+00:00"


def _emit(out: Path, genes: str = "EGFR,KRAS,TP53,HLA-A,KDM1A") -> Path:
    cmd = [sys.executable,  # интерпретатор текущего окружения (CI создаёт его без oncocore/venv)
           str(PROJECT_ROOT / "scripts" / "make_snapshot.py"),
           "--out", str(out), "--now", NOW, "--genes", genes]
    subprocess.run(cmd, check=True, cwd=PROJECT_ROOT,
                   capture_output=True, text=True)
    return out


@pytest.fixture(scope="module")
def snapshot(tmp_path_factory):
    out = _emit(tmp_path_factory.mktemp("snap") / "s1.json")
    return json.loads(out.read_text(encoding="utf-8"))


def test_deterministic_byte_identical(tmp_path):
    a = _emit(tmp_path / "a.json")
    b = _emit(tmp_path / "b.json")
    assert a.read_bytes() == b.read_bytes(), "один вход должен давать байт-в-байт один выход"


def test_schema_validation(snapshot):
    from jsonschema import Draft202012Validator
    schema = json.loads(
        (PROJECT_ROOT / "schemas" / "oncocore-snapshot-v1.schema.json")
        .read_text(encoding="utf-8"))
    errs = list(Draft202012Validator(schema).iter_errors(snapshot))
    assert not errs, errs[:3]


def test_snapshot_id_sensitivity(snapshot, tmp_path, monkeypatch):
    """Мутация содержимого KB обязана менять snapshot_id (анти-стухневание)."""
    kb_path = PROJECT_ROOT / "backend" / "onco_knowledge.py"
    original = kb_path.read_text(encoding="utf-8")
    mutated = original.replace(
        "KB_VERSION = \"0.1.0\"", "KB_VERSION = \"0.1.0-canary\"")
    assert mutated != original
    kb_path.write_text(mutated, encoding="utf-8")
    try:
        out = _emit(tmp_path / "mutated.json")
        mutated_snap = json.loads(out.read_text(encoding="utf-8"))
    finally:
        kb_path.write_text(original, encoding="utf-8")
    assert mutated_snap["snapshot_id"] != snapshot["snapshot_id"]
    assert mutated_snap["tool"]["kb_version"] == "0.1.0-canary"


def test_provenance_invariants(snapshot):
    sid = snapshot["snapshot_id"]
    for gene, rec in snapshot["targets"].items():
        for f in rec["facts"]:
            assert f["provenance"], f"{gene}/{f['key']}: KNOWN-факты без provenance невалидны"
            for p in f["provenance"]:
                assert p["snapshot_id"] == sid, "provenance.snapshot_id != конверта"
                if p.get("publication_date"):
                    assert p["ingest_date"] >= p["publication_date"]
                if p.get("event_date") and p.get("publication_date"):
                    assert p["event_date"] <= p["publication_date"]


def test_unavailable_carries_no_value(snapshot):
    for rec in snapshot["targets"].values():
        for f in rec["facts"]:
            if f["status"] in ("unavailable", "unknown"):
                assert f["value"] is None, f"{f['key']}: недоступный факт несёт value"


def test_resistance_rules_present_and_grounded(snapshot):
    rules = snapshot["resistance_rules"]
    assert len(rules) >= 60
    ids = {r["rule_id"] for r in rules}
    for must in ("AG-MSI", "LUAD-EGFR-T790M", "CRC-RAS-antiEGFR", "CML-T315I",
                 "CLL-BTK-C481S", "GIST-PDGFRA-D842V"):
        assert must in ids, must
    egfr = snapshot["targets"]["EGFR"]["facts"]
    res = [f for f in egfr if f["key"] == "target.resistance.rules"]
    assert res and "LUAD-EGFR-T790M" in res[0]["value"]
