/* Калькулятор рынка РФ: редактируемые допущения + мгновенный пересчёт +
 * Plotly графики + продуктовая гипотеза + Excel экспорт.
 */
import { api, esc, fmtNum, toast } from './app.js';

let currentDossier = null;
let recalcTimer = null;

export async function initMarket(moleculeId) {
  try {
    currentDossier = await api.get(`/api/radar/dossier/${moleculeId}`);
    renderAssumptions(currentDossier.block4_market.assumptions || {},
                      currentDossier.block4_market.assumptions_meta || {});
    recalculate(moleculeId);
  } catch (e) { toast(`Калькулятор: ${e.message}`, 'error'); }
}

function renderAssumptions(a, meta) {
  const el = document.getElementById('market-assumptions');
  if (!el) return;
  const fields = [
    ['rf_incidence_year', 'Заболеваемость РФ (год)', 'int'],
    ['metastatic_or_target_stage_pct', 'Доля стадии (%)', 'float'],
    ['line_pct', 'Доля линии (%)', 'float'],
    ['biomarker_prevalence_pct', 'Доля биомаркера (%)', 'float'],
    ['eligible_patients_year', 'Когорта (в год)', 'int'],
    ['access_rate', 'Доступ к терапии (0–1)', 'float'],
    ['prescription_share', 'Доля назначений (0–1)', 'float'],
    ['treatment_duration_months', 'Длительность (мес.)', 'float'],
    ['packs_per_month', 'Упаковок/мес.', 'float'],
    ['net_price_rub', 'Цена упаковки (₽)', 'int'],
    ['launch_year', 'Год запуска', 'int'],
    ['company_investment_rub_mln', 'Инвестиции (млн ₽)', 'float'],
  ];
  el.innerHTML = fields.map(([key, label, type]) => {
    const val = a[key] != null ? a[key] : '';
    const m = meta[key] || {};
    const tag = m.is_assumption === false
      ? `<span class="chip ok" title="${esc(m.source || '')} ${esc(m.source_date || '')}">Факт</span>`
      : `<span class="chip" title="допущение на защите">Допущение</span>`;
    return `<div class="panel-row" style="margin:4px 0">
      <span class="muted" style="width:190px">${esc(label)}</span> ${tag}
      <input class="input mono" data-key="${key}" data-type="${type}" value="${val}" style="width:110px">
    </div>`;
  }).join('');
  el.querySelectorAll('input[data-key]').forEach((inp) =>
    inp.addEventListener('change', () => triggerRecalc()));
}

function readAssumptions() {
  const a = {};
  document.querySelectorAll('#market-assumptions input[data-key]').forEach((inp) => {
    const key = inp.dataset.key;
    let v = inp.value.trim();
    if (inp.dataset.type === 'int') v = parseInt(v) || 0;
    else if (inp.dataset.type === 'float') v = parseFloat(v) || 0;
    a[key] = v;
  });
  return a;
}

function triggerRecalc() {
  clearTimeout(recalcTimer);
  recalcTimer = setTimeout(() => recalculate(currentDossier?.molecule_id), 400);
}

async function recalculate(moleculeId) {
  if (!moleculeId) return;
  const assumptions = readAssumptions();
  try {
    const result = await api.post('/api/radar/market/recalculate', {
      molecule_id: moleculeId, ...assumptions,
      modality: currentDossier?.block2_regimen_ru?.modality || 'small_molecule',
    });
    renderKPI(result);
    renderChangeNote(result);
    renderMonthlyChart(result);
    renderScenarioChart(result);
  } catch (e) { toast(`Пересчёт: ${e.message}`, 'error'); }
}

function renderKPI(result) {
  const el = document.getElementById('ribbon-market-kpi');
  if (!el) return;
  const t = result.base_totals || {};
  const rev_mln = (t.revenue_rub_year / 1e6).toFixed(1);
  el.innerHTML = [
    `Пациентов <b>${t.new_patients_year || '—'}</b>`,
    `Упаковок <b>${t.packs_year || '—'}</b>`,
    `Выручка <b>${rev_mln} млн ₽</b>`,
    `Пик активных <b>${t.active_peak || '—'}</b>`,
    `Действие: <b>${result.recommended_action_ru || '—'}</b>`,
  ].map((s) => `<span class="chip">${s}</span>`).join(' ');
}

function renderChangeNote(result) {
  const el = document.getElementById('market-change-note');
  if (!el) return;
  if (result.decision_change_explanation) {
    el.textContent = result.decision_change_explanation;
    el.hidden = false;
  } else {
    el.hidden = true;
  }
}

function renderMonthlyChart(result) {
  const el = document.getElementById('chart-monthly');
  if (!el || typeof Plotly === 'undefined') return;
  const sc = result.scenarios?.base;
  if (!sc) return;
  const months = Array.from({ length: 12 }, (_, i) => i + 1);
  Plotly.newPlot(el, [
    { type: 'bar', name: 'Новые', x: months, y: sc.new_patients,
      marker: { color: '#1D4ED8' } },
    { type: 'bar', name: 'Продолжающие', x: months, y: sc.continuing_patients,
      marker: { color: '#0F766E' } },
    { type: 'scatter', mode: 'lines', name: 'Выручка, млн ₽', x: months,
      y: sc.revenue_rub.map((v) => +(v / 1e6).toFixed(1)), yaxis: 'y2',
      line: { color: '#B45309', width: 2 } },
  ], {
    ...layoutBase(),
    barmode: 'stacked',
    yaxis: { title: 'Пациенты', gridcolor: '#CBD5E1' },
    yaxis2: { title: 'Выручка, млн ₽', overlaying: 'y', side: 'right' },
    margin: { l: 56, r: 60, t: 10, b: 40 },
    legend: { font: { size: 10 } },
  }, { responsive: true, displaylogo: false });
}

function renderScenarioChart(result) {
  const el = document.getElementById('chart-scenarios');
  if (!el || typeof Plotly === 'undefined') return;
  const sc = result.scenarios;
  if (!sc) return;
  const names = ['Низкий', 'База', 'Высокий'];
  const keys = ['low', 'base', 'high'];
  const colors = ['#B91C1C', '#1D4ED8', '#0F766E'];
  Plotly.newPlot(el, [
    { type: 'bar', name: 'Выручка, млн ₽',
      x: names, y: keys.map((k) => +((sc[k]?.totals?.revenue_rub_year || 0) / 1e6).toFixed(1)),
      marker: { color: colors } },
    { type: 'bar', name: 'Упаковки', x: names,
      y: keys.map((k) => sc[k]?.totals?.packs_year || 0),
      marker: { color: '#CBD5E1' }, yaxis: 'y2' },
  ], {
    ...layoutBase(),
    barmode: 'group',
    yaxis: { title: 'Выручка, млн ₽' },
    yaxis2: { title: 'Упаковки', overlaying: 'y', side: 'right' },
    margin: { l: 56, r: 60, t: 10, b: 32 },
  }, { responsive: true, displaylogo: false });
}

function layoutBase() {
  const css = getComputedStyle(document.documentElement);
  const dark = document.documentElement.dataset.theme === 'dark';
  return {
    paper_bgcolor: 'rgba(0,0,0,0)', plot_bgcolor: 'rgba(0,0,0,0)',
    font: { family: 'IBM Plex Sans', size: 11, color: css.getPropertyValue('--text').trim() },
    template: dark ? 'plotly_dark' : 'plotly_white',
    margin: { l: 56, r: 12, t: 10, b: 38 },
  };
}
