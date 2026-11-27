"""Hash-chain: append, verify, подделка задним числом, tip-continuity (МП §11)."""

from __future__ import annotations

import json
import os
from pathlib import Path

from contracts.enums import ChainRecordType

from radar.provenance.chain import GENESIS_HASH, HashChain, canonical_json, sha256_hex
from radar.provenance.verify import verify_chain, verify_tip_continuity


def test_append_and_verify(tmp_path: Path) -> None:
    chain = HashChain(tmp_path / "chain.jsonl")
    r1 = chain.append(ChainRecordType.SNAPSHOT, {"snapshot_id": "2026-09-30", "manifest_sha": "a" * 64})
    r2 = chain.append(ChainRecordType.RUN, {"run_id": "r1"})
    assert r1["prev_hash"] == GENESIS_HASH
    assert r2["prev_hash"] == r1["hash"]
    ok, n, errors = chain.verify()
    assert ok and n == 2 and not errors
    assert chain.tip() == r2["hash"]


def test_tampering_detected(tmp_path: Path) -> None:
    """Модификация задним числом = разрыв цепи (верификатор ловит)."""
    path = tmp_path / "chain.jsonl"
    chain = HashChain(path)
    chain.append(ChainRecordType.DECISION, {"action": "watch"})
    chain.append(ChainRecordType.DECISION, {"action": "develop"})
    # подделка первой записи (нельзя «переписать историю»)
    lines = path.read_text(encoding="utf-8").splitlines()
    rec = json.loads(lines[0])
    rec["data"]["action"] = "deprioritize"
    lines[0] = canonical_json(rec)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    ok, _, errors = chain.verify()
    assert not ok
    assert any("hash пересчитан" in e for e in errors)


def test_truncation_detected(tmp_path: Path) -> None:
    """Усечение снапшота цепи ловится tip-continuity (МЗ §25): новый снапшот обязан
    содержать прежний tip. Живая цепь здесь не меняется — усечена КОПИЯ (снапшот)."""
    path = tmp_path / "chain.jsonl"
    chain = HashChain(path)
    chain.append(ChainRecordType.SNAPSHOT, {"i": 1})
    chain.append(ChainRecordType.SNAPSHOT, {"i": 2})
    from radar.provenance.verify import save_tip_snapshot

    snap = save_tip_snapshot(str(path), str(tmp_path / "chain.tip"))
    # усечение СНАПШОТА (например, при пересылке на верификатор)
    snap_path = Path(snap)
    lines = snap_path.read_text(encoding="utf-8").splitlines()
    snap_path.write_text("\n".join(lines[:-1]) + "\n", encoding="utf-8")
    res = verify_tip_continuity(str(path), snap)
    assert not res.ok
    assert "отсутствует" in "\n".join(res.lines)


def test_verify_chain_missing_ok(tmp_path: Path) -> None:
    res = verify_chain(str(tmp_path / "nope.jsonl"))
    assert res.ok and res.records == 0


def test_all_chain_record_types_append(tmp_path: Path) -> None:
    """Каждый тип ChainRecordType пишется и верифицируется (МП §11)."""
    chain = HashChain(tmp_path / "c.jsonl")
    payloads = {
        ChainRecordType.SNAPSHOT: {"snapshot_id": "s", "sha": "x"},
        ChainRecordType.RUN: {"run_id": "r"},
        ChainRecordType.DECISION: {"action": "watch", "rule_ids": ["D-1"]},
        ChainRecordType.PRIORITY_CHANGE: {"program": "p1", "was": "watch", "now": "deprioritize"},
        ChainRecordType.GATE_VERDICT: {"gate": "P5", "verdict": "pass"},
        ChainRecordType.LLM_CALL: {"prompt_hash": "a" * 64, "response_hash": "b" * 64, "version": "v1"},
        ChainRecordType.MANUAL_REVIEW: {"who": "expert", "decision": "merge"},
    }
    for t, d in payloads.items():
        chain.append(t, d)
    ok, n, errors = chain.verify()
    assert ok and n == len(payloads)
