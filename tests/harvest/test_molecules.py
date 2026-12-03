"""ChEMBL-справочник: поиск/синонимы → molecules.csv + meta (MockTransport, без сети)."""

from __future__ import annotations

import asyncio
import csv
import random
from datetime import date
from pathlib import Path

import httpx
from harvest.fetch import FetchClient
from harvest.store import RawStore
from scripts.harvest_molecules import fetch_molecule, rows_for, write_reference


async def _no_sleep(_seconds: float) -> None:
    return None


def _client(handler) -> FetchClient:
    return FetchClient(
        store=RawStore(Path("/tmp") / "chembl_test_raw"),
        client_factory=lambda _proxy: httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        rate_per_sec=0,
        backoff_base=0,
        rng=random.Random(1),
        sleeper=_no_sleep,
    )


def test_fetch_molecule_and_synonyms(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "search.json" in request.url.path:
            return httpx.Response(
                200, json={"molecules": [{"molecule_chembl_id": "CHEMBL1", "pref_name": "SARUPARIB"}]}
            )
        return httpx.Response(
            200,
            json={
                "molecule_chembl_id": "CHEMBL1",
                "pref_name": "SARUPARIB",
                "max_phase": 3.0,
                "molecule_synonyms": [
                    {"molecule_synonym": "AZD5305", "syn_type": "RESEARCH_CODE"},
                    {"molecule_synonym": "Saruparib", "syn_type": "INN"},
                    {"molecule_synonym": "very long descriptive name beyond forty characters", "syn_type": "SYNONYM"},
                ],
            },
        )

    entry = asyncio.run(fetch_molecule(_client(handler), "saruparib"))
    assert entry is not None and entry["chembl_id"] == "CHEMBL1"
    rows = rows_for(entry, ["PARP1", "PARP2"])
    names = [row["name"] for row in rows]
    assert names[0] == "saruparib"
    assert "azd5305" in names and rows[0]["targets"] == "PARP1;PARP2"
    assert all(len(name) <= 40 for name in names)  # длинные описания отброшены


def test_write_reference_csv_and_meta(tmp_path: Path) -> None:
    entries = [{"chembl_id": "CHEMBL1", "pref_name": "SARUPARIB", "max_phase": 3.0, "synonyms": []}]
    write_reference(entries, out_dir=tmp_path, as_of=date(2026, 12, 3))
    rows = list(csv.DictReader((tmp_path / "molecules.csv").open(encoding="utf-8")))
    assert rows == [
        {
            "name": "saruparib",
            "kind": "inn",
            "mol_id": "mol-CHEMBL1",
            "targets": "PARP1;PARP2",
            "modality": "small_molecule",
        }
    ]
    meta = (tmp_path / "molecules.csv.meta.yml").read_text(encoding="utf-8")
    assert "CC BY-SA" in meta and "curated" in meta
    assert "small_molecule" in meta and "CHEMBL5095220" in meta


def test_unknown_term_returns_none() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"molecules": []})

    assert asyncio.run(fetch_molecule(_client(handler), "nonexistent")) is None
