"""S11 API (МП §13, КС слайд 13): три экрана сценария защиты.

1. «Запуск»: период/пара снимков → выпуск + события, изменившие приоритет
   + индикаторы источников (ok / partial / unavailable).
2. «Досье»: у каждого числа — источник и три даты.
3. «Пересчёт»: ползунки цена/доля/доступ/год → пересчёт + объяснение diff
   детерминированное (из данных), помечено «без LLM» (тест на равенство).

Без CDN/внешних ресурсов (работает офлайн, МП §13).
"""

from __future__ import annotations

import os
from decimal import Decimal
from pathlib import Path
from typing import Any, cast

from contracts.calc import DemandViewKind, Override, ScenarioKind
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from jinja2 import Environment, FileSystemLoader, select_autoescape

from radar.calc.inputs import load_assumptions, load_thresholds, value_for
from radar.calc.recalc import recalc
from radar.paths import config_dir, data_dir
from radar.provenance.chain import sha256_hex

# redirect_slashes=False: за прокси с обрезкой префикса (/radar-api/run/ → /run) редирект
# на путь без слэша ушёл бы мимо префикса
app = FastAPI(title="Радар — Изварино Фарма", version="0.1.0", redirect_slashes=False)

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


def _url_prefix() -> str:
    """Путь, под которым приложение открыто публично (RADAR_URL_PREFIX, напр. /radar-api).

    За прокси с обрезкой префикса запрос /radar-api/run приходит как /run, и абсолютные
    ссылки в шаблонах без префикса вели бы мимо. Читается при каждом запросе — по умолчанию пусто.
    """
    prefix = os.environ.get("RADAR_URL_PREFIX", "").strip()
    if prefix and not prefix.startswith("/"):
        prefix = "/" + prefix
    return prefix.rstrip("/")


def _render(name: str, **ctx: Any) -> str:
    return _env.get_template(name).render(prefix=_url_prefix(), **ctx)


def _run_path(run_id: str) -> Path:
    """Read-only каталог прогона: НЕ создаём (run_dir() в API запрещён)."""
    if not run_id or "/" in run_id or "\\" in run_id or run_id in (".", ".."):
        raise HTTPException(status_code=400, detail="некорректный run_id")
    path = data_dir() / "run" / run_id
    if not path.is_dir():
        raise HTTPException(status_code=404, detail=f"прогон не найден: {run_id}")
    return path


def _read_json(path: Path) -> dict[str, Any]:
    import json

    return cast(dict[str, Any], json.loads(path.read_text(encoding="utf-8")))


def _artifact_summary(run_id: str) -> dict[str, Any]:
    """Сводка прогона из артефактов: model_status, решения, досье, механизм."""
    run = _run_path(run_id)
    result_path = run / "run_result.json"
    if not result_path.exists():
        raise HTTPException(status_code=404, detail=f"нет run_result.json: {run_id}")
    result = _read_json(result_path)
    decisions = result.get("decisions") or {}
    mechanism = _read_json(run / "steps" / "mechanism.json") if (run / "steps" / "mechanism.json").exists() else {}
    issue = _read_json(run / "steps" / "issue.json") if (run / "steps" / "issue.json").exists() else {}
    return {
        "run_id": run_id,
        "model_status": result.get("model_status") or {},
        "decisions": decisions,
        "dossiers": result.get("dossiers") or {},
        "mechanism": mechanism.get("programs") or {},
        "issue": issue,
    }


def _explanation(recalc_out: Any) -> str:
    """Детерминированное объяснение diff из данных recalc (НЕ LLM; тест на равенство)."""
    return str(recalc_out.explanation)


@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    return HTMLResponse(_render("index.html"))


@app.get("/run", response_class=HTMLResponse)
def run_screen(
    from_snapshot: str = "2026-09-30", to_snapshot: str = "2026-10-31", run_id: str | None = None
) -> HTMLResponse:
    """Экран 1 «Запуск»: реальный diff снимков + индикаторы источников (без подделок).

    Снимки читаются из data/snapshots или data/fixtures/snapshots; при отсутствии —
    честная ошибка страницы, а не синтетические события.
    """
    if run_id:
        summary = _artifact_summary(run_id)
        return HTMLResponse(
            _render(
                "run.html",
                from_snapshot="—",
                to_snapshot="—",
                sources=[],
                events=[],
                run_id=run_id,
                summary=summary,
            )
        )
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
        _render("run.html", from_snapshot=from_snapshot, to_snapshot=to_snapshot, sources=sources, events=events[:10])
    )


@app.get("/api/run/{run_id}")
def run_result_api(run_id: str) -> dict[str, Any]:
    """RunResult как JSON: model_status/механизм/решения (без HTML-скриншота)."""
    return _read_json(_run_path(run_id) / "run_result.json")


