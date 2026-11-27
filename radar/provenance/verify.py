"""Независимый верификатор hash-chain (МП §11): пересчёт от genesis + tip-continuity."""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path

from radar.provenance.chain import GENESIS_HASH, HashChain, canonical_json, sha256_hex  # noqa: F401

DEFAULT_CHAIN = "data/artifacts/chain.jsonl"
DEFAULT_TIP_BACKUP = "data/artifacts/chain.tip"


@dataclass
class VerifyResult:
    ok: bool
    records: int = 0
    lines: list[str] = field(default_factory=list)


def verify_chain(chain_path: str = DEFAULT_CHAIN) -> VerifyResult:
    if not Path(chain_path).exists():
        return VerifyResult(
            ok=True, records=0, lines=[f"chain отсутствует ({chain_path}); инициализация — при первом append"]
        )
    chain = HashChain(chain_path)
    ok, count, errors = chain.verify()
    lines: list[str] = [f"records: {count}", f"tip: {chain.tip()[:16]}…", *errors]
    lines.append("chain ЦЕЛА" if ok else "chain ПОВРЕЖДЕНА — алерт")
    return VerifyResult(ok=ok, records=count, lines=lines)


def verify_tip_continuity(chain_path: str = DEFAULT_CHAIN, snapshot_path: str = DEFAULT_TIP_BACKUP) -> VerifyResult:
    """Новый снапшот цепи обязан содержать прежний tip (МЗ §25)."""
    if not Path(snapshot_path).exists():
        return VerifyResult(ok=True, lines=[f"tip-снапшот отсутствует ({snapshot_path}); пропущено"])
    chain = HashChain(chain_path)
    ok, detail = chain.tip_continuity_ok(snapshot_path)
    return VerifyResult(ok=ok, lines=[f"tip-continuity: {detail}"])


def save_tip_snapshot(chain_path: str = DEFAULT_CHAIN, out_path: str = DEFAULT_TIP_BACKUP) -> str:
    """Копия цепи для независимой проверки tip-continuity (бэкап на верификатор)."""
    from radar.provenance.atomic import atomic_write_text

    content = Path(chain_path).read_text(encoding="utf-8") if Path(chain_path).exists() else ""
    atomic_write_text(out_path, content)
    return out_path


if __name__ == "__main__":
    args = sys.argv[1:]
    chain = args[0] if args else DEFAULT_CHAIN
    snap = args[1] if len(args) > 1 else DEFAULT_TIP_BACKUP
    res = verify_chain(chain)
    print("\n".join(res.lines))
    res2 = verify_tip_continuity(chain, snap)
    print("\n".join(res2.lines))
    ok = res.ok and res2.ok
    print(f"verify-chain: {'OK' if ok else 'FAIL'}")
    sys.exit(0 if ok else 1)
