"""RADAR-плагин CandidateEnricher поверх снапшота OncoCore (ADR-0012, МП §8).

Правила соблюдены дословно:
* факты kind=COMPUTED показываются отдельно от клинических доказательств;
* плагин НЕ влияет на рекомендацию — только поставляет факты;
* упавший плагин не валит пайплайн: любые проблемы снапшота -> SnapshotError
  (раннер радара пометит UNAVAILABLE), rule-only деградация легальна;
* сеть не используется вовсе — только файл снапшота (LD-1, LD-12).

Совместимость с контрактами радара: если пакет `contracts` доступен в
окружении (мы внутри радара), факты и провенанс возвращаются pydantic-моделями
EnrichmentFact / Provenance 1:1; вне окружения радара (собственные тесты
oncocore-facts) — совместимые словари той же формы.
"""

from __future__ import annotations

import warnings
from datetime import date, datetime
from pathlib import Path
from typing import Any

from .snapshot import SnapshotError, default_snapshot_path, load_snapshot

try:  # окружение радара
    from contracts.base import Provenance  # type: ignore
    from contracts.plugins import EnrichmentFact  # type: ignore

    _WITH_RADAR_CONTRACTS = True
except ImportError:  # автономные тесты oncocore-facts
    _WITH_RADAR_CONTRACTS = False


def _as_date(v: str) -> date:
    return date.fromisoformat(v)


class OncoCoreEnricher:
    name = "oncocore-facts"
    version = "1.0.0"

    def __init__(self, snapshot_path: str | Path | None = None):
        self._snapshot_path = Path(snapshot_path) if snapshot_path else None
        self._snapshot: dict | None = None
        self._snapshot_source: Path | None = None
        self._snapshot_sig: tuple[int, int] | None = None
        self.dropped: list[str] = []  # диагностика C8: факты без provenance

    # ------------------------------------------------------------------
    def _load(self) -> dict | None:
        path = self._snapshot_path or default_snapshot_path()
        if path is None:
            return None
        try:
            sig = (path.stat().st_size, path.stat().st_mtime_ns)
        except OSError:
            return None
        if self._snapshot is None or self._snapshot_source != path or self._snapshot_sig != sig:
            snap = load_snapshot(path, strict_provenance=False)  # C8: мягко
            self._snapshot = snap
            self._snapshot_source = path
            self._snapshot_sig = sig
            self.dropped = []
        return self._snapshot

    # ------------------------------------------------------------------
    def applicable(self, mol: Any) -> bool:
        snap = self._load()
        if not snap:
            return False
        targets = snap.get("targets", {})
        return any(str(t).upper() in targets for t in (getattr(mol, "targets", None) or []))

    # ------------------------------------------------------------------
    def enrich(self, mol: Any) -> list:
        snap = self._load()
        if not snap:
            return []
        out = []
        for raw in getattr(mol, "targets", None) or []:
            gene = str(raw).upper()
            rec = snap.get("targets", {}).get(gene)
            if not rec:
                continue
            for f in rec["facts"]:
                if not f.get("provenance"):  # C8: факт без provenance не проходит
                    self.dropped.append(f"{gene}.{f.get('key')}")
                    continue
                key = f"{gene}.{f['key']}"
                if _WITH_RADAR_CONTRACTS:
                    prov = [
                        Provenance(
                            source_id=p["source_id"],
                            source_url=p.get("source_url"),
                            record_locator=p["record_locator"],
                            event_date=_as_date(p["event_date"]) if p.get("event_date") else None,
                            publication_date=_as_date(p["publication_date"]) if p.get("publication_date") else None,
                            ingest_date=_as_date(p["ingest_date"]),
                            raw_sha256=p["raw_sha256"],
                            snapshot_id=p["snapshot_id"],
                        )
                        for p in f["provenance"]
                    ]
                    out.append(
                        EnrichmentFact(
                            mol_id=mol.mol_id,
                            key=key,
                            value=f.get("value"),
                            unit=f.get("unit"),
                            method=f["method"],
                            tool_version=f["tool_version"],
                            computed_at=datetime.fromisoformat(f["computed_at"]),
                            provenance=prov,
                            kind="COMPUTED",
                        )
                    )
                else:
                    out.append(
                        {
                            "mol_id": mol.mol_id,
                            "key": key,
                            "value": f.get("value"),
                            "unit": f.get("unit"),
                            "method": f["method"],
                            "tool_version": f["tool_version"],
                            "computed_at": f["computed_at"],
                            "provenance": f["provenance"],
                            "kind": "COMPUTED",
                            "status": f.get("status"),
                            "note": f.get("note"),
                        }
                    )
        if self.dropped:
            warnings.warn(f"oncocore-facts: пропущены факты без provenance: {self.dropped}", stacklevel=1)
        return out
