"""Пакет передачи (КС слайд 14): состав без manual.md/PDF/секретов/external."""

from __future__ import annotations

import zipfile
from pathlib import Path

from scripts.make_package import make_package


def test_package_excludes_internal_files(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    (root / "README.md").write_text("# radar\n", encoding="utf-8")
    (root / "RADAR_SWARM_MASTER_PROMPT.md").write_text("# spec\n", encoding="utf-8")
    (root / "manual.md").write_text("internal\n", encoding="utf-8")
    (root / "secret.key").write_text("-----KEY-----\n", encoding="utf-8")
    (root / "case.pdf").write_bytes(b"%PDF-1.4")
    (root / "data" / "external" / "customer.xlsx").parent.mkdir(parents=True)
    (root / "data" / "external" / "customer.xlsx").write_bytes(b"xlsx")
    (root / "data" / "fixtures" / "snapshots" / "A" / "manifest.json").parent.mkdir(parents=True)
    (root / "data" / "fixtures" / "snapshots" / "A" / "manifest.json").write_text("{}", encoding="utf-8")
    (root / "data" / "snapshots" / "2026-10-31" / "manifest.json").parent.mkdir(parents=True)
    (root / "data" / "snapshots" / "2026-10-31" / "manifest.json").write_text("{}", encoding="utf-8")
    (root / "data" / "reference-live" / "molecules.csv").parent.mkdir(parents=True)
    (root / "data" / "reference-live" / "molecules.csv").write_text("name\n", encoding="utf-8")
    (root / "data" / "artifacts").mkdir(parents=True)
    (root / "data" / "artifacts" / "oncocore-snapshot-v2.json").write_text("{}", encoding="utf-8")
    (root / "data" / "artifacts" / "other.json").write_text("{}", encoding="utf-8")
    (root / "models").mkdir()
    (root / "models" / "registry.json").write_text("{}", encoding="utf-8")
    (root / "data" / "run" / "demo").mkdir(parents=True)
    (root / "data" / "run" / "demo" / "run_result.json").write_text("{}", encoding="utf-8")
    (root / "data" / "run" / "other").mkdir(parents=True)
    (root / "data" / "run" / "other" / "run_result.json").write_text("{}", encoding="utf-8")
    (root / "hf-cache" / "hub").mkdir(parents=True)
    (root / "hf-cache" / "hub" / "model.bin").write_bytes(b"x")
    (root / "docs" / "TODO_HUMAN.md").parent.mkdir(parents=True, exist_ok=True)
    (root / "docs" / "TODO_HUMAN.md").write_text("# TODO_HUMAN\n", encoding="utf-8")

    out = make_package(root, tmp_path / "dist" / "package.zip", run_id="demo")
    names = set(zipfile.ZipFile(out).namelist())

    assert "README.md" in names
    assert "RADAR_SWARM_MASTER_PROMPT.md" in names  # спецификация входит
    assert "data/fixtures/snapshots/A/manifest.json" in names  # фикстуры входят
    assert "data/snapshots/2026-10-31/manifest.json" in names  # боевой срез
    assert "data/reference-live/molecules.csv" in names
    assert "data/artifacts/oncocore-snapshot-v2.json" in names
    assert "models/registry.json" in names
    assert "data/run/demo/run_result.json" in names  # выбранный прогон
    assert "docs/TODO_HUMAN.md" in names
    assert "PACKAGE_MANIFEST.txt" in names
    # исключения (ADR-0003)
    assert "manual.md" not in names
    assert "secret.key" not in names
    assert "case.pdf" not in names
    assert "data/external/customer.xlsx" not in names
    assert "data/artifacts/other.json" not in names
    assert "data/run/other/run_result.json" not in names
    assert "hf-cache/hub/model.bin" not in names
