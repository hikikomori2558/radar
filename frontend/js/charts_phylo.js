/* Plotly publication charts for the pan-oncological dashboards.
 * Palette discipline: Viridis / Cividis / Okabe-Ito only, white (or graphite)
 * background, thin grid axes, SVG export via Plotly's modebar.
 * GUARD-4: on heatmap plotly_click the row index is ALWAYS extracted as
 *   const rawIdx = ev?.points?.[0]?.pointIndex;
 *   const idx = Array.isArray(rawIdx) ? rawIdx[0] : rawIdx;
 */
import { fmtInt, esc, fmtNum } from './app.js';

const layoutBase = () => {
  const css = getComputedStyle(document.documentElement);
  const dark = document.documentElement.dataset.theme === 'dark';
  return {
    paper_bgcolor: 'rgba(0,0,0,0)', plot_bgcolor: 'rgba(0,0,0,0)',
    font: { family: 'IBM Plex Sans, Inter, sans-serif', size: 11.5,
            color: css.getPropertyValue('--text').trim() },
    xaxis: { gridcolor: css.getPropertyValue('--chart-grid').trim(),
             zerolinecolor: css.getPropertyValue('--chart-grid').trim(),
             linecolor: css.getPropertyValue('--chart-grid').trim() },
    yaxis: { gridcolor: css.getPropertyValue('--chart-grid').trim(),
             zerolinecolor: css.getPropertyValue('--chart-grid').trim(),
             linecolor: css.getPropertyValue('--chart-grid').trim() },
    margin: { l: 52, r: 12, t: 26, b: 38 },
    title: { font: { size: 12.5 } },
    colorway: ['#1D4ED8', '#0F766E', '#B45309', '#B91C1C', '#8C6D31'],
    template: dark ? 'plotly_dark' : 'plotly_white',
  };
};

const STATS_MARGINS = { l: 56, r: 16, t: 32, b: 48 };
const config = { responsive: true, displaylogo: false,
  toImageButtonOptions: { format: 'svg', filename: 'oncocore_figure' } };

function themePlotly(holder, layout, data) {
  if (typeof Plotly === 'undefined') {
    holder.innerHTML = '<div class="empty-state">Plotly недоступен (CDN оффлайн) — графики деградировали</div>';
    return;
  }
  Plotly.newPlot(holder, data, layout, config);
}

/* ==================== ОНКОПРИНТ ==================== */
const ONCOSTATE_CODES = { none: 0, missense: 1, truncating: 2, amp: 3, homdel: 4, fusion: 5, multi: 6 };
const ONCOSTATE_COLORS = [
  [0, 'rgba(0,0,0,0)'], [1, '#0072B2'], [2, '#B91C1C'],
  [3, '#E69F00'], [4, '#1D4ED8'], [5, '#0F766E'], [6, '#4B009E'],
];
const ONCOSTATE_RU = ['нет', 'миссенс', 'усекающая', 'амплификация', 'гомозиг. делеция', 'слияние', 'множественные'];

export function renderOncoPrint(data, holder, onSelectSample) {
  if (!holder) return;
  const genes = data.genes || [];
  const samples = data.samples || [];
  const cells = data.cells || {};
  if (!genes.length || !samples.length) {
    holder.innerHTML = '<div class="empty-state">онкопринт: нет данных — запустите анализ</div>';
    return;
  }
  const z = samples.map((sid) => genes.map((g) => ONCOSTATE_CODES[(cells[sid] || {})[g] || 'none']));
  const custom = samples.map((sid) => genes.map((g) => (cells[sid] || {})[g] || 'none'));
  const metaById = {};
  (data.meta || []).forEach((m) => { metaById[m.sample_id] = m; });
  const hover = samples.map((sid) => genes.map((g) =>
    `${sid} × ${g}: ${ONCOSTATE_RU[ONCOSTATE_CODES[(cells[sid] || {})[g] || 'none']]}` +
    ` · ${metaById[sid]?.cancer_type_ru || ''} · TMB ${metaById[sid]?.tmb ?? '—'}`));
  const layout = layoutBase();
  layout.margin = { l: 130, r: 10, t: 10, b: 96 };
  layout.xaxis = { ...layout.xaxis, tickangle: -60, side: 'bottom' };
  layout.yaxis = { ...layout.yaxis, autorange: 'reversed' };
  const colorScale = ONCOSTATE_COLORS.map(([v, c]) => [v / 6, c]);
  const trace = {
    type: 'heatmap', z, x: genes, y: samples, customdata: hover,
    colorscale: colorScale, zmin: 0, zmax: 6,
    showscale: false, hoverinfo: 'text', text: hover,
  };
  themePlotly(holder, layout, [trace]);
  if (onSelectSample && typeof Plotly !== 'undefined') {
    holder.removeAllListeners?.('plotly_click');
    holder.on('plotly_click', (ev) => {
      // [GUARD-4] heatmaps return pointIndex as [row, col] on some traces
      const rawIdx = ev?.points?.[0]?.pointIndex;
      const idx = Array.isArray(rawIdx) ? rawIdx[0] : rawIdx;
      if (idx != null && samples[idx]) onSelectSample(samples[idx]);
    });
  }
}

