"""Hash-chain append-only (МП §11, МЗ §24): каждый вердикт/решение пишется с хэшем.

Формула (после ревью omni_review Ф1): hash = sha256(canonical_json({prev, seq, type, data})) —
структурный payload без конкатенации, исключает коллизии вида seq=1/type=23 vs seq=12/type=3.
Append под flock — безопасен при конкуренции двух процессов (оркестратор Ф6).
Опровергнутые предсказания НЕ удаляются — рядом дописывается outcome-запись.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
from pathlib import Path
from typing import Any

from contracts.enums import ChainRecordType

GENESIS_HASH = "0" * 64


def canonical_json(data: Any) -> str:
    """Канонический JSON: сортировка ключей, без пробелов, UTF-8.

    Float НЕ допускается в данных цепи (недетерминизм repr на платформах, П9);
    числа — int или Decimal-как-строка.
    """
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _assert_no_floats(data: Any) -> None:
    if isinstance(data, float):
        raise TypeError("float в данных цепи запрещён (детерминизм, П9); используй Decimal-как-строку")
    if isinstance(data, dict):
        for v in data.values():
            _assert_no_floats(v)
    elif isinstance(data, (list, tuple)):
        for v in data:
            _assert_no_floats(v)


def sha256_hex(payload: str) -> str:
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class HashChain:
    """Append-only цепочка записей в JSONL. Запись задним числом рвёт цепочку."""

    def __init__(self, path: str | Path = "data/artifacts/chain.jsonl") -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _load(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        return [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines() if line.strip()]

    @staticmethod
    def _hash_of(prev: str, seq: int, rtype: str, data: dict[str, Any]) -> str:
        payload = {"prev": prev, "seq": seq, "type": rtype, "data": data}
        return sha256_hex(canonical_json(payload))

    def tip(self) -> str:
        records = self._load()
        return records[-1]["hash"] if records else GENESIS_HASH

    def append(self, record_type: ChainRecordType, data: dict[str, Any]) -> dict[str, Any]:
        """Append под эксклюзивным flock: чтение seq/prev и запись — единый критический блок."""
        _assert_no_floats(data)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a+", encoding="utf-8") as fh:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            try:
                fh.seek(0)
                existing = [json.loads(line) for line in fh if line.strip()]
                record: dict[str, Any] = {
                    "seq": len(existing),
                    "type": record_type.value,
                    "data": data,
                    "prev_hash": existing[-1]["hash"] if existing else GENESIS_HASH,
                }
                record["hash"] = self._hash_of(record["prev_hash"], record["seq"], record["type"], data)
                fh.write(canonical_json(record) + "\n")
                fh.flush()
                os.fsync(fh.fileno())
            finally:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        return record

    def verify(self) -> tuple[bool, int, list[str]]:
        errors: list[str] = []
        records = self._load()
        prev = GENESIS_HASH
        for i, rec in enumerate(records):
            if rec.get("seq") != i:
                errors.append(f"позиция {i}: seq {rec.get('seq')} — разрыв нумерации")
                return False, i, errors
            prev_hash = str(rec.get("prev_hash", ""))
            expected = self._hash_of(prev_hash, int(rec.get("seq", -1)), str(rec.get("type")), rec.get("data", {}))
            if prev_hash != prev:
                errors.append(f"seq {i}: prev_hash не совпадает с предыдущим tip (разрыв цепи)")
                return False, i, errors
            if rec.get("hash") != expected:
                errors.append(f"seq {i}: hash пересчитан, не совпадает (модификация задним числом)")
                return False, i, errors
            prev = rec["hash"]
        return True, len(records), errors

    def tip_continuity_ok(self, new_snapshot_path: str | Path) -> tuple[bool, str]:
        """Новый снапшот цепи обязан содержать прежний tip той же строкой (МЗ §25)."""
        other = Path(new_snapshot_path)
        if not other.exists():
            return False, f"снапшот цепи не найден: {other}"
        current_tip = self.tip()
        for line in other.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rec = json.loads(line)
                if rec.get("hash") == current_tip:
                    return True, current_tip
        return False, f"tip {current_tip[:16]}… отсутствует в снапшоте {other.name} (усечение/пересборка)"
