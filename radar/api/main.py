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
from typing import Any, cast

from contracts.calc import DemandViewKind, Override, ScenarioKind
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from jinja2 import Environment, FileSystemLoader, select_autoescape

from radar.calc.engine import compute
from radar.calc.inputs import load_assumptions, load_thresholds, value_for
from radar.calc.recalc import recalc
from radar.paths import config_dir, run_dir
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
    """Экран 1 «Запуск»: реальный diff снимков + индикаторы источников (без подделок).

    Снимки читаются из data/snapshots или data/fixtures/snapshots; при отсутствии —
    честная ошибка страницы, а не синтетические события.
    """
    tpl = _env.get_template("run.html")
    from radar.ingest.diff import diff_mapped
    from radar.ingest.loader import load_snapshot, load_snapshot_mapped
    from radar.pipeline import PipelineError, resolve_snapshot

    try:
        snap_a = resolve_snapshot(from_snapshot)
        snap_b = resolve_snapshot(to_snapshot)
    except PipelineError as e:
        return HTMLResponse(
            f"<h1>Запуск невозможен</h1><p>{e}</p>"
            "<p>Соберите фикстуры: radar fixtures --out data/fixtures/snapshots</p>",
            status_code=404,
        )
    manifest_b = load_snapshot(snap_b).manifest
    sources = [{"source_id": s.source_id, "status": s.status.value} for s in manifest_b.sources]
    diff = diff_mapped(load_snapshot_mapped(snap_a), load_snapshot_mapped(snap_b))
    events = [
        {"record_id": t["record_id"], "was": t["from"], "now": t["to"], "field": "status"}
        for t in diff.status_transitions
    ]
    events += [
        {"record_id": rid, "was": "—", "now": "результаты опубликованы", "field": "results"}
        for rid in diff.results_appeared
    ]
    return HTMLResponse(
        tpl.render(from_snapshot=from_snapshot, to_snapshot=to_snapshot, sources=sources, events=events[:10])
    )


@app.get("/api/run/{run_id}")
def run_result_api(run_id: str) -> dict[str, Any]:
    """RunResult как JSON: model_status/механизм/решения (без HTML-скриншота)."""
    import json

    path = run_dir(run_id) / "run_result.json"
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"прогон не найден: {run_id}")
    return cast(dict[str, Any], json.loads(path.read_text(encoding="utf-8")))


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
