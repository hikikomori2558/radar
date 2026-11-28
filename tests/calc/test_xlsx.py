"""XLSX с живыми формулами ≡ Python (МП §S7): пересчёт LibreOffice headless до копейки."""

from __future__ import annotations

import shutil
import subprocess
from decimal import Decimal
from pathlib import Path

import pytest
from contracts.calc import DemandViewKind, ScenarioKind
from radar.calc.engine import compute
from radar.calc.inputs import load_assumptions, value_for
from radar.calc.xlsx_export import build_model_xlsx, recalc_with_libreoffice


def _values_base() -> dict[str, Decimal]:
    values = load_assumptions("config/calc_defaults.yml")
    return {key: value_for(a, ScenarioKind.BASE) for key, a in values.items()}


SOFFICE = shutil.which("soffice") or "/opt/homebrew/bin/soffice"


def _soffice_available() -> bool:
    try:
        subprocess.run([SOFFICE, "--version"], capture_output=True, check=True, timeout=60)
        return True
    except (subprocess.SubprocessError, OSError):
        return False


@pytest.mark.needs_soffice
@pytest.mark.skipif(not _soffice_available(), reason="LibreOffice недоступен")
def test_xlsx_formulas_match_python(tmp_path: Path) -> None:
    values = _values_base()
    xlsx = build_model_xlsx(values, tmp_path / "model.xlsx")
    rows = recalc_with_libreoffice(xlsx, tmp_path / "out")

    res = compute(
        load_assumptions("config/calc_defaults.yml"),
        ScenarioKind.BASE,
        DemandViewKind.COHORT,
        config={
            "horizon_start": 2028,
            "horizon_end": 2030,
            "view_year": 2028,
            "ramp_months": 6,
            "survival_kind": "fixed",
        },
    )
    expected_treated = res.result.treated
    expected_packs = res.result.packs
    expected_revenue = res.result.revenue

    assert int(Decimal(rows["treated"])) == expected_treated
    assert Decimal(rows["packs"]).normalize() == expected_packs.normalize()
    assert Decimal(rows["revenue"]).normalize() == expected_revenue.normalize()


@pytest.mark.needs_soffice
@pytest.mark.skipif(not _soffice_available(), reason="LibreOffice недоступен")
def test_xlsx_recalc_on_edit(tmp_path: Path) -> None:
    """Редактируемая модель: меняем цену в Inputs → пересчёт LibreOffice даёт новую выручку."""
    values = _values_base()
    values["price_per_pack"] = Decimal("50000")
    xlsx = build_model_xlsx(values, tmp_path / "model2.xlsx")
    rows = recalc_with_libreoffice(xlsx, tmp_path / "out2")
    assert Decimal(rows["revenue"]).normalize() == Decimal("36000000")  # 720 × 50 000
