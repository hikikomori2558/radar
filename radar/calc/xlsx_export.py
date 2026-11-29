"""XLSX с ЖИВЫМИ формулами (МП §S7): «редактируемая модель расчёта» (КС слайд 14).

Один лист Model: входы в колонке B (строки 1–9), формулы ниже со ссылками на них.
Проверка: пересчёт в LibreOffice headless (xlsx→csv) совпадает с Python до копейки.
Один лист — потому что дефолтный CSV-экспорт LibreOffice отдаёт первый лист целиком.
"""

from __future__ import annotations

import shutil
import subprocess
from decimal import Decimal
from pathlib import Path

from openpyxl import Workbook

from radar.calc.consts import ERR_MSG_MAX, SOFFICE_TIMEOUT_S

INPUTS_ORDER = [
    "eligible",
    "access_share",
    "prescribing_share",
    "therapy_months",
    "packs_per_month",
    "price_per_pack",
    "vat_rate",
    "discount_rate",
    "company_supply_share",
]


def build_model_xlsx(values: dict[str, Decimal], out_path: str | Path) -> Path:
    """Лист Model: входы A1:B9, затем живые формулы treated/packs/net_price/revenue."""
    wb = Workbook()
    model = wb.active
    model.title = "Model"
    model["A1"] = "INPUTS"
    row_of: dict[str, int] = {}
    for i, key in enumerate(INPUTS_ORDER, start=2):
        model.cell(row=i, column=1, value=key)
        model.cell(row=i, column=2, value=float(values[key]))
        row_of[key] = i

    base = len(INPUTS_ORDER) + 2  # строка с treated
    model.cell(row=base, column=1, value="treated")
    model.cell(
        row=base,
        column=2,
        value=f"=ROUND(B{row_of['eligible']}*B{row_of['access_share']}*B{row_of['prescribing_share']},0)",
    )
    model.cell(row=base + 1, column=1, value="packs")
    model.cell(
        row=base + 1,
        column=2,
        value=f"=B{base}*B{row_of['therapy_months']}*B{row_of['packs_per_month']}",
    )
    model.cell(row=base + 2, column=1, value="net_price")
    model.cell(row=base + 2, column=2, value=f"=B{row_of['price_per_pack']}/(1+B{row_of['vat_rate']})")
    model.cell(row=base + 3, column=1, value="revenue")
    model.cell(
        row=base + 3,
        column=2,
        value=f"=B{base + 1}*B{base + 2}*(1-B{row_of['discount_rate']})*B{row_of['company_supply_share']}",
    )

    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(target))
    return target


def find_soffice() -> str | None:
    """D-05: LibreOffice ищется в PATH (homebrew-путь — фолбэк, не hardcode)."""
    fallback = "/opt/homebrew/bin/soffice"
    return shutil.which("soffice") or (fallback if Path(fallback).exists() else None)


def recalc_with_libreoffice(xlsx_path: Path, workdir: Path) -> dict[str, str]:
    """Пересчёт формул LibreOffice headless: xlsx → csv (первый лист = Model).

    openpyxl сохраняет формулы БЕЗ кэша значений → LibreOffice обязан вычислить
    их при загрузке; csv содержит готовые числа.
    """

    workdir.mkdir(parents=True, exist_ok=True)
    soffice = find_soffice()
    if soffice is None:
        raise FileNotFoundError("LibreOffice (soffice) не найден — пересчёт формул невозможен (D-05)")
    cmd = [
        soffice,
        "--headless",
        "--convert-to",
        "csv",
        "--outdir",
        str(workdir),
        str(xlsx_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=SOFFICE_TIMEOUT_S)  # noqa: S603
    csv_path = workdir / (xlsx_path.stem + ".csv")
    if not csv_path.exists():
        stderr_head = proc.stderr[:ERR_MSG_MAX]
        raise RuntimeError(f"LibreOffice не создал csv: {stderr_head}")
    rows: dict[str, str] = {}
    for line in csv_path.read_text(encoding="utf-8").splitlines():
        parts = line.split(",")
        if len(parts) >= 2 and parts[0]:
            rows[parts[0].strip().strip('"')] = parts[1].strip().strip('"')
    return rows
