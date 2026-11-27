"""Hash-chain append-only (МП §11, МЗ §24): каждый вердикт/решение пишется с хэшем.

record = {"seq": N, "data": {...}, "prev_hash": ..., "hash": sha256(prev + canonical(data))}
Genesis-якорь: sha256 содержимого начального файла. Верификация — radar/provenance/verify.py.
Опровергнутые предсказания НЕ удаляются — рядом дописывается outcome-запись.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

from contracts.enums import ChainRecordType

GENESIS_HASH = "0" * 64


def canonical_json(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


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

    def tip(self) -> str:
        records = self._load()
        return records[-1]["hash"] if records else GENESIS_HASH

    def append(self, record_type: ChainRecordType, data: dict[str, Any]) -> dict[str, Any]:
        existing = self._load()
        record: dict[str, Any] = {
            "seq": len(existing),
            "type": record_type.value,
            "data": data,
            "prev_hash": self.tip(),
        }
        record["hash"] = sha256_hex(
            record["prev_hash"] + canonical_json(record["data"]) + f"{record['seq']}{record['type']}"
        )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(canonical_json(record) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        return record

    def verify(self) -> tuple[bool, int, list[str]]:
        errors: list[str] = []
        records = self._load()
        prev = GENESIS_HASH
        for i, rec in enumerate(records):
            expected_payload = (
                rec.get("prev_hash") + canonical_json(rec.get("data")) + f"{rec.get('seq')}{rec.get('type')}"
            )
            if rec.get("prev_hash") != prev:
                errors.append(f"seq {i}: prev_hash не совпадает с предыдущим tip (разрыв цепи)")
                return False, i, errors
            if rec.get("hash") != sha256_hex(expected_payload):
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
