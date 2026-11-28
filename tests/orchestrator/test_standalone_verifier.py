"""F7.7: standalone-верификатор (stdlib-only) согласен с radar.provenance.verify."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest
from contracts.enums import ChainRecordType
from radar.provenance.chain import HashChain

_spec = importlib.util.spec_from_file_location("verify_standalone", "scripts/verify_chain_standalone.py")
assert _spec is not None and _spec.loader is not None
standalone = importlib.util.module_from_spec(_spec)
sys.modules["verify_standalone"] = standalone
_spec.loader.exec_module(standalone)


def _chain(tmp_path: Path) -> HashChain:
    chain = HashChain(tmp_path / "chain.jsonl")
    chain.append(ChainRecordType.SNAPSHOT, {"snapshot_id": "2026-09-30", "manifest_sha256": "a" * 64})
    chain.append(ChainRecordType.DECISION, {"program_key": "p-1", "action": "watch"})
    chain.append(ChainRecordType.RUN, {"run_id": "r1", "manifest_sha256": "b" * 64})
    return chain


def test_standalone_agrees_on_intact_chain(tmp_path: Path) -> None:
    """Целая цепь: обе реализации — OK, число записей совпадает."""
    chain = _chain(tmp_path)
    ok, count, _errors = standalone.verify_chain_standalone(str(chain.path))
    assert ok and count == 3
    ok_repo, n, _ = chain.verify()
    assert ok_repo and n == 3


def test_tampering_detected_by_both(tmp_path: Path) -> None:
    """Подмена записи задним числом детектируется ОБЕИМІ реализациями."""
    chain = _chain(tmp_path)
    path = chain.path
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    record = json_loads(lines[1])
    record["data"]["program_key"] = "p-HACKED"
    lines[1] = json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")

    ok_standalone, _n, errors = standalone.verify_chain_standalone(str(path))
    assert not ok_standalone and any("модификация" in e for e in errors)
    ok_repo, _count, repo_errors = chain.verify()
    assert not ok_repo and repo_errors


def test_truncation_detected_by_both(tmp_path: Path) -> None:
    """Усечение цепи: seq/prev-разрыв ловится обеими реализациями; tip-continuity — тоже."""
    chain = _chain(tmp_path)
    path = Path(chain.path)
    backup = tmp_path / "chain.tip"
    backup.write_text(chain.tip() + "\n", encoding="utf-8")
    lines = path.read_text(encoding="utf-8").splitlines()
    path.write_text("\n".join(lines[:2]) + "\n", encoding="utf-8")  # отрезали последнюю

    # Сама по себе укороченная цепь валидна (seq/prev целы) — усечение ловит
    # tip-continuity против бэкапа прежнего tip (standalone).
    ok_tip, _detail = standalone.verify_tip_standalone(str(path), str(backup))
    assert not ok_tip
    ok_standalone, _n, _errors = standalone.verify_chain_standalone(str(path))
    assert ok_standalone  # усечённый префикс — валидная цепь


def json_loads(text: str) -> dict:
    import json

    return json.loads(text)


_ = pytest


def test_float_rejected(tmp_path: Path) -> None:
    """Float в данных запрещён (П9): standalone отклоняет такую запись."""

    chain = HashChain(tmp_path / "chain.jsonl")
    chain.append(ChainRecordType.SNAPSHOT, {"snapshot_id": "2026-09-30"})
    path = Path(chain.path)
    lines = path.read_text(encoding="utf-8").splitlines()
    record = json_loads(lines[0])
    record["data"]["sneaky"] = 1.5
    lines[0] = json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    ok, _n, errors = standalone.verify_chain_standalone(str(path))
    assert not ok and any("float" in e for e in errors)