/* ==================== ПУТИ TCGA ==================== */
export function renderPathways(data, holder) {
  if (!holder) return;
  const pids = data.pathway_ids || [];
  const ru = data.pathway_ru || {};
  const matrix = data.matrix || [];
  if (!matrix.length) {
    holder.innerHTML = '<div class="empty-state">пути: нет данных — запустите анализ</div>';
    return;
  }
  const cohortPct = data.cohort_pct || {};
  const layout = layoutBase();
  layout.margin = { l: 150, r: 10, t: 10, b: 120 };
  layout.yaxis = { ...layout.yaxis, autorange: 'reversed' };
  const trace = {
    type: 'heatmap', z: matrix.map((row) => pids.map((p) => row[p] || 0)),
    x: matrix.map((r) => r.sample_id), y: pids.map((p) => ru[p] || p),
    colorscale: [[0, 'rgba(0,0,0,0)'], [1, '#0F766E']], zmin: 0, zmax: 1,
    showscale: false,
    hovertemplate: '%{y} · %{x}: %{z} (%{customdata}% когорты)<extra></extra>',
    customdata: matrix.map((row) => pids.map((p) => cohortPct[p] ?? 0)),
  };
  themePlotly(holder, layout, [trace]);
}

/* ==================== МАТРИЦА ТЕРАПИИ ==================== */
export function renderTherapyMatrix(data, holder, onSelectSample) {
  if (!holder) return;
  const classes = data.therapy_classes || [];
  const samples = data.samples || [];
  const cells = data.cells || {};
  if (!samples.length) {
    holder.innerHTML = '<div class="empty-state">терапия: нет вызовов — запустите анализ</div>';
    return;
  }
  const z = samples.map((sid) => classes.map((c) => (cells[sid] || {})[c] || 0));
  const layout = layoutBase();
  layout.margin = { l: 150, r: 10, t: 10, b: 150 };
  layout.xaxis = { ...layout.xaxis, tickangle: -55 };
  layout.yaxis = { ...layout.yaxis, autorange: 'reversed' };
  const trace = {
    type: 'heatmap', z, x: classes, y: samples,
    colorscale: [[0, 'rgba(0,0,0,0)'], [1, '#B45309']], zmin: 0, zmax: 1,
    showscale: false,
    hovertemplate: '%{y} × %{x}: %{z}<extra></extra>',
  };
  themePlotly(holder, layout, [trace]);
  if (onSelectSample && typeof Plotly !== 'undefined') {
    holder.removeAllListeners?.('plotly_click');
    holder.on('plotly_click', (ev) => {
      // [GUARD-4]
      const rawIdx = ev?.points?.[0]?.pointIndex;
      const idx = Array.isArray(rawIdx) ? rawIdx[0] : rawIdx;
      if (idx != null && samples[idx]) onSelectSample(samples[idx]);
    });
  }
}

/* ==================== КО-МУТАЦИИ (log2 OR) ==================== */
export function renderComutation(data, holder) {
  if (!holder) return;
  const genes = data.genes || [];
  const pairs = data.pairs || [];
  if (!genes.length) {
    holder.innerHTML = '<div class="empty-state">ко-мутации: нет данных</div>';
    return;
  }
  const idx = Object.fromEntries(genes.map((g, i) => [g, i]));
  const z = genes.map(() => genes.map(() => null));
  const hover = genes.map(() => genes.map(() => ''));
  pairs.forEach((p) => {
    z[idx[p.gene1]][idx[p.gene2]] = p.log2_or;
    z[idx[p.gene2]][idx[p.gene1]] = p.log2_or;
    const sig = p.q_value < 0.05 ? `значимо (${p.relation === 'neutral' ? 'незначимо' : p.relation === 'co_occurring' ? 'ко-мутация' : 'взаимоисключение'})` : 'незначимо';
    const label = `${p.gene1} × ${p.gene2}\nlog2 OR ${p.log2_or}\np=${p.p_value.toExponential(1)}, q(БХ)=${p.q_value}\n${sig}`;
    hover[idx[p.gene1]][idx[p.gene2]] = label;
    hover[idx[p.gene2]][idx[p.gene1]] = label;
  });
  const layout = layoutBase();
  layout.margin = { l: 90, r: 10, t: 10, b: 90 };
  const trace = {
    type: 'heatmap', z, x: genes, y: genes, text: hover, hoverinfo: 'text',
    colorscale: 'RdBu', zmid: 0, zmin: -5, zmax: 5,
    colorbar: { title: { text: 'log2 OR', side: 'right' }, thickness: 10 },
  };
  themePlotly(holder, layout, [trace]);
  holder.insertAdjacentHTML('beforeend',
    '<p class="muted mono">звёздочки значимости: Фишер + Бенджамини-Хохберг (q < 0.05); синий — взаимоисключение, красный — ко-мутация</p>');
}