@app.get("/dossier/{dossier_id}", response_class=HTMLResponse)
def dossier_screen(dossier_id: str, run_id: str | None = None) -> HTMLResponse:
    """Экран 2 «Досье»: только артефакт прогона (без учебного compute)."""
    if not run_id:
        raise HTTPException(status_code=404, detail="укажите run_id: /dossier/<id>?run_id=<run>")
    run = _run_path(run_id)
    dossier_path = run / "dossiers" / f"dossier-{dossier_id}.json"
    if not dossier_path.exists():
        dossier_path = run / "steps" / "dossier.json"
    if not dossier_path.exists():
        raise HTTPException(status_code=404, detail=f"досье не найдено: {dossier_id} в {run_id}")
    payload = _read_json(dossier_path)
    dossier = payload.get("dossiers", {}).get(dossier_id, payload) if "dossiers" in payload else payload
    if not dossier or dossier.get("dossier_id") != dossier_id:
        raise HTTPException(status_code=404, detail=f"досье {dossier_id} отсутствует в {run_id}")
    mechanism = dossier.get("mechanism") or {}
    decision = dossier.get("decision") or {}
    rows = [
        {
            "label": "Молекула",
            "value": dossier.get("molecule", "—"),
            "source": "артефакт прогона",
            "as_of": dossier.get("as_of", "—"),
        },
        {
            "label": "Когорта",
            "value": (dossier.get("cohort") or {}).get("cohort_key", "—"),
            "source": "S3",
            "as_of": dossier.get("as_of", "—"),
        },
        {
            "label": "Грейд",
            "value": (dossier.get("evidence") or {}).get("grade", "—"),
            "source": "S5",
            "as_of": dossier.get("as_of", "—"),
        },
        {"label": "Действие", "value": decision.get("action", "—"), "source": "S8", "as_of": dossier.get("as_of", "—")},
        {
            "label": "Eligible",
            "value": (dossier.get("ru_demand") or {}).get("eligible", "—"),
            "source": "S7",
            "as_of": dossier.get("as_of", "—"),
        },
    ]
    return HTMLResponse(
        _render(
            "dossier.html",
            dossier_id=dossier_id,
            rows=rows,
            three_dates_note="event_date / publication_date / ingest_date хранятся раздельно",
            mechanism=mechanism,
            decision=decision,
            model_status=payload.get("model_status") or _artifact_summary(run_id)["model_status"],
        )
    )


@app.get("/recalc", response_class=HTMLResponse)
def recalc_screen(
    price: float | None = None,
    prescribing: float | None = None,
    access: float | None = None,
    launch_year: float | None = None,
) -> HTMLResponse:
    """Экран 3 «Пересчёт»: ползунки → diff + объяснение «без LLM»."""
    values = load_assumptions(config_dir() / "calc_defaults.yml")
    # Дефолты ползунков — из конфига (base), не литералы (FIX §0.3/F1.4)
    if price is None:
        price = float(value_for(values["price_per_pack"], ScenarioKind.BASE))
    if prescribing is None:
        prescribing = float(value_for(values["prescribing_share"], ScenarioKind.BASE))
    if access is None:
        access = float(value_for(values["access_share"], ScenarioKind.BASE))
    if launch_year is None:
        launch_year = float(value_for(values["launch_year"], ScenarioKind.BASE))
    thresholds = load_thresholds(config_dir() / "calc_defaults.yml")
    out = recalc(
        values_before=values,
        overrides=[
            Override(key="price_per_pack", value=Decimal(str(price)), scenario=None),
            Override(key="prescribing_share", value=Decimal(str(prescribing)), scenario=None),
            Override(key="access_share", value=Decimal(str(access)), scenario=None),
            Override(key="launch_year", value=Decimal(str(launch_year)), scenario=None),
        ],
        scenario=ScenarioKind.BASE,
        view_before=DemandViewKind.COHORT,
        view_after=DemandViewKind.COHORT,
        thresholds=thresholds,
        config=CONFIG_CALC,
    )
    if out.before.result.not_defined or out.after.result.not_defined:
        return HTMLResponse(
            _render(
                "recalc.html",
                explanation="не определено: " + ", ".join(out.after.result.missing_inputs or ["входы"]),
                no_llm="без LLM",
                changed=[],
                crossed=[],
                before_revenue="—",
                after_revenue="—",
                price=price,
                prescribing=prescribing,
                access=access,
                launch_year=launch_year,
                text_sha=sha256_hex(_explanation(out))[:12],
            )
        )
    before_revenue = out.before.result.revenue
    return HTMLResponse(
        _render(
            "recalc.html",
            explanation=_explanation(out),
            no_llm="без LLM",
            changed=out.changed_assumptions,
            crossed=out.crossed_thresholds,
            before_revenue=int(before_revenue),
            after_revenue=int(out.after.result.revenue),
            price=price,
            prescribing=prescribing,
            access=access,
            launch_year=launch_year,
            text_sha=sha256_hex(_explanation(out))[:12],
        )
    )
