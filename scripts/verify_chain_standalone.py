"""Standalone-верификатор hash-chain (F7.7): ТОЛЬКО stdlib, без импорта radar.

Пересчёт от genesis + опциональная tip-continuity против бэкапа. Должен давать
тот же вердикт, что radar.provenance.verify (тест проверяет обе на одной цепи,
включая подмену записи и усечение).

Формат записи (radar/provenance/chain.py): hash = sha256(canonical_json({
  prev: prev_hash, seq, type, data})).
canonical_json = sort_keys + ensure_ascii=False + компактные разделители; float
в данных запрещён (П9) — верификатор отклоняет float-значения.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

GENESIS_HASH = "0" * 64


def _canonical(data: object) -> str:
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _no_floats(node: object) -> bool:
    if isinstance(node, float):
        return False
    if isinstance(node, dict):
        return all(_no_floats(v) for v in node.values())
    if isinstance(node, list):
        return all(_no_floats(v) for v in node)
    return True


def _hash_of(prev: str, seq: int, rtype: str, data: dict) -> str:
    return hashlib.sha256(_canonical({"prev": prev, "seq": seq, "type": rtype, "data": data}).encode()).hexdigest()


def verify_chain_standalone(chain_path: str) -> tuple[bool, int, list[str]]:  # noqa: PLR0911 — ветви = проверки цепи
    """Пересчёт цепи от genesis: seq-нумерация, prev-непрерывность, хэши, отсутствие float."""
    path = Path(chain_path)
    if not path.exists():
        return True, 0, [f"chain отсутствует ({chain_path})"]
    errors: list[str] = []
    prev = GENESIS_HASH
    count = 0
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines()):
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError as e:
            return False, i, [f"позиция {i}: строка не JSON: {e}"]
        if int(rec.get("seq", -1)) != i:
            return False, i, [f"позиция {i}: seq {rec.get('seq')} — разрыв нумерации"]
        data = rec.get("data", {})
        if not _no_floats(data):
            return False, i, [f"seq {i}: float в данных запрещён (П9)"]
        prev_hash = str(rec.get("prev_hash", ""))
        expected = _hash_of(prev_hash, int(rec["seq"]), str(rec.get("type")), data)
        if prev_hash != prev:
            return False, i, [f"seq {i}: prev_hash не совпадает с предыдущим tip (разрыв цепи)"]
        if rec.get("hash") != expected:
            return False, i, [f"seq {i}: hash пересчитан, не совпадает (модификация задним числом)"]
        prev = rec["hash"]
        count = i + 1
    return True, count, errors


def verify_tip_standalone(chain_path: str, tip_backup_path: str) -> tuple[bool, str]:
    """Tip-continuity: прежний tip обязан присутствовать в новой цепи (МЗ §25)."""
    backup = Path(tip_backup_path)
    if not backup.exists():
        return True, "tip-снапшот отсутствует; пропущено"
    expected_tip = backup.read_text(encoding="utf-8").strip()
    chain = Path(chain_path)
    if not chain.exists():
        return False, "цепь отсутствует, а tip-снапшот есть"
    hashes = [json.loads(line)["hash"] for line in chain.read_text(encoding="utf-8").splitlines() if line.strip()]
    ok = expected_tip in hashes
    return ok, "прежний tip найден в цепи" if ok else "прежний tip ОТСУТСТВУЕТ — усечение цепи"


def main() -> int:
    parser = argparse.ArgumentParser(description="Standalone-верификатор hash-chain (только stdlib)")
    parser.add_argument("chain", nargs="?", default="data/artifacts/chain.jsonl")
    parser.add_argument("tip_backup", nargs="?", default="data/artifacts/chain.tip")
    args = parser.parse_args()
    ok, count, errors = verify_chain_standalone(args.chain)
    print(f"records: {count}")
    for line in errors:
        print(line)
    ok_tip, detail = verify_tip_standalone(args.chain, args.tip_backup)
    print(f"tip-continuity: {detail}")
    print(f"verify-chain (standalone): {'OK' if ok and ok_tip else 'FAIL'}")
    return 0 if ok and ok_tip else 1


if __name__ == "__main__":
    sys.exit(main())
