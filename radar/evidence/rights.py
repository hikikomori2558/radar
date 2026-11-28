"""Права/патенты (F5.10, Волна 3): загрузка rights/patents.csv → вход решателя.

Справочник — ДАННЫЕ (TODO_HUMAN): molecule (mol_id или INN), status
known|unknown|blocked, holder, territory, rospatent_numbers, eapv_numbers,
expiry_date, source, as_of. Справочника нет → все молекулы честно unknown +
gap «missing» (F5.10), а не выдуманный статус.

rights_owner_available (F5.13): права known у ТРЕТЬЕЙ стороны (holder ≠ наша
компания) и владелец известен → переговоры возможны → True.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from contracts.entities import RightsRecord, RightsStatus

OUR_COMPANY_MARKERS = ("изварино", "izvarino", "novaparma")  # наша компания / фикстуры


@dataclass
class RightsIndex:
    """Индекс прав по молекулам; missing=True — справочника нет (честный unknown)."""

    records: dict[str, RightsRecord] = field(default_factory=dict)  # mol_id → запись
    missing: bool = True
    as_of: str | None = None

    def status_of(self, mol_id: str | None) -> RightsStatus:
        if mol_id is None or mol_id not in self.records:
            return RightsStatus.UNKNOWN
        rec = self.records[mol_id]
        st = rec.status
        return RightsStatus(str(st.value)) if st.value else RightsStatus.UNKNOWN

    def owner_available(self, mol_id: str | None) -> bool | None:
        """Переговоры с владельцем возможны? unknown-справочник → None."""
        if mol_id is None or mol_id not in self.records:
            return None
        rec = self.records[mol_id]
        holder = rec.holder
        if self.status_of(mol_id) is not RightsStatus.KNOWN or holder is None or not holder.value:
            return None
        return not any(marker in str(holder.value).lower() for marker in OUR_COMPANY_MARKERS)


def load_rights(reference_dir: str | Path) -> RightsIndex:
    """Чтение patents.csv (+meta); файла нет → RightsIndex(missing=True)."""
    directory = Path(reference_dir)
    path = directory / "patents.csv"
    if not path.exists():
        return RightsIndex(missing=True)
    meta_path = directory / "patents.csv.meta.yml"
    as_of: str | None = None
    if meta_path.exists():
        import yaml

        meta = yaml.safe_load(meta_path.read_text(encoding="utf-8")) or {}
        as_of = str(meta.get("as_of")) if meta.get("as_of") else None
    from datetime import date as _date

    from contracts.base import Field, FieldStatus, Provenance

    from radar.provenance.chain import sha256_hex

    file_sha = sha256_hex(path.read_text(encoding="utf-8"))
    ingest_date = _date.fromisoformat(as_of) if as_of else None
    records: dict[str, RightsRecord] = {}
    with path.open("r", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            molecule = (row.get("molecule") or "").strip()
            status = (row.get("status") or "").strip().lower()
            if not molecule or status not in (st.value for st in RightsStatus):
                continue  # кривая строка справочника — не выдумываем статус
            # провенанс записи — сам справочник: source/as_of из .meta.yml, хэш файла
            provenance = [
                Provenance(
                    source_id="patents",
                    record_locator=molecule,
                    ingest_date=ingest_date or _date(1970, 1, 1),
                    raw_sha256=file_sha,
                    snapshot_id=as_of or "reference",
                )
            ]
            known_row = FieldStatus.KNOWN
            records[molecule] = RightsRecord(
                molecule=molecule,
                status=Field(status=known_row, value=RightsStatus(status), provenance=provenance),
                holder=(
                    Field(status=known_row, value=row["holder"], provenance=provenance)
                    if row.get("holder")
                    else Field(status=FieldStatus.UNKNOWN)
                ),
                territory=(
                    Field(status=known_row, value=row["territory"], provenance=provenance)
                    if row.get("territory")
                    else Field(status=FieldStatus.UNKNOWN)
                ),
                rospatent_numbers=Field(
                    status=known_row,
                    value=[n.strip() for n in (row.get("rospatent_numbers") or "").split(";") if n.strip()],
                    provenance=provenance,
                ),
                eapv_numbers=Field(
                    status=known_row,
                    value=[n.strip() for n in (row.get("eapv_numbers") or "").split(";") if n.strip()],
                    provenance=provenance,
                ),
                expiry_date=(
                    Field(status=known_row, value=_date.fromisoformat(row["expiry_date"]), provenance=provenance)
                    if row.get("expiry_date")
                    else Field(status=FieldStatus.UNKNOWN)
                ),
                provenance=provenance,
            )
    return RightsIndex(records=records, missing=False, as_of=as_of)


def gaps(rights_index: RightsIndex, stale_days: int = 365) -> list[dict[str, str]]:
    """F5.10: gap по справочнику прав: missing | stale | ok (для выпуска/досье)."""
    if rights_index.missing:
        return [{"source": "patents.csv", "status": "missing", "as_of": ""}]
    if rights_index.as_of:
        try:
            age = (date.today() - date.fromisoformat(rights_index.as_of)).days
            if age > stale_days:
                return [{"source": "patents.csv", "status": "stale", "as_of": rights_index.as_of}]
        except ValueError:
            return [{"source": "patents.csv", "status": "stale", "as_of": rights_index.as_of or ""}]
    return [{"source": "patents.csv", "status": "ok", "as_of": rights_index.as_of or ""}]
