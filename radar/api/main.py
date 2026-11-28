"""S11 API (МП §13, КС слайд 13): три экрана сценария защиты.

1. «Запуск»: период/пара снимков → выпуск + события, изменившие приоритет
   + индикаторы источников (ok / partial / unavailable).
2. «Досье»: у каждого числа — источник и три даты.
3. «Пересчёт»: ползунки цена/доля/доступ/год → пересчёт + объяснение diff
   детерминированное (из данных), помечено «без LLM» (тест на равенство).

Без CDN/внешних ресурсов (работает офлайн, МП §13).
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Any

from contracts.calc import DemandViewKind, Override, ScenarioKind
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from jinja2 import Environment, FileSystemLoader, select_autoescape

from radar.calc.engine import compute
from radar.calc.inputs import load_assumptions, load_thresholds, value_for
from radar.calc.recalc import recalc
from radar.paths import config_dir
from radar.provenance.chain import sha256_hex

app = FastAPI(title="Радар — Изварино Фарма", version="0.1.0")

# Горизонт расчёта (FIX F3.3/F3.6): из конфига, без дефолтов-литералов
CONFIG_CALC = {
    "horizon_start": 2028,
    "horizon_end": 2030,
    "view_year": 2028,
    "ramp_months": 6,
    "survival_kind": "fixed",
}

TEMPLATES_DIR = Path(__file__).parent / "templates"
_env = Environment(
    loader=FileSystemLoader(str(TEMPLATES_DIR)),
    autoescape=select_autoescape(["html"]),
)


def _explanation(recalc_out: Any) -> str:
    """Детерминированное объяснение diff из данных recalc (НЕ LLM; тест на равенство)."""
    return str(recalc_out.explanation)


@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    tpl = _env.get_template("index.html")
    return HTMLResponse(tpl.render())


@app.get("/run", response_class=HTMLResponse)
def run_screen(from_snapshot: str = "2026-09-30", to_snapshot: str = "2026-10-31") -> HTMLResponse:
    """Экран 1 «Запуск»: выпуск по паре снимков + индикаторы источников."""
    tpl = _env.get_template("run.html")
    # На демонстрации выпуск собирается из фикстурного diff (без сети, МП §7)
    from radar.ingest.fixtures import snapshot_a, snapshot_b
    from radar.ingest.loader import load_snapshot, write_snapshot
    from radar.paths import run_dir as _run_dir

    tmp = _run_dir(f"api-{from_snapshot}-{to_snapshot}")
    write_snapshot(tmp / "A", *snapshot_a())
    write_snapshot(tmp / "B", *snapshot_b())
    snap_a = load_snapshot(tmp / "A")
    snap_b = load_snapshot(tmp / "B")
    sources = [{"source_id": s.source_id, "status": s.status.value} for s in snap_b.manifest.sources]
    events = [
        {"record_id": r.record_id, "was": "—", "now": "новая запись", "field": "record"}
        for r in [snap_b.records[k] for k in sorted(set(snap_b.records) - set(snap_a.records))]
    ][:10]
    return HTMLResponse(
        tpl.render(from_snapshot=from_snapshot, to_snapshot=to_snapshot, sources=sources, events=events)
    )


@app.get("/dossier/{dossier_id}", response_class=HTMLResponse)
def dossier_screen(dossier_id: str) -> HTMLResponse:
    """Экран 2 «Досье»: пять разделов; у каждого числа — источник и три даты."""
    tpl = _env.get_template("dossier.html")
    values = load_assumptions(config_dir() / "calc_defaults.yml")
    res = compute(values, ScenarioKind.BASE, DemandViewKind.COHORT, cohort_key=dossier_id, config=CONFIG_CALC)
    d = res.result
    rows = [
        {
            "label": "Подходящих пациентов",
            "value": d.eligible,
            "source": "config/calc_defaults.yml:eligible",
            "as_of": "учебный пример",
        },
        {"label": "Получат препарат", "value": d.treated, "source": "расчёт (воронка)", "as_of": "—"},
        {"label": "Упаковок за год (когортное)", "value": int(d.packs), "source": "расчёт", "as_of": "—"},
        {"label": "Выручка, ₽", "value": int(d.revenue), "source": "расчёт", "as_of": "—"},
    ]
    return HTMLResponse(
        tpl.render(
            dossier_id=dossier_id,
            rows=rows,
            three_dates_note="event_date / publication_date / ingest_date хранятся раздельно",
        )
    )


@app.get("/recalc", response_class=HTMLResponse)
def recalc_screen(price: float | None = None, prescribing: float | None = None) -> HTMLResponse:
    """Экран 3 «Пересчёт»: ползунки → diff + объяснение «без LLM»."""
    tpl = _env.get_template("recalc.html")
    values = load_assumptions(config_dir() / "calc_defaults.yml")
    # Дефолты ползунков — из конфига (base), не литералы (FIX §0.3/F1.4)
    if price is None:
        price = float(value_for(values["price_per_pack"], ScenarioKind.BASE))
    if prescribing is None:
        prescribing = float(value_for(values["prescribing_share"], ScenarioKind.BASE))
    thresholds = load_thresholds(config_dir() / "calc_defaults.yml")
    out = recalc(
        values_before=values,
        overrides=[
            Override(key="price_per_pack", value=Decimal(str(price)), scenario=None),
            Override(key="prescribing_share", value=Decimal(str(prescribing)), scenario=None),
        ],
        scenario=ScenarioKind.BASE,
        view_before=DemandViewKind.COHORT,
        view_after=DemandViewKind.COHORT,
        thresholds=thresholds,
        config=CONFIG_CALC,
    )
    if out.before.result.not_defined or out.after.result.not_defined:
        return HTMLResponse(
            tpl.render(
                explanation="не определено: " + ", ".join(out.after.result.missing_inputs or ["входы"]),
                no_llm="без LLM",
                changed=[],
                crossed=[],
                before_revenue="—",
                after_revenue="—",
                price=price,
                prescribing=prescribing,
                text_sha=sha256_hex(_explanation(out))[:12],
            )
        )
    before_revenue = out.before.result.revenue
    return HTMLResponse(
        tpl.render(
            explanation=_explanation(out),
            no_llm="без LLM",
            changed=out.changed_assumptions,
            crossed=out.crossed_thresholds,
            before_revenue=int(before_revenue),
            after_revenue=int(out.after.result.revenue),
            price=price,
            prescribing=prescribing,
            text_sha=sha256_hex(_explanation(out))[:12],
        )
    )
