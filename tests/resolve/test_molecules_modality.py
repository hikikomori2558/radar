"""D-03: модальность из необязательной колонки molecules.csv; нет — None."""

from __future__ import annotations

from pathlib import Path

from radar.resolve.molecules import MoleculeIndex


def test_modality_optional_column(tmp_path: Path) -> None:
    (tmp_path / "molecules.csv").write_text(
        "name,kind,mol_id,targets,modality\n"
        "drugx,inn,mol-1,AR,small_molecule\n"
        "drugy,inn,mol-2,BRCA1,\n",
        encoding="utf-8",
    )
    index = MoleculeIndex.load(tmp_path)
    assert index.modality_of("mol-1") == "small_molecule"
    assert index.modality_of("mol-2") is None


def test_no_modality_column_is_honest(tmp_path: Path) -> None:
    (tmp_path / "molecules.csv").write_text("name,kind,mol_id,targets\ndrugx,inn,mol-1,AR\n", encoding="utf-8")
    assert MoleculeIndex.load(tmp_path).modality_of("mol-1") is None