/* ==================== PCA ==================== */
export function renderPCA(data, holder) {
  if (!holder) return;
  if (data.error || !data.points) {
    holder.innerHTML = '<div class="empty-state">PCA: недостаточно данных</div>';
    return;
  }
  const okabe = ['#1D4ED8', '#0F766E', '#B45309', '#B91C1C', '#556B2F',
                 '#8C6D31', '#4B009E', '#0072B2', '#E69F00', '#56B4E9',
                 '#009E73', '#F0E442', '#D55E00', '#CC79A7', '#999999'];
  const colors = {};
  let ci = 0;
  const groups = {};
  data.points.forEach((p) => {
    const k = p.cancer_type_ru || '—';
    (groups[k] = groups[k] || []).push(p);
  });
  const traces = Object.entries(groups).map(([k, pts]) => {
    if (!colors[k]) colors[k] = okabe[ci++ % okabe.length];
    return {
      type: 'scatter', mode: 'markers', name: k,
      x: pts.map((p) => p.x), y: pts.map((p) => p.y),
      text: pts.map((p) => p.sample_id),
      marker: { color: colors[k], size: 9, opacity: 0.85, line: { width: 0.6, color: '#fff' } },
      hovertemplate: '%{text}<br>' + esc(k) + ' (%{x}, %{y})<extra></extra>',
    };
  });
  const layout = layoutBase();
  layout.margin = { l: 48, r: 12, t: 10, b: 40 };
  layout.xaxis = { ...layout.xaxis, title: { text: `PC1 (${data.explained?.[0] ?? '—'}%)` } };
  layout.yaxis = { ...layout.yaxis, title: { text: `PC2 (${data.explained?.[1] ?? '—'}%)` } };
  layout.legend = { font: { size: 9.5 }, itemsizing: 'constant' };
  themePlotly(holder, layout, traces);
}

/* ==================== TMB BOXPLOT ==================== */
export function renderTMBBox(tmb, holder) {
  if (!holder) return;
  const boxes = tmb.box_data || [];
  if (!boxes.length) {
    holder.innerHTML = '<div class="empty-state">TMB: нет данных — запустите анализ</div>';
    return;
  }
  const layout = layoutBase();
  layout.margin = { l: 48, r: 12, t: 10, b: 110 };
  layout.xaxis = { ...layout.xaxis, tickangle: -40 };
  layout.yaxis = { ...layout.yaxis, title: { text: 'TMB, мут./Мб' } };
  const shapes = tmb.threshold != null ? [{
    type: 'line', xref: 'paper', x0: 0, x1: 1,
    y0: tmb.threshold, y1: tmb.threshold,
    line: { color: '#B91C1C', width: 1.2, dash: 'dot' },
  }] : [];
  const trace = {
    type: 'box',
    x: boxes.flatMap((b) => boxes.length ? b.tmb_values.map(() => b.cancer_type_ru) : []),
    y: boxes.flatMap((b) => b.tmb_values || []),
    boxpoints: 'all', jitter: 0.35, pointpos: -1.6,
    marker: { size: 5, opacity: 0.7 },
    line: { width: 1.1 },
    fillcolor: 'rgba(29,78,216,0.14)',
    hovertemplate: '%{x}: %{y:.1f} мут./Мб<extra></extra>',
  };
  const meanTrace = {
    type: 'scatter', mode: 'markers',
    x: boxes.map((b) => b.cancer_type_ru),
    y: boxes.map((b) => b.median),
    marker: { symbol: 'line-ew-open', size: 12, color: '#1D4ED8', line: { width: 2 } },
    name: 'медиана', showlegend: false,
    hovertemplate: '%{x}: медиана %{y:.1f}<extra></extra>',
  };
  themePlotly(holder, layout, boxes.length ? [trace, meanTrace] : []);
  if (typeof Plotly !== 'undefined') Plotly.addTraces(holder, [], 0);
  if (shapes.length && typeof Plotly !== 'undefined') {
    Plotly.relayout(holder, { shapes });
  }
}

