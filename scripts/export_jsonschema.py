"""Экспорт JSON Schema из pydantic-контрактов в contracts/jsonschema/ (МП §6.3).

Это «договор» для человека, который пишет парсеры. Атомарная запись: tmp → fsync → rename.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from pydantic import BaseModel

import contracts

OUT_DIR = Path("contracts/jsonschema")

MODELS: list[type[BaseModel]] = [
    contracts.Provenance,
    contracts.ProvenanceRef,
    contracts.SnapshotManifest,
    contracts.SnapshotSource,
    contracts.SourceRecord,
    contracts.Molecule,
    contracts.Trial,
    contracts.Program,
    contracts.RegEvent,
    contracts.RightsRecord,
    contracts.Cohort,
    contracts.Assumption,
    contracts.Scenario,
    contracts.DemandResult,
    contracts.Decision,
    contracts.Dossier,
    contracts.MetricRecord,
    contracts.GateVerdictRecord,
    contracts.StepSpec,
    contracts.Job,
    contracts.Lease,
    contracts.StepResult,
    contracts.EnrichmentFact,
]


def atomic_write(path: Path, content: str) -> None:
    tmp = tempfile.NamedTemporaryFile(  # noqa: SIM115 — закрытие управляется try/finally
        "w", dir=path.parent, delete=False, suffix=".tmp", encoding="utf-8"
    )
    try:
        tmp.write(content)
        tmp.flush()
        os.fsync(tmp.fileno())
        tmp.close()
        os.replace(tmp.name, path)
    finally:
        if os.path.exists(tmp.name):
            os.unlink(tmp.name)


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    for model in MODELS:
        schema = model.model_json_schema()
        schema["$id"] = f"https://radar.local/jsonschema/{model.__name__}.json"
        payload = json.dumps(schema, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        atomic_write(OUT_DIR / f"{model.__name__}.json", payload)
        written.append(model.__name__)
    print(f"exported {len(written)} schemas -> {OUT_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
