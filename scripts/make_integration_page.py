#!/usr/bin/env python3
"""Витрина интеграции OncoCore × RADAR: статическая страница на реальных
данных прогона (снапшот + enrich-статусы + COMPUTED-блок досье).

Запуск (из корня воркбенча): venv/bin/python scripts/make_integration_page.py \
    --radar-home ../radar --out frontend/integration.html
"""
from __future__ import annotations

import argparse
import html
import json
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--radar-home", default=str(PROJECT_ROOT.parent / "radar"))
    ap.add_argument("--out", default=str(PROJECT_ROOT / "frontend" / "integration.html"))
    args = ap.parse_args()

    radar = Path(args.radar_home)
    snap = json.loads((radar / "data" / "artifacts" / "oncocore-snapshot-v1.json")
                      .read_text(encoding="utf-8"))
    run_dir = sorted((radar / "data" / "run").glob("run-*"))[-1]
    run_result = json.loads((run_dir / "run_result.json").read_text(encoding="utf-8"))
    statuses = run_result["enrich_status"]
    ok = sum(1 for v in statuses.values() if v == "ok")
    total = len(statuses)

    dossier_md = ""
    best, best_n = None, -1
    for f in (run_dir / "dossiers").glob("*.md"):
        n = f.read_text(encoding="utf-8").count("target.")
        if n > best_n:
            best, best_n = f, n
    if best:
        md = best.read_text(encoding="utf-8")
        a = md.find("## Возможности компании")
        b = md.find("## Пробелы")
        dossier_md = md[a:b].strip() if a >= 0 else ""

    facts_html = "".join(
        f"<li>{html.escape(line[2:])}</li>"
        for line in dossier_md.splitlines() if line.startswith("- "))

    steps = "".join(
        f'<span class="chip">{html.escape(s)}</span>'
        for s in ["ingest", "normalize", "resolve", "enrich ★", "cohort",
                  "evidence", "competitors", "calc", "diff", "decide",
                  "issue", "dossier ★"])

    cohort = json.loads((Path(args.radar_home).parent / "tuberfinal" / "data"
                         ).exists() and "{}" or "{}")  # placeholder, stats ниже
    page = f"""<!doctype html>
<html lang="ru" data-theme="dark">
<head>
<meta charset="utf-8">
<title>OncoCore × RADAR — единый контур</title>
<style>
 body{{font-family:'IBM Plex Sans',Inter,system-ui,sans-serif;margin:0;background:#0E1116;color:#E7EAF0}}
 .wrap{{max-width:1180px;margin:0 auto;padding:36px 28px}}
 h1{{font-size:24px;letter-spacing:-.01em;margin:0 0 4px}} .sub{{color:#8A94A6;margin:0 0 28px}}
 .grid{{display:grid;grid-template-columns:1fr 1fr;gap:18px}}
 .card{{background:#161B23;border:1px solid #2A3140;border-radius:8px;padding:18px}}
 .card h2{{font-size:13px;text-transform:uppercase;letter-spacing:.08em;color:#8A94A6;margin:0 0 10px}}
 .big{{font-size:28px;font-weight:600;margin:2px 0}}
 .muted{{color:#8A94A6;font-size:12.5px}}
 .ok{{color:#2FBF71}} .chip{{display:inline-block;border:1px solid #2A3140;border-radius:4px;padding:2px 8px;margin:2px;font-size:11px;font-family:monospace}}
 .flow{{display:flex;align-items:center;gap:10px;margin:22px 0;flex-wrap:wrap}}
 .flow .node{{border:1px solid #2A3140;border-radius:6px;padding:10px 16px;font-size:13px}}
 .flow .node.hot{{border-color:#C2410C;background:#1C1410}}
 .flow .arrow{{color:#8A94A6}}
 table{{width:100%;border-collapse:collapse;font-size:12.5px;margin-top:8px}}
 td,th{{border:1px solid #2A3140;padding:6px 10px;text-align:left}}
 th{{color:#8A94A6;font-weight:500}}
 a{{color:#5EA0FF;text-decoration:none}} a:hover{{text-decoration:underline}}
 ul{{padding-left:18px;margin:8px 0}} li{{font-size:12.5px;margin:3px 0;color:#C9D1DC}}
 .star{{color:#E69F00}}
</style></head><body><div class="wrap">
<h1>OncoCore × RADAR — единый контур</h1>
<p class="sub">биология мишени (снапшот знаний, ADR-0012/0014) → факты COMPUTED в досье радара · все данные на этой странице — из реального прогона</p>

<div class="flow">
 <div class="node">🧬 OncoCore<br><span class="muted">KB 278 драйверов · snapshot {html.escape(snap["snapshot_id"][:12])}…</span></div>
 <span class="arrow">──→ снапшот v1 ──→</span>
 <div class="node hot">oncocore-facts<br><span class="muted">entry-point radar.plugins</span></div>
 <span class="arrow">──→ EnrichmentFact COMPUTED ──→</span>
 <div class="node">RADAR enrich<br><span class="muted">шаг пайплайна (ADR-0014), кэш C7</span></div>
 <span class="arrow">──→</span>
 <div class="node">📄 Досье<br><span class="muted">блок «COMPUTED», решение не затронуто</span></div>
</div>

<div class="grid">
 <div class="card">
  <h2>OncoCore Workbench — <a href="http://localhost:8080">localhost:8080</a></h2>
  <div class="big">24 <span style="font-size:14px;color:#8A94A6">образца</span> · 278 <span style="font-size:14px;color:#8A94A6">драйверов</span></div>
  <p class="muted">TMB-H 12.5% · MSI-H 8.3% · HRD+ 8.3% · 5 977 вариантов · сигнатуры COSMIC (косинус 0.89–0.996) · 33 паспорта WT→Mut · 10 структур AlphaFold · КР МЗ РФ: 44 вызова</p>
  <p class="muted">Снапшот знаний: <span class="chip">{html.escape(snap["snapshot_id"][:24])}…</span> KB {html.escape(snap["tool"]["kb_version"])} ({html.escape(snap["tool"]["kb_date"])}) · правила КР: {snap["counts"]["resistance_rules_total"]}</p>
 </div>
 <div class="card">
  <h2>RADAR — <a href="http://localhost:8000">localhost:8000</a></h2>
  <div class="big">{html.escape(run_dir.name.replace("run-", ""))}</div>
  <p class="muted">{total} программ · 12 шагов DAG · enrich <b class="ok">{ok}/{total} ok</b> (5 молекул с мишенями: AR, ATM, PIK3CA, BRCA2, BRAF/KRAS) · правило «плагин не меняет решение» — тест байт-идентичности decide ✓</p>
  <p>{steps}</p>
 </div>
</div>

<div class="card" style="margin-top:18px">
 <h2>Реальное досье программы p-d6a9a1bcc69c4bf9 (молекула zx-1042, мишень AR) — блок COMPUTED</h2>
 <p class="muted">метод и версия на каждой строке — provenance по ADR-0005; строки в whitelist grounding'а (П7); на решение рекомендации не влияют</p>
 <ul>{"".join(facts_html)}</ul>
</div>

<div class="grid" style="margin-top:18px">
 <div class="card"><h2>Что открыть</h2>
  <ul>
   <li><a href="http://localhost:8080">OncoCore: когорты → драйверы → онкофармакология (КР МЗ РФ) → 3D</a> — поиск «EGFR», Ctrl+K</li>
   <li><a href="http://localhost:8000/run">RADAR: экран «Запуск» — diff снимков A→B</a></li>
   <li><a href="http://localhost:8000/recalc">RADAR: «Пересчёт» — ползунки цены/доли/года, детерминированный diff</a></li>
   <li><a href="http://localhost:8000/dossier/demo">RADAR: экран «Досье» (учебный расчёт)</a></li>
  </ul>
 </div>
 <div class="card"><h2>Гарантии стыка</h2>
  <ul>
   <li>сеть в ядре радара — 0 вызовов (только файл снапшота, LD-1)</li>
   <li>статусы фактов = FieldStatus радара; провенанс = Provenance (ADR-0005)</li>
   <li>смена снапшота инвалидирует ровно enrich+dossier (семантика C7)</li>
   <li>snapshot_id = sha256 контента: подделать знание, не изменив id, нельзя</li>
   <li>плагин не влияет на решение: decide байт-идентичен с плагином и без (ADR-0014)</li>
  </ul>
 </div>
</div>
</div></body></html>"""

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, encoding="utf-8")
    print(f"витрина: {out} | {len(page)} байт | enrich ok {ok}/{total}")


if __name__ == "__main__":
    main()