/* ==================== СТАТ-ГРАФИКИ (вкладка 6) ==================== */
export async function renderStatsCharts(cohort, comutEl, pathEl, pcaEl, gelEl) {
  try {
    const [comutation, pathways, pca, proteome] = await Promise.all([
      fetch('/api/onco/comutation').then((r) => r.json()),
      fetch('/api/onco/pathways').then((r) => r.json()),
      fetch('/api/onco/pca?basis=' + (document.getElementById('pca-basis')?.value || 'drivers')).then((r) => r.json()),
      fetch('/api/stats/proteome').then((r) => r.json()),
    ]);
    renderComutation(comutation, comutEl);
    renderPathwaysBar(pathways, pathEl);
    renderPCA(pca, pcaEl);
    renderGel(proteome, gelEl);
  } catch (e) { /* тихо до анализа */ }
}

export function renderPathwaysBar(pathways, holder) {
  if (!holder) return;
  const pct = pathways.cohort_pct || {};
  const ru = pathways.pathway_ru || {};
  const entries = Object.entries(pct).sort((a, b) => b[1] - a[1]);
  if (!entries.length) {
    holder.innerHTML = '<div class="empty-state">пути: нет данных</div>';
    return;
  }
  const layout = layoutBase();
  layout.margin = { l: 150, r: 20, t: 10, b: 40 };
  layout.yaxis = { ...layout.yaxis, autorange: 'reversed' };
  layout.xaxis = { ...layout.xaxis, title: { text: '% когорты с поражением' } };
  const trace = {
    type: 'bar', orientation: 'h',
    y: entries.map(([p]) => ru[p] || p), x: entries.map(([, v]) => v),
    marker: { color: entries.map(([, v]) => v > 50 ? '#B91C1C' : v > 25 ? '#B45309' : '#0F766E') },
    hovertemplate: '%{y}: %{x:.1f}% когорты<extra></extra>',
  };
  themePlotly(holder, layout, [trace]);
}

export function renderGel(proteome, holder) {
  if (!holder) return;
  const gel = proteome.virtual_2d_gel || [];
  if (!gel.length) {
    holder.innerHTML = '<div class="empty-state">2D-гель: белки не собраны (нужен UniProt-доступ при анализе)</div>';
    return;
  }
  const layout = layoutBase();
  layout.margin = { l: 52, r: 12, t: 10, b: 44 };
  layout.xaxis = { ...layout.xaxis, title: { text: 'pI' }, type: 'linear' };
  layout.yaxis = { ...layout.yaxis, title: { text: 'MW, кДа' } };
  const maxScore = Math.max(1, ...gel.map((p) => p.score || 0));
  const trace = {
    type: 'scatter', mode: 'markers',
    x: gel.map((p) => p.pi), y: gel.map((p) => p.mw / 1000),
    text: gel.map((p) => `${p.gene} ${p.mutation_label || ''}`),
    marker: {
      size: gel.map((p) => 8 + 10 * ((p.score || 0) / maxScore)),
      color: gel.map((p) => p.score || 0),
      colorscale: 'Viridis', showscale: true,
      colorbar: { title: { text: 'OncoTarget Score', side: 'right' }, thickness: 10 },
      line: { width: 0.5, color: 'rgba(255,255,255,.6)' },
    },
    hovertemplate: '%{text}<br>pI %{x}, %{y} кДа<extra></extra>',
  };
  themePlotly(holder, layout, [trace]);
}

/* ==================== ГИДРОПАТИЯ WT vs MUT ==================== */
export function renderHydroOverlaid(protein, holder) {
  if (!holder) return;
  const wt = Array.isArray(protein.hydrophob) ? protein.hydrophob : [];
  const mut = Array.isArray(protein.mut_hydrophob) ? protein.mut_hydrophob : [];
  if (!wt.length) {
    holder.innerHTML = '<p class="muted">профиль гидропатии не рассчитан</p>';
    return;
  }
  const layout = layoutBase();
  layout.margin = { l: 34, r: 10, t: 8, b: 26 };
  layout.showlegend = true;
  layout.legend = { orientation: 'h', font: { size: 9 } };
  const xvals = wt.map((_, i) => i);
  const traces = [{
    type: 'scatter', mode: 'lines', name: 'WT',
    x: xvals, y: wt,
    line: { color: '#1D4ED8', width: 1.2, dash: 'solid' },
    hoverinfo: 'skip',
  }];
  if (mut.length) {
    traces.push({
      type: 'scatter', mode: 'lines', name: 'Mutant',
      x: mut.map((_, i) => i), y: mut,
      line: { color: '#B91C1C', width: 1.2, dash: 'dash' },
      hoverinfo: 'skip',
    });
  }
  const shapes = [];
  const aaPos = protein.aa_pos;
  if (aaPos) {
    const step = Math.max(1, (protein.length || wt.length) / wt.length);
    const xi = Math.min(wt.length - 1, Math.round((aaPos - 1) / step));
    shapes.push({
      type: 'line', x0: xi, x1: xi, yref: 'paper', y0: 0, y1: 1,
      line: { color: '#B45309', width: 1, dash: 'dot' },
    });
  }
  layout.shapes = shapes;
  themePlotly(holder, layout, traces);
}
