"""Живой справочник молекул: ChEMBL (ID/синонимы/фаза) → molecules.csv + meta.

Цели: для части молекул ChEMBL/Open Targets отдают MoA; остальные — курируемые
известные цели с явной ссылкой в meta (targets_status: curated), не «парсинг».
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import re
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harvest.breaker import FetchError  # noqa: E402
from harvest.fetch import FetchClient  # noqa: E402
from harvest.report import HarvestReport  # noqa: E402
from harvest.store import RawStore  # noqa: E402

CHEMBL = "https://www.ebi.ac.uk/chembl/api/data"
SYN_TYPE = {"INN": "inn", "TRADE_NAME": "brand", "RESEARCH_CODE": "code", "SYNONYM": "code"}
CODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9-]{1,14}$")
# Известные цели с явными ссылками; targets_status=curated в meta (не парсинг).
# Модальность — курируемая классификация MoA с явной ссылкой (не парсинг ChEMBL).
CURATED_MODALITY = {
    "SARUPARIB": ("small_molecule", "https://www.ebi.ac.uk/chembl/compound_report_card/CHEMBL5095220/"),
    "TIRAGOLUMAB": ("antibody", "https://www.ebi.ac.uk/chembl/compound_report_card/CHEMBL4298050/"),
    "IVONESCIMAB": ("antibody", "https://www.ebi.ac.uk/chembl/compound_report_card/CHEMBL6068451/"),
    "EQUECABTAGENE AUTOLEUCEL": (
        "cell_therapy",
        "https://www.ebi.ac.uk/chembl/compound_report_card/CHEMBL5314674/",
    ),
    "DIVARASIB": ("small_molecule", "https://www.ebi.ac.uk/chembl/compound_report_card/CHEMBL5314604/"),
}
CURATED_TARGETS = {
    "SARUPARIB": (["PARP1", "PARP2"], "https://www.ebi.ac.uk/chembl/compound_report_card/CHEMBL5095220/"),
    "TIRAGOLUMAB": (["TIGIT"], "https://platform.opentargets.org/drug/CHEMBL4298050"),
    "IVONESCIMAB": (["PDCD1", "VEGFA"], "https://www.ebi.ac.uk/chembl/compound_report_card/CHEMBL6068451/"),
    "EQUECABTAGENE AUTOLEUCEL": (["TNFRSF17"], "https://www.ebi.ac.uk/chembl/compound_report_card/CHEMBL5314674/"),
    "DIVARASIB": (["KRAS"], "https://www.ebi.ac.uk/chembl/compound_report_card/CHEMBL5314604/"),
}


def _best(molecules: list[dict[str, Any]], term: str) -> dict[str, Any] | None:
    target = term.upper()
    for molecule in molecules:
        if str(molecule.get("pref_name") or "").upper().startswith(target):
            return molecule
    return molecules[0] if molecules else None


async def fetch_molecule(client: FetchClient, term: str) -> dict[str, Any] | None:
    """Поиск ChEMBL → detail с синонимами; None — не найдено."""
    search_url = f"{CHEMBL}/molecule/search.json?q={term}&limit=5"
    try:
        found = json.loads((await client.get(search_url, source="chembl", ext="json")).content)
    except FetchError:
        return None
    molecule = _best(list(found.get("molecules") or []), term)
    if molecule is None:
        return None
    chembl_id = str(molecule.get("molecule_chembl_id") or "")
    if not chembl_id:
        return None
    detail_url = f"{CHEMBL}/molecule/{chembl_id}.json"
    try:
        detail = json.loads((await client.get(detail_url, source="chembl", ext="json")).content)
    except FetchError:
        detail = molecule
    return {
        "chembl_id": chembl_id,
        "inn": term.lower(),  # каноническая ИНН из запроса (pref_name может быть солью)
        "pref_name": str(detail.get("pref_name") or molecule.get("pref_name") or term),
        "max_phase": detail.get("max_phase"),
        "synonyms": [
            {"name": str(item.get("molecule_synonym") or "").strip(), "type": str(item.get("syn_type") or "")}
            for item in detail.get("molecule_synonyms") or []
            if item.get("molecule_synonym")
        ],
    }


def rows_for(entry: dict[str, Any], targets: list[str], modality: str = "") -> list[dict[str, str]]:
    """Строки molecules.csv: каноническая ИНН + значимые синонимы (дедуп, без мусора)."""
    mol_id = f"mol-{entry['chembl_id']}"
    target_text = ";".join(targets)
    inn = str(entry.get("inn") or entry["pref_name"]).lower()
    rows: list[dict[str, str]] = [
        {"name": inn, "kind": "inn", "mol_id": mol_id, "targets": target_text, "modality": modality}
    ]
    seen = {inn}
    for synonym in entry["synonyms"]:
        name = synonym["name"].strip().lower()
        if not name or name in seen or len(name) > 40:
            continue
        kind = SYN_TYPE.get(synonym["type"].upper(), "code")
        if kind == "code" and not CODE_RE.match(name.upper()):
            continue
        seen.add(name)
        rows.append({"name": name, "kind": kind, "mol_id": mol_id, "targets": target_text, "modality": modality})
    return rows


def _modality_for(entry: dict[str, Any]) -> tuple[str, str]:
    """Курируемая модальность по pref_name (соль/вариант матчится по префиксу)."""
    name = entry["pref_name"].upper()
    for key, value in CURATED_MODALITY.items():
        if name.startswith(key) or key.startswith(name):
            return value
    return "", ""


def _targets_for(entry: dict[str, Any]) -> tuple[list[str], str]:
    """Курируемые цели по pref_name (соль/вариант названия матчится по префиксу)."""
    name = entry["pref_name"].upper()
    for key, value in CURATED_TARGETS.items():
        if name.startswith(key) or key.startswith(name):
            return value
    return [], ""


def write_reference(entries: list[dict[str, Any]], *, out_dir: Path, as_of: date) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = [row for entry in entries for row in rows_for(entry, _targets_for(entry)[0], _modality_for(entry)[0])]
    rows.sort(key=lambda row: (row["mol_id"], row["name"]))
    with (out_dir / "molecules.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["name", "kind", "mol_id", "targets", "modality"])
        writer.writeheader()
        writer.writerows(rows)
    targets_meta = {
        entry.get("inn", entry["pref_name"]).lower(): {
            "targets": _targets_for(entry)[0],
            "source_url": _targets_for(entry)[1],
        }
        for entry in entries
        if _targets_for(entry)[0]
    }
    meta = {
        "source": "ChEMBL REST (molecule search + detail)",
        "license": "CC BY-SA 4.0",
        "as_of": as_of.isoformat(),
        "synthetic": False,
        "targets_status": "curated (known MoA; см. targets)",
        "targets": targets_meta,
        "modality_status": "curated (класс MoA; см. modalities)",
        "modalities": {
            entry.get("inn", entry["pref_name"]).lower(): {
                "modality": _modality_for(entry)[0],
                "source_url": _modality_for(entry)[1],
            }
            for entry in entries
            if _modality_for(entry)[0]
        },
        "molecules": {
            entry["pref_name"]: {"chembl_id": entry["chembl_id"], "max_phase": entry["max_phase"]} for entry in entries
        },
        "fetched_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    (out_dir / "molecules.csv.meta.yml").write_text(
        "\n".join(f"{key}: {json.dumps(value, ensure_ascii=False)}" for key, value in meta.items()) + "\n",
        encoding="utf-8",
    )


async def harvest_terms(terms: list[str], *, raw_root: Path) -> list[dict[str, Any]]:
    store = RawStore(raw_root)
    client = FetchClient(store=store, report=HarvestReport(), rate_per_sec=2.0)
    try:
        results = await asyncio.gather(*(fetch_molecule(client, term) for term in terms))
    finally:
        await client.close()
    return [entry for entry in results if entry is not None]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ChEMBL → molecules.csv (живой справочник)")
    parser.add_argument("--terms", required=True, help="INN через запятую")
    parser.add_argument("--out", default="data/reference-live")
    parser.add_argument("--raw-cache", default="data/external/raw")
    args = parser.parse_args(argv)
    terms = [item.strip() for item in args.terms.split(",") if item.strip()]
    entries = asyncio.run(harvest_terms(terms, raw_root=Path(args.raw_cache)))
    if not entries:
        print("ничего не найдено в ChEMBL", file=sys.stderr)
        return 1
    write_reference(entries, out_dir=Path(args.out), as_of=date.today())
    print(f"molecules: {Path(args.out) / 'molecules.csv'} | молекул: {len(entries)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
