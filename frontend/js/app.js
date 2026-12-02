/* OncoCore Workbench — ядро приложения (русский интерфейс).
 * Только относительные URL (localhost / прямой IP / HTTPS-proxy).
 * WebSocket URL вычисляется динамически из location.
 */
import { renderLollipop, renderWTMutDiff, renderSBS96, renderSBSWeights } from './alignment_view.js';
import { renderProtein3D, updateProtein3DStyle, showMolPlaceholder, rethemeProtein3D, renderMolLegend, resizeProtein3DViewer, setMolLoading } from './protein_3d_view.js';
import { initCircos, circosJump, renderLinearBrowser } from './circos_view.js';
import { renderOncoPrint, renderPathways, renderTherapyMatrix, renderComutation, renderPCA, renderStatsCharts, renderTMBBox, renderHydroOverlaid } from './charts_phylo.js';
import { loadRadarIssue } from './radar_view.js';
import { initMarket } from './market_view.js';

/* ============================ API-КЛИЕНТ ============================ */
const AUTH_TOKEN = localStorage.getItem('oncocore_token') || '';

async function req(path, opts = {}) {
  const headers = { ...(opts.headers || {}) };
  if (AUTH_TOKEN) headers['X-OncoCore-Token'] = AUTH_TOKEN;
  if (opts.body) headers['Content-Type'] = 'application/json';
  const resp = await fetch(path, { ...opts, headers });
  if (resp.status === 401) { toast('Нет доступа — задайте токен авторизации', 'error'); throw new Error('401'); }
  if (!resp.ok) {
    let detail = resp.statusText;
    try { detail = (await resp.json()).detail || detail; } catch (e) { /* keep */ }
    throw new Error(detail);
  }
  return resp.json();
}
const api = {
  get: (p) => req(p),
  post: (p, body) => req(p, { method: 'POST', body: JSON.stringify(body || {}) }),
  /* загрузка сырого текста (mmCIF и т.п.) с заголовком авторизации */
  text: async (p) => {
    const headers = AUTH_TOKEN ? { 'X-OncoCore-Token': AUTH_TOKEN } : {};
    const resp = await fetch(p, { headers });
    if (!resp.ok) throw new Error(`${resp.status}`);
    return resp.text();
  },
  download(kind) { window.open(`/api/export/${kind}${AUTH_TOKEN ? `?token=${encodeURIComponent(AUTH_TOKEN)}` : ''}`, '_blank'); },
};

/* ============================ СОСТОЯНИЕ ============================ */
const S = {
  view: 'radar',
  samples: [],
  jobs: [],
  health: null,
  config: null,
  analysis: null,
  drivers: { total: 0, drivers: [] },
  driverFilters: { pathway: '', role: '', q: '' },
  selectedDriver: null,
  selectedSample: null,
  sigScope: 'cohort',
  proteins: { total: 0, proteins: [] },
  proteinSort: 'score',
  scorePreset: 'balanced',
  selectedProtein: null,
  genomeOverview: null,
  browserRange: { chrom: 'chr7', start: 55086724, end: 55086724 + 40000 },
  cancerColors: {},
  paths: { pathways: null, therapy: null, comutation: null, oncoprint: null },
};

/* Палитра Okabe-Ito для нозологий (стабильное назначение по имени) */
const OKABE = ['#0072B2', '#E69F00', '#009E73', '#D55E00', '#CC79A7',
               '#56B4E9', '#A16207', '#999999', '#8C6D31', '#4B009E'];
function cancerColor(name) {
  if (!name) return '#999999';
  if (!S.cancerColors[name]) {
    S.cancerColors[name] = OKABE[Object.keys(S.cancerColors).length % OKABE.length];
  }
  return S.cancerColors[name];
}

/* ============================ ХЕЛПЕРЫ ============================ */
const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));
const fmtInt = (v) => (v == null ? '—' : Number(v).toLocaleString('ru-RU'));
const fmtNum = (v, d = 2) => (v == null || isNaN(v) ? '—' : Number(v).toFixed(d));
const esc = (s) => String(s ?? '').replace(/[&<>"']/g,
  (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

/* общие хелперы для view-модулей */
export { api, fmtInt, fmtNum, esc, toast, setView };

function toast(msg, kind = 'info', ms = 4200) {
  const el = document.createElement('div');
  el.className = `toast ${kind}`;
  el.textContent = msg;
  $('#toast-stack').appendChild(el);
  setTimeout(() => el.remove(), ms);
}

const JOB_STATUS_RU = {
  queued: 'в очереди', running: 'выполняется', completed: 'выполнено',
  failed: 'ошибка', cancelled: 'отменено', paused: 'пауза',
};
function statusTag(status) {
  return `<span class="tag ${status === 'ok' || status === 'completed' ? 'ok' : status === 'error' || status === 'failed' ? 'err' : status === 'downloading' || status === 'paused' ? 'warn' : ''}">${esc(JOB_STATUS_RU[status] || status)}</span>`;
}

const VC_LABEL_RU = {
  missense: 'миссенс', nonsense: 'нонсенс', frameshift: 'фреймшифт',
  inframe_del: 'инфрейм-делеция', inframe_insertion: 'инфрейм-вставка',
  splice: 'сплайсинг', promoter: 'промоутер', synonymous: 'синоним',
  start_lost: 'потеря старта', somatic: 'соматический', indel: 'индел',
};
const ROLE_LABEL_RU = { oncogene: 'онкоген', tsg: 'супрессор', dual: 'двойная' };
const PATH_LABEL_RU = {
  RTK_RAS: 'RTK/RAS', PI3K_MTOR: 'PI3K/mTOR', P53: 'p53', CELL_CYCLE: 'Цикл',
  WNT: 'WNT', NOTCH: 'Notch', MYC: 'MYC', HIPPO: 'Hippo', TGF_BETA: 'TGF-β',
  NRF2: 'NRF2', DNA_REPAIR: 'Репарация', EPIGENETICS: 'Эпигенетика',
  SPLICING_HEMATO: 'Гемопоэз',
};

/* ============================ WEBSOCKET ============================ */
let ws = null, wsRetryMs = 1000;
function wsURL() {
  const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
  const token = AUTH_TOKEN ? `?token=${encodeURIComponent(AUTH_TOKEN)}` : '';
  return `${proto}//${location.host}/ws/jobs${token}`;
}
function connectWS() {
  try { ws = new WebSocket(wsURL()); } catch (e) { scheduleWSRetry(); return; }
  ws.onopen = () => { wsRetryMs = 1000; ws.send('ping'); };
  ws.onmessage = (ev) => {
    let msg; try { msg = JSON.parse(ev.data); } catch (e) { return; }
    if (msg.type === 'snapshot') { S.jobs = msg.jobs; renderJobs(); refreshDatasetsQuiet(); }
    else if (msg.type === 'job_update') {
      const i = S.jobs.findIndex((j) => j.id === msg.job.id);
      if (i >= 0) S.jobs[i] = msg.job; else S.jobs.unshift(msg.job);
      renderJobs();
      if (['harvest'].includes(msg.job.type) && ['completed'].includes(msg.job.status)) refreshDatasetsQuiet();
      if (msg.job.type === 'analysis' && msg.job.status === 'completed') onAnalysisDone();
    } else if (msg.type === 'log') { appendLog(msg); }
  };
  ws.onclose = () => scheduleWSRetry();
  ws.onerror = () => { try { ws.close(); } catch (e) { /* ignore */ } };
}
function scheduleWSRetry() {
  setTimeout(connectWS, wsRetryMs);
  wsRetryMs = Math.min(wsRetryMs * 1.7, 15000);
}

/* ============================ ТЕЛЕМЕТРИЯ VM ============================ */
async function pollHealth() {
  try {
    S.health = await api.get('/api/system/health');
    const h = S.health;
    $('#res-cpu').textContent = `CPU ${h.cpu_pct}%`;
    $('#res-cpu').className = 'res' + (h.cpu_pct > 90 ? ' warn' : '');
    $('#res-ram').textContent = `RAM ${h.ram_pct}%`;
    $('#res-ram').className = 'res' + (h.ram_pct > 90 ? ' warn' : '');
    $('#res-disk').textContent = `Диск ${h.disk_free_gb.toFixed(0)} ГБ своб.`;
    $('#res-disk').className = 'res' + (h.disk_pct > 90 ? ' warn' : '');
  } catch (e) { /* сервер недоступен */ }
}

/* ============================ ОБРАЗЦЫ (КОГОРТА) ============================ */
async function refreshDatasetsQuiet() {
  try {
    const data = await api.get('/api/datasets');
    S.samples = data.samples;
    renderSamples();
    const inc = S.samples.filter((s) => s.included);
    $('#chip-dataset').textContent = inc.length
      ? `${inc.length} образцов · ${new Set(inc.map((s) => s.cancer_type_ru)).size} нозологий`
      : 'нет образцов';
  } catch (e) { /* тихо */ }
}

function renderSamples() {
  const q = ($('#sample-search').value || '').toLowerCase();
  const rows = S.samples.filter((s) =>
    !q || `${s.sample_id} ${s.cancer_type_ru || ''} ${s.cancer_type || ''} ${s.study_id || ''} ${s.icd10 || ''}`.toLowerCase().includes(q));
  $('#sample-count').textContent = `${rows.length} / ${S.samples.length} образцов`;
  $('#samples-tbody').innerHTML = rows.map((s) => `
    <tr data-sid="${esc(s.sample_id)}">
      <td><input type="checkbox" class="inc-check" data-sid="${esc(s.sample_id)}" ${s.included ? 'checked' : ''}></td>
      <td class="mono">${esc(s.sample_id)}</td>
      <td><span class="dot" style="background:${cancerColor(s.cancer_type_ru)}"></span>${esc(s.cancer_type_ru || s.cancer_type || '—')}</td>
      <td class="mono">${esc(s.icd10 || '—')}</td>
      <td>${esc(s.source || '—')}</td>
      <td class="num">${s.tmb != null ? s.tmb.toFixed(1) : '—'}</td>
      <td><span class="tag ${s.msi_status === 'MSI-H/dMMR' ? 'err' : ''}">${esc(s.msi_status || '—')}</span></td>
      <td><span class="tag ${s.hrd_status === 'HRD+' ? 'warn' : ''}">${esc(s.hrd_status || '—')}</span></td>
      <td class="num">${s.n_variants || 0}</td>
      <td class="num">${s.n_drivers || 0}</td>
      <td>${statusTag(s.status)}</td>
      <td><button class="btn btn-sm del-btn" data-sid="${esc(s.sample_id)}" title="удалить образец">×</button></td>
    </tr>`).join('') || '<tr><td colspan="12" class="empty-state">Образцы не загружены — запустите пресет когорты, файл или ручной ввод выше.</td></tr>';

  $$('#samples-tbody tr').forEach((tr) => {
    tr.addEventListener('click', (ev) => {
      if (ev.target.closest('.inc-check') || ev.target.closest('.del-btn')) return;
      const s = S.samples.find((x) => x.sample_id === tr.dataset.sid);
      if (s) {
        S.selectedSample = s.sample_id;
        toast(`${s.sample_id} — ${s.cancer_type_ru} · TMB ${s.tmb ?? '—'} · ${s.msi_status || ''} · ${s.hrd_status || ''}`, 'info', 6000);
      }
    });
  });
  $$('#samples-tbody .inc-check').forEach((cb) => cb.addEventListener('change', async () => {
    await api.post('/api/datasets/toggle', { sample_id: cb.dataset.sid });
    refreshDatasetsQuiet();
  }));
  $$('#samples-tbody .del-btn').forEach((btn) => btn.addEventListener('click', async (ev) => {
    ev.stopPropagation();
    if (!confirm(`Удалить ${btn.dataset.sid} из когорты?`)) return;
    try { await api.post('/api/datasets/delete', { sample_id: btn.dataset.sid }); refreshDatasetsQuiet(); }
    catch (e) { toast(String(e.message), 'error'); }
  }));
}

async function startHarvest(preset) {
  const body = { preset, label: undefined };
  if (preset === 'by_cancer_type') body.cancer_type = $('#harvest-cancer-type').value;
  if (preset === 'custom_study') body.study_id = $('#custom-study').value.trim();
  const ms = parseInt($('#max-samples').value, 10);
  if (ms > 0) body.max_samples = ms;
  try {
    const r = await api.post('/api/datasets/harvest', body);
    toast(`Задача импорта №${r.job_id} запущена`, 'ok');
    openJobbar();
  } catch (e) { toast(`Импорт не запущен: ${e.message}`, 'error'); }
}

async function uploadFile(file) {
  const sid = $('#upload-sample-id').value.trim() ||
    file.name.replace(/\.(vcf(\.gz)?|maf|tsv|txt)$/i, '');
  const fd = new FormData();
  fd.append('file', file);
  fd.append('sample_id', sid);
  fd.append('cancer_type', $('#upload-cancer-type').value || 'OTHER');
  const purity = parseFloat($('#upload-purity').value);
  if (!isNaN(purity)) fd.append('tumor_purity', String(purity));
  try {
    const resp = await fetch('/api/datasets/upload', {
      method: 'POST', body: fd,
      headers: AUTH_TOKEN ? { 'X-OncoCore-Token': AUTH_TOKEN } : {},
    });
    if (!resp.ok) throw new Error(((await resp.json()).detail) || resp.statusText);
    const r = await resp.json();
    toast(`${r.sample_id}: загружено ${r.n_variants} вариантов`, 'ok');
    refreshDatasetsQuiet();
  } catch (e) { toast(`Загрузка файла: ${e.message}`, 'error'); }
}

async function submitManual() {
  const body = {
    sample_id: $('#manual-sample-id').value.trim(),
    cancer_type: $('#manual-cancer-type').value || 'OTHER',
    alterations_text: $('#manual-text').value,
    tumor_purity: parseFloat($('#manual-purity').value) || null,
  };
  if (!body.sample_id) { toast('Укажите Sample ID', 'error'); return; }
  if (!body.alterations_text.trim()) { toast('Введите альтерации (например EGFR p.L858R, ERBB2 amp)', 'error'); return; }
  try {
    const r = await api.post('/api/datasets/manual', body);
    toast(`${r.sample_id}: ${r.n_variants} вариантов, ${r.n_cnv} CNV, ${r.n_fusions} слияний`, 'ok');
    refreshDatasetsQuiet();
  } catch (e) { toast(`Ручной ввод: ${e.message}`, 'error'); }
}

async function startAnalysis() {
  const body = {
    tmb_capture_mb: parseFloat($('#param-capture').value) || 38,
    tmb_high_threshold: parseFloat($('#param-tmb-high').value) || 10,
    min_vaf: parseFloat($('#param-min-vaf').value) || 0.02,
    enrich_uniprot: $('#param-uniprot').checked,
    enrich_alphafold: $('#param-alphafold').checked,
    enrich_civic: $('#param-civic').checked,
  };
  try {
    const r = await api.post('/api/analysis/run', body);
    toast(`Задача анализа №${r.job_id} запущена — прогресс в консоли задач`, 'ok', 6000);
    openJobbar();
  } catch (e) { toast(String(e.message), 'error'); }
}

function onAnalysisDone() {
  toast('Анализ завершён — обновляю дашборды', 'ok', 6000);
  loadDrivers();
  loadProteins();
  loadOnco();
  loadStats();
}

/* ============================ ДРАЙВЕРЫ ============================ */
async function loadDrivers() {
  const f = S.driverFilters;
  const qs = new URLSearchParams({ pathway: f.pathway, role: f.role, q: f.q, limit: 300 });
  try {
    S.drivers = await api.get(`/api/drivers?${qs}`);
    renderDrivers();
  } catch (e) { /* тихо до анализа */ }
}

function cellbarHtml(value, max = 100, cls = '') {
  if (value == null) return '<span class="muted">—</span>';
  const pct = Math.max(0, Math.min(100, value / max * 100));
  return `<span class="cellbar-wrap"><span class="cellbar-num">${Number(value).toFixed(1)}%</span>` +
    `<span class="cellbar"><span class="cellbar-fill ${cls}" style="width:${pct}%"></span></span></span>`;
}

function renderDrivers() {
  const rows = S.drivers.drivers;
  $('#driver-count').textContent = `${fmtInt(rows.length)} драйверов`;
  $('#drivers-tbody').innerHTML = rows.map((r) => `
    <tr data-gene="${esc(r.gene)}" class="${S.selectedDriver === r.gene ? 'selected' : ''}">
      <td class="mono" style="font-weight:600">${esc(r.gene)}</td>
      <td><span class="tag ${r.role === 'oncogene' ? 'acc' : r.role === 'tsg' ? 'err' : ''}">${esc(ROLE_LABEL_RU[r.role] || r.role || '—')}</span></td>
      <td>${esc(PATH_LABEL_RU[r.pathway] || r.pathway || '—')}</td>
      <td class="num">${cellbarHtml(r.prevalence, 100, 'teal')}</td>
      <td class="num">${r.tumor_types_count || '—'}</td>
      <td class="mono">${esc(r.hotspot_aa || '—')}</td>
      <td class="num">${r.shannon_entropy != null ? r.shannon_entropy.toFixed(3) : '—'}</td>
      <td class="num mono${r.dnds_missense != null && r.dnds_missense > 1 ? ' dnds-strong' : ''}">${r.dnds_missense != null ? r.dnds_missense.toFixed(2) : '—'}</td>
      <td class="num">${r.dnds_truncating != null ? r.dnds_truncating.toFixed(2) : '—'}</td>
      <td class="num">${r.driver_score != null ? r.driver_score.toFixed(0) : '—'}</td>
    </tr>`).join('') || '<tr><td colspan="10" class="empty-state">Драйверы не рассчитаны — запустите анализ когорты.</td></tr>';
  $$('#drivers-tbody tr').forEach((tr) => tr.addEventListener('click', () => selectDriver(tr.dataset.gene)));
}

async function selectDriver(gene) {
  S.selectedDriver = gene;
  renderDrivers();
  try {
    const card = await api.get(`/api/drivers/${encodeURIComponent(gene)}`);
    $('#lollipop-title').textContent = `${gene} · ${ROLE_LABEL_RU[card.role] || card.role || ''}` +
      ` · встречаемость ${fmtNum(card.prevalence, 1)}% · ${card.tumor_types_count || 0} локализаций`;
    renderLollipop(card, $('#lollipop-view'));
    renderWTMutDiff(card, $('#wt-mut-diff'));
    $('#btn-open-3d').hidden = !card.protein_id;
    $('#btn-open-3d').dataset.gene = gene;
    if (S.sigScope === 'sample' && !S.selectedSample) S.sigScope = 'cohort';
    loadSignatures();
  } catch (e) { toast(`Карточка драйвера: ${e.message}`, 'error'); }
}

async function loadSignatures() {
  const qs = S.sigScope === 'sample' && S.selectedSample
    ? `?sample_id=${encodeURIComponent(S.selectedSample)}` : '';
  try {
    const sig = await api.get(`/api/signatures${qs}`);
    renderSBS96(sig, $('#sbs-96-view'));
    renderSBSWeights(sig, $('#sbs-weights'));
  } catch (e) { /* тихо */ }
}

/* ============================ БЕЛКИ ============================ */
async function loadProteins() {
  const qs = new URLSearchParams({ sort: S.proteinSort, limit: 400, q: $('#protein-search').value || '' });
  try {
    S.proteins = await api.get(`/api/proteins?${qs}`);
    renderProteins();
  } catch (e) { /* тихо */ }
}

function renderProteins() {
  $('#proteins-tbody').innerHTML = S.proteins.proteins.map((p) => {
    const score = p.target_score;
    const scoreBar = score != null
      ? `<span class="cellbar-wrap"><span class="cellbar-num">${score.toFixed(0)}</span>` +
        `<span class="cellbar"><span class="cellbar-fill" style="width:${Math.max(0, Math.min(100, score))}%"></span></span></span>`
      : '<span class="muted">—</span>';
    return `
    <tr data-id="${p.id}" class="${S.selectedProtein === p.id ? 'selected' : ''}">
      <td class="mono" style="font-weight:600">${esc(p.gene)}</td>
      <td class="mono">${esc(p.mutation_label || '—')}</td>
      <td class="num">${scoreBar}</td>
      <td class="num">${fmtInt(p.length)}</td>
      <td class="num">${p.mw ? (p.mw / 1000).toFixed(1) : '—'}</td>
      <td class="num">${p.pi != null ? p.pi.toFixed(1) : '—'}</td>
    </tr>`;
  }).join('') || '<tr><td colspan="6" class="empty-state">Нет белков — запустите анализ при доступе к UniProt (оффлайн паспорта пропускаются).</td></tr>';
  $$('#proteins-tbody tr').forEach((tr) => tr.addEventListener('click', () => selectProtein(parseInt(tr.dataset.id, 10))));
}

async function selectProtein(id, opts = null) {
  S.selectedProtein = id;
  renderProteins();
  try {
    const p = await api.get(`/api/proteins/${id}`);
    renderPassport(p);
    renderProtein3D(p, opts || undefined);
    renderMolLegend($('#structure-color').value || 'plddt');
  } catch (e) { toast(`Ошибка загрузки белка: ${e.message}`, 'error'); }
}

/* Открыть белок по гену с опциональной подсветкой остатка (кнопка «Открыть в 3D»
 * из карточки КР МЗ РФ / lollipop). */
async function openProteinTarget(gene, opts = null) {
  try {
    const r = await api.get(`/api/proteins?q=${encodeURIComponent(gene)}`);
    const hit = (r.proteins || []).find((x) => x.gene === gene) || (r.proteins || [])[0];
    if (!hit) { toast(`Белок ${gene} не найден в собранной базе`, 'error'); return; }
    setView('proteins');
    await selectProtein(hit.id, opts);
  } catch (e) { toast(`Переход к белку: ${e.message}`, 'error'); }
}

async function applyScorePreset(preset) {
  try {
    const r = await api.post('/api/proteins/rescore', { preset });
    const names = { balanced: 'Сбалансированный', small_molecule: 'Таргетная малая молекула', neoantigen_vaccine: 'Неоантиген-онковакцина' };
    toast(`Переоценено по профилю «${names[preset] || preset}»`, 'ok');
    loadProteins();
    if (S.selectedProtein) selectProtein(S.selectedProtein);
  } catch (e) { toast(`Переоценка: ${e.message}`, 'error'); }
}

/* ---- Паспорт белка: WT vs Mutant (Δ) ---- */
function deltaRow(label, wt, mut, d, digits = 2, suffix = '') {
  const dd = d != null ? (d > 0 ? `+${Number(d).toFixed(digits)}` : Number(d).toFixed(digits)) : '—';
  const cls = d > 0 ? 'delta-pos' : d < 0 ? 'delta-neg' : '';
  return `<tr><td>${esc(label)}</td><td class="num">${fmtNum(wt, digits)}${suffix}</td>` +
    `<td class="num">${fmtNum(mut, digits)}${suffix}</td><td class="num mono ${cls}">${dd}${suffix}</td></tr>`;
}

function renderPassport(p) {
  const scoreParts = p.score_detail || {};
  $('#passport-title').textContent = `${p.gene} ${p.mutation_label || ''} · ${p.target_score ?? '—'} / 100`;
  if (p.isoform_mismatch) {
    $('#passport-title').textContent += ' · ⚠ изоформа';
  }
  const mismatchNote = p.isoform_mismatch
    ? `<div class="ruo-strip" style="margin:8px 0">${esc(p.isoform_note || 'Несоответствие каноничной изоформе')}</div>` : '';
  const bio = `
    <table class="passport-table">
      <tr><th></th><th>WT</th><th>Mutant</th><th>Δ</th></tr>
      ${deltaRow('Молекулярная масса', p.mw, p.mw + (p.delta_mw || 0), p.delta_mw, 1, ' Да')}
      ${deltaRow('Изоэлектрическая точка pI', p.pi, p.pi + (p.delta_pi || 0), p.delta_pi, 2)}
      ${deltaRow('Гидропатия GRAVY', p.gravy, p.gravy + (p.delta_gravy || 0), p.delta_gravy, 3)}
      ${deltaRow('Индекс нестабильности', p.instability,
        p.instability != null && p.delta_instability != null ? p.instability + p.delta_instability : null,
        p.delta_instability, 1)}
      ${deltaRow('Заряд при pH 7,4 (норма)', p.charge_ph74, p.charge_ph74 + (p.delta_charge_ph74 || 0), p.delta_charge_ph74, 2)}
      ${deltaRow('Заряд при pH 6,5 (эффект Варбурга)', p.charge_ph65, p.charge_ph65 + (p.delta_charge_ph65 || 0), p.delta_charge_ph65, 2)}
      <tr><td>Дистанция Грантама</td><td class="num" colspan="3" class="mono">${p.grantham_dist ?? '—'}</td></tr>
      <tr><td>Трансмембранные сегменты</td><td class="num" colspan="3">${p.tm_count ?? '—'}</td></tr>
      <tr><td>Ароматичность</td><td class="num" colspan="3">${fmtNum(p.aromaticity, 3)}</td></tr>
      <tr><td>UniProt</td><td colspan="3" class="mono">${esc(p.uniprot_acc || '—')}</td></tr>
    </table>`;
  const motifs = (p.motifs || []).map((m) =>
    `<span class="motif-tag">${esc(m.name_ru || m.motif || m.key)} ${m.start}–${m.end}</span>`).join('')
    || '<span class="muted">не обнаружены</span>';
  /* 7-факторный OncoTarget Score: тонкие полоски */
  const SCORE_PART_LABELS = {
    recurrence: 'Реккурентность', pan_cancer_breadth: 'Pan-Cancer Breadth',
    positive_selection: 'Положительный отбор (dN/dS)', druggability_motif: 'Другабельный мотив',
    structure_3d: '3D-структура', clinical_evidence: 'Клинические доказательства',
    neoantigen_potential: 'Неоантигенный потенциал',
  };
  const scoreHtml = Object.entries(SCORE_PART_LABELS).map(([k, label]) => {
    const v = scoreParts[k];
    if (v == null) return '';
    return `<div class="score-row"><span class="score-label">${esc(label)}</span>` +
      `<span class="score-track"><span class="score-fill" style="width:${Math.round(v * 100)}%"></span></span>` +
      `<span class="score-num mono">${Math.round(v * 100)}</span></div>`;
  }).join('');
  /* Неоантигены: таблица с подсветкой мутированной буквы */
  const neos = p.neoantigens || [];
  const neoRows = neos.slice(0, 14).map((n) => {
    const off = (n.mut_offset || 1) - 1;
    const pep = String(n.mut_peptide || '');
    const hi = `<span class="mut-letter">${esc(pep[off] || '')}</span>`;
    const shown = off >= 0 && off < pep.length
      ? esc(pep.slice(0, off)) + hi + esc(pep.slice(off + 1))
      : esc(pep);
    return `<tr><td class="mono">${n.length}-мер</td><td class="mono num">${n.start}–${n.end}</td>` +
      `<td class="mono neo-pep">${shown}</td><td class="num">${fmtNum(n.anchor_score, 1)}</td>` +
      `<td class="num">${fmtNum(n.identity_to_wt_pct, 1)}%</td></tr>`;
  }).join('');
  const civic = p.civic && !p.civic.offline && (p.civic.items || []).length
    ? `<div class="panel-row table-tools"><span class="panel-label">CIViC (уровень 3, RUO)</span></div>
       <table class="passport-table">${(p.civic.items || []).slice(0, 6).map((it) =>
        `<tr><td class="mono">${esc(it.variant || '')}</td><td>${esc(it.disease || '')}</td>` +
        `<td>${esc((it.therapies || []).join(', '))}</td><td><span class="tag">${esc(String(it.evidence_level || ''))}</span></td></tr>`).join('')}</table>`
    : '';
  $('#passport-body').innerHTML = `
    ${mismatchNote}
    <div class="panel-row table-tools"><span class="panel-label">Сравнение WT vs Mutant (Δ)</span></div>
    ${bio}
    <div class="panel-row table-tools" style="margin-top:12px"><span class="panel-label">Онко-мотивы</span></div>
    <div>${motifs}</div>
    <div class="panel-row table-tools" style="margin-top:12px"><span class="panel-label">Гидропатия Kyte-Doolittle: WT (сплошная) vs Mutant (акцент)</span></div>
    <div id="passport-hydro" class="chart-holder" style="height:120px"></div>
    <div class="panel-row table-tools" style="margin-top:12px"><span class="panel-label">Неоантигены (9-мер MHC-I / 15-мер MHC-II)</span></div>
    <table class="passport-table">${neoRows
      ? '<tr><th>Тип</th><th>Позиция</th><th>Пептид</th><th>Якорь</th><th>ID к WT</th></tr>' + neoRows
      : '<tr><td class="muted">неоантигены не рассчитаны</td></tr>'}</table>
    <div class="panel-row table-tools" style="margin-top:12px"><span class="panel-label">OncoTarget Score · 7 факторов</span>
      <span class="flex-spacer"></span><span class="mono" style="font-weight:600">${p.target_score ?? '—'}</span></div>
    ${scoreHtml || '<p class="muted">детали скоринга отсутствуют</p>'}
    ${civic}`;
  /* мини-график гидропатии поверх паспорта */
  import('./charts_phylo.js').then((cp) => cp.renderHydroOverlaid(p, $('#passport-hydro')))
    .catch(() => { /* plotly может быть недоступен оффлайн */ });
}

/* ============================ ОНКОФАРМАКОЛОГИЯ ============================ */
async function loadOnco() {
  try {
    const [onco, pathways, therapy, comutation, pcaDrivers, pcaSbs] = await Promise.all([
      api.get('/api/onco/oncoprint'), api.get('/api/onco/pathways'),
      api.get('/api/onco/therapies'), api.get('/api/onco/comutation'),
      api.get('/api/onco/pca?basis=drivers'), api.get('/api/onco/pca?basis=sbs'),
    ]);
    renderOncoPrint(onco, $('#oncoprint-view'), (sid) => selectOncoSample(sid));
    renderPathways(pathways, $('#pathways-view'));
    renderTherapyMatrix(therapy, $('#therapy-view'), (sid) => selectOncoSample(sid));
    renderComutation(comutation, $('#comutation-view'));
    renderPCA(pcaDrivers, $('#chart-pca'));
    window._pcaCache = { drivers: pcaDrivers, sbs: pcaSbs };
    $('#oncoprint-note').textContent = `${onco.samples?.length || 0} образцов × ${onco.genes?.length || 0} драйверов`;
    $('#therapy-note').textContent = Object.values(therapy.escat_counts || {}).reduce((a, b) => a + b, 0) + ' вызовов';
    const sel = $('#minzdrav-sample');
    sel.innerHTML = '<option value="">— выберите образец —</option>' +
      (onco.samples || []).map((s) => `<option value="${esc(s)}">${esc(s)}</option>`).join('');
  } catch (e) { /* тихо до анализа */ }
}

async function selectOncoSample(sid) {
  S.selectedSample = sid;
  $('#minzdrav-sample').value = sid;
  try {
    const card = await api.get(`/api/onco/minzdrav/${encodeURIComponent(sid)}`);
    renderMinzdravCard(card);
    window._lastMinzdravCard = card;
    $('#mz-copy-btn').hidden = false;
  } catch (e) { toast(`Карточка КР МЗ РФ: ${e.message}`, 'error'); }
}

function escatTag(tier) {
  const cls = String(tier || '').startsWith('I-') ? 'err'
    : tier === 'II' ? 'warn' : '';
  return `<span class="tag ${cls}">${esc(tier || '—')}</span>`;
}

function renderMinzdravCard(card) {
  const bm = card.biomarkers_summary || {};
  const el = $('#minzdrav-card');
  el.classList.remove('muted');
  const sens = (card.sensitivity_matches || []).map((m) => `
    <tr><td class="mono">${esc(m.gene)}</td><td>${esc(m.biomarker || '')}</td>
    <td><span class="muted mono">${esc(String(m.router_tier || ''))}</span></td>
    <td>${esc(m.therapy_class || '')}</td>
    <td class="mono">${esc((m.drugs_ru || []).join(', '))}</td>
    <td>${escatTag(m.escat_tier)}</td>
    <td>${m.protein_id ? `<button class="btn btn-sm btn-open-3d" data-gene="${esc(m.gene)}" data-pos="${m.aa_pos || ''}" data-label="${esc(m.biomarker || '')}">Открыть мутацию в 3D</button>` : ''}</td>
    <td class="muted mono">${esc(m.kr_ref || '')}</td></tr>`).join('');
  const res = (card.resistance_alerts || []).map((m) => `
    <tr><td class="mono">${esc(m.gene)}</td><td>${esc(m.biomarker || '')}</td>
    <td class="mono">${esc(m.compromised_class || '')}</td>
    <td>${esc(m.alternative_note_ru || '')}</td>
    <td>${escatTag(m.escat_tier)}</td>
    <td>${m.protein_id ? `<button class="btn btn-sm btn-open-3d" data-gene="${esc(m.gene)}" data-pos="${m.aa_pos || ''}" data-label="${esc(m.biomarker || '')}">Открыть в 3D</button>` : ''}</td>
    <td class="muted mono">${esc(m.kr_ref || '')}</td></tr>`).join('');
  const civic = (card.civic_fallback_items || []).map((m) => `
    <tr><td class="mono">${esc(m.gene)}</td><td>${esc(m.variant || '')}</td>
    <td>${esc(m.disease || '')}</td><td class="mono">${esc((m.therapies_ru || []).join(', '))}</td>
    <td>${escatTag(m.escat_tier)}</td><td class="muted mono">${esc(String(m.evidence_level || ''))}</td></tr>`).join('');
  el.innerHTML = `
    <div class="ruo-strip">${esc(card.ruo?.disclaimer || '')} <b>ESCAT ${esc(card.highest_escat || '—')}</b>.</div>
    <div class="panel-row table-tools">
      <span class="chip">TMB ${bm.tmb ?? '—'} (${esc(bm.tmb_status || '—')})</span>
      <span class="chip">MSI ${esc(bm.msi_status || '—')}</span>
      <span class="chip">HRD ${esc(bm.hrd_status || '—')}</span>
      <span class="chip">${esc(card.cancer_type_ru || card.cancer_type || '')}</span>
    </div>
    <div class="panel-row table-tools" style="margin-top:10px"><span class="panel-label">Маркеры чувствительности (уровни 1 / 2 / 3)</span></div>
    <div class="mz-grid"><table class="passport-table"><tr><th>Ген</th><th>Биомаркер</th><th>Уровень</th><th>Класс терапии</th><th>Препараты (RU)</th><th>ESCAT</th><th>3D</th><th>Ссылка</th></tr>${sens || '<tr><td colspan="8" class="muted">нет маркеров чувствительности</td></tr>'}</table></div>
    <div class="panel-row table-tools" style="margin-top:10px"><span class="panel-label">Предупреждения резистентности (первичная / приобретённая)</span></div>
    <div class="mz-grid"><table class="passport-table"><tr><th>Ген</th><th>Биомаркер</th><th>Скомпрометирован класс</th><th>Альтернатива</th><th>ESCAT</th><th>3D</th><th>Ссылка</th></tr>${res || '<tr><td colspan="7" class="muted">нет алертов резистентности</td></tr>'}</table></div>
    ${civic ? `<div class="panel-row table-tools" style="margin-top:10px"><span class="panel-label">Фоллбэк CIViC (редкие/прочие маркеры)</span></div>
    <table class="passport-table"><tr><th>Ген</th><th>Вариант</th><th>Заболевание</th><th>Терапии</th><th>ESCAT (эквив.)</th><th>CIViC</th></tr>${civic}</table>` : ''}`;
  $$('#minzdrav-card .btn-open-3d').forEach((b) => b.addEventListener('click', () => {
    const pos = parseInt(b.dataset.pos, 10);
    openProteinTarget(b.dataset.gene, pos ? { highlight: { pos } } : null);
  }));
}

/* ============================ СТАТИСТИКА ============================ */
async function loadStats() {
  try {
    const [cohort, tmb] = await Promise.all([
      api.get('/api/stats/cohort'), api.get('/api/stats/tmb')]);
    renderTMBBox(tmb, $('#chart-tmb'));
    renderCohortSummary(cohort);
    renderStatsCharts(cohort, $('#chart-comutation'), $('#chart-pathways'),
      $('#chart-pca'), $('#chart-gel'));
  } catch (e) { /* тихо до анализа */ }
}

function renderCohortSummary(cohort) {
  const el = $('#cohort-summary');
  if (!cohort || cohort.n_samples == null) { el.innerHTML = '<p class="muted">нет данных — запустите анализ</p>'; return; }
  const dist = cohort.cancer_type_distribution || {};
  const distHtml = Object.entries(dist).sort((a, b) => b[1] - a[1]).slice(0, 10)
    .map(([k, v]) => `<div class="bar-row"><span class="bar-label">${esc(k)}</span>` +
      `<div class="bar-track"><div class="bar-fill" style="width:${Math.round(100 * v / cohort.n_samples)}%"></div></div>` +
      `<span class="bar-value">${v}</span></div>`).join('');
  el.innerHTML = `
    <p><b>${cohort.n_samples}</b> образцов · вариантов <b>${fmtInt(cohort.n_variants)}</b> ·
    драйверов <b>${fmtInt(cohort.n_drivers)}</b> · CNV <b>${fmtInt(cohort.n_cnv)}</b> ·
    слияний <b>${fmtInt(cohort.n_fusions)}</b></p>
    <p>Медианный TMB: <b>${fmtNum(cohort.tmb?.median, 1)}</b> мут./Мб ·
    TMB-H: <b>${fmtNum(cohort.tmb_high_pct, 1)}%</b> · MSI-H: <b>${fmtNum(cohort.msi_high_pct, 1)}%</b> ·
    HRD+: <b>${fmtNum(cohort.hrd_pos_pct, 1)}%</b></p>${distHtml}`;
}

/* ============================ ГЕНОМНАЯ КАРТА ============================ */
async function loadGenomeOverview() {
  try {
    S.genomeOverview = await api.get('/api/genome/overview');
    initCircos($('#circos'), S.genomeOverview, {
      onSelect: (chrom) => {
        const meta = (S.genomeOverview.chroms || []).find((c) => c.name === chrom);
        const len = meta ? meta.length : 100000;
        jumpToRegion(chrom, 1, Math.min(len, 400000));
      },
    });
    jumpToRegion(S.browserRange.chrom, S.browserRange.start, S.browserRange.end);
  } catch (e) { /* тихо */ }
}

async function jumpToRegion(chrom, start, end) {
  S.browserRange = { chrom, start, end };
  $('#browser-range').textContent = `${chrom}: ${fmtInt(start)} – ${fmtInt(end)}`;
  try {
    const region = await api.get(`/api/genome/region?chrom=${encodeURIComponent(chrom)}&start=${start}&end=${end}`);
    const overview = S.genomeOverview || { chroms: [], mutation_density: {}, cnv_amp: {}, cnv_del: {} };
    const meta = (overview.chroms || []).find((c) => c.name === chrom) || { length: 100000 };
    circosJump($('#circos'), { chrom, start, end });
    renderLinearBrowser(region, chrom, start, end, meta.length, {
      onGene: (g) => { setView('drivers'); selectDriver(g); },
      onPan: (c, ns, ne) => jumpToRegion(c, ns, ne),
    });
  } catch (e) { toast(`Регион: ${e.message}`, 'error'); }
}

/* ============================ ЗАДАЧИ (JOB BAR) ============================ */
function renderJobs() {
  const jobs = S.jobs.slice(0, 30);
  const running = jobs.filter((j) => j.status === 'running' || j.status === 'queued').length;
  $('#jobbar-summary').textContent = running ? `${running} активно` : 'ожидание';
  $('#job-cards').innerHTML = jobs.map((j) => `
    <div class="job-card ${j.status}" data-id="${j.id}">
      <div class="job-head">
        <span class="mono">#${j.id}</span>
        <span class="job-label">${esc(j.label || j.type)}</span>
        ${statusTag(j.status)}
        <span class="mono muted">${j.stage || ''}</span>
        <span class="flex-spacer"></span>
        ${j.status === 'running' ? `<button class="btn btn-sm" data-act="pause" data-id="${j.id}">⏸</button>
          <button class="btn btn-sm" data-act="cancel" data-id="${j.id}">✕</button>` : ''}
        ${j.status === 'paused' ? `<button class="btn btn-sm" data-act="resume" data-id="${j.id}">▶</button>` : ''}
        ${['failed', 'cancelled', 'completed'].includes(j.status) ? `<button class="btn btn-sm" data-act="logs" data-id="${j.id}">лог</button>` : ''}
      </div>
      <div class="job-progress"><div class="job-progress-fill" style="width:${(j.progress || 0).toFixed(0)}%"></div></div>
      <div class="mono muted job-msg">${esc(j.message || '')}</div>
    </div>`).join('') || '<div class="console-line muted">— задач нет —</div>';
  $$('#job-cards .btn').forEach((b) => b.addEventListener('click', async (ev) => {
    ev.stopPropagation();
    const id = b.dataset.id;
    const act = b.dataset.act;
    if (act === 'logs') { openJobLogs(parseInt(id, 10)); return; }
    try { await api.post(`/api/jobs/${id}/${act}`); } catch (e) { toast(String(e.message), 'error'); }
  }));
}

async function openJobLogs(jobId) {
  try {
    const job = await api.get(`/api/jobs/${jobId}`);
    const logEl = $('#job-log');
    logEl.innerHTML = (job.logs || []).map((l) =>
      `<div class="console-line ${l.level === 'error' ? 'err' : l.level === 'warn' ? 'warn' : ''}">` +
      `<span class="mono muted">${esc((l.ts || '').slice(11, 19))}</span> ${esc(l.message)}</div>`).join('')
      || '<div class="console-line muted">— журнал пуст —</div>';
    $('#jobbar-body').classList.add('open');
    logEl.scrollTop = logEl.scrollHeight;
  } catch (e) { toast(String(e.message), 'error'); }
}

function appendLog(msg) {
  const logEl = $('#job-log');
  const line = document.createElement('div');
  line.className = `console-line ${msg.level === 'error' ? 'err' : msg.level === 'warn' ? 'warn' : ''}`;
  line.innerHTML = `<span class="mono muted">#${msg.job_id}</span> ${esc(msg.message)}`;
  logEl.appendChild(line);
  while (logEl.children.length > 400) logEl.firstChild.remove();
  logEl.scrollTop = logEl.scrollHeight;
}

function openJobbar() {
  $('#jobbar-body').classList.add('open');
}

/* ============================ НАВИГАЦИЯ / ПАЛИТРА ============================ */
const VIEW_TITLES = {
  radar: 'Радар и выпуск (US/JP/CN)', rd_dossier: 'Досье кандидатов',
  market: 'Калькулятор рынка РФ', registries: 'Реестры и патенты',
  audit: 'Аудит и экспорт', molecular: 'Молекулярный движок',
  datasets: 'Когорты', genome: 'Карта генома', drivers: 'Драйверы',
  proteins: 'Белки и 3D', onco: 'КР МЗ РФ', stats: 'Статистика',
};

function setView(view) {
  S.view = view;
  $$('#nav .nav-item').forEach((b) => b.classList.toggle('active', b.dataset.view === view));
  // RADAR-вкладки и старые oncocore-вкладки — взаимоисключающие группы
  const radarViews = ['radar', 'rd_dossier', 'market', 'registries', 'audit', 'molecular'];
  const isRadarView = radarViews.includes(view);
  $$('#views .view').forEach((v) => {
    const vid = v.id.replace('view-', '');
    if (isRadarView) {
      // скрываем все старые oncocore-вьюхи, показываем только выбранную radar-вьюху
      const oldViews = ['datasets', 'genome', 'drivers', 'proteins', 'onco', 'stats'];
      v.hidden = oldViews.includes(vid) ? true : v.id !== `view-${view}`;
    } else {
      // старая вкладка: показываем её и скрываем все radar-вьюхи
      const radarViewIds = radarViews.map((r) => `view-${r}`);
      v.hidden = radarViewIds.includes(v.id) ? true : v.id !== `view-${view}`;
    }
  });
  $('#crumb-view').textContent = VIEW_TITLES[view] || view;
  if (view === 'genome' && !S.genomeOverview) loadGenomeOverview();
  if (view === 'drivers') { loadDrivers(); loadSignatures(); }
  if (view === 'proteins') loadProteins();
  if (view === 'onco') loadOnco();
  if (view === 'stats') loadStats();
  if (view === 'radar') loadRadarIssue();
  if (view === 'rd_dossier') initRadarDossier();
  if (view === 'market') { initMarket(document.getElementById('market-molecule')?.value || 'mol-saruparib'); }
  if (view === 'audit') loadRadarQuality();
  if (view === 'registries') loadRegistries();
  if (view === 'molecular') {
    // показываем первую старую вкладку (datasets) как суб-выбор
    const sub = localStorage.getItem('molecular_sub') || 'datasets';
    setView(sub);
    S.view = 'molecular';  // возврат в molecular после суб-переключения
    $('#crumb-view').textContent = 'Молекулярный движок';
  }
}

const KEY_ONCOGENES = ['EGFR', 'KRAS', 'BRAF', 'TP53', 'BRCA1', 'BRCA2', 'ERBB2',
  'ALK', 'FLT3', 'ABL1', 'BTK', 'IDH1', 'PIK3CA', 'KIT', 'PDGFRA', 'ESR1', 'NTRK1'];

function paletteCommands() {
  const cmds = [];
  Object.entries(VIEW_TITLES).forEach(([v, t]) =>
    cmds.push({ label: `Перейти: ${t}`, hint: 'раздел', run: () => setView(v) }));
  KEY_ONCOGENES.forEach((g) =>
    cmds.push({ label: `Онкоген: ${g}`, hint: 'драйвер', run: () => { setView('drivers'); selectDriver(g); } }));
  Object.entries(ANALYSIS_PRESETS_RU).forEach(([p, t]) =>
    cmds.push({ label: `Профиль скоринга: ${t}`, hint: 'OncoTarget', run: () => applyScorePreset(p) }));
  cmds.push({ label: 'Сменить тему (светлая/тёмная)', hint: 'интерфейс', run: () => $('#theme-toggle').click() });
  ['xlsx', 'html', 'json'].forEach((k) =>
    cmds.push({ label: `Экспорт: ${k}`, hint: 'выгрузка', run: () => api.download(k) }));
  return cmds;
}
const ANALYSIS_PRESETS_RU = {
  balanced: 'Сбалансированный',
  small_molecule: 'Таргетная малая молекула',
  neoantigen_vaccine: 'Неоантиген-онковакцина',
};

let paletteIdx = 0;
function renderPalette(filter = '') {
  const cmds = paletteCommands().filter((c) =>
    !filter || c.label.toLowerCase().includes(filter.toLowerCase()));
  paletteIdx = 0;
  $('#palette-list').innerHTML = cmds.map((c, i) =>
    `<div class="cp-item ${i === 0 ? 'active' : ''}" data-i="${i}">
       <span>${esc(c.label)}</span><span class="muted mono">${esc(c.hint)}</span></div>`).join('')
    || '<div class="cp-item muted">ничего не найдено</div>';
  $$('#palette-list .cp-item').forEach((el) => el.addEventListener('click', () => runPaletteItem(cmds, parseInt(el.dataset.i, 10))));
  window._paletteCmds = cmds;
}
function runPaletteItem(cmds, i) {
  const cmd = cmds[i];
  closePalette();
  if (cmd) cmd.run();
}
function openPalette() { $('#command-palette').classList.add('open'); $('#palette-input').value = ''; renderPalette(); $('#palette-input').focus(); }
function closePalette() { $('#command-palette').classList.remove('open'); }

/* Глобальный поиск: ген / координата chr7:x-y / образец / нозология */
async function globalSearch(q) {
  q = q.trim();
  if (!q) return;
  const coord = q.match(/^(chr)?([\dXY]+)[: ](\d+)(?:[-: ](\d+))?/i);
  if (coord) {
    const chrom = `chr${coord[2].toUpperCase()}`;
    setView('genome');
    if (!S.genomeOverview) await loadGenomeOverview();
    jumpToRegion(chrom, parseInt(coord[3], 10), parseInt(coord[4] || coord[3], 10) + 40000);
    return;
  }
  const up = q.toUpperCase();
  if (KEY_ONCOGENES.includes(up) || S.drivers.drivers.some((d) => d.gene === up)) {
    setView('drivers');
    selectDriver(up);
    return;
  }
  const sample = S.samples.find((s) => s.sample_id.toLowerCase().includes(q.toLowerCase())
    || (s.cancer_type_ru || '').toLowerCase().includes(q.toLowerCase())
    || (s.cancer_type || '').toLowerCase() === up);
  if (sample) {
    setView('onco');
    selectOncoSample(sample.sample_id);
    return;
  }
  try {
    const r = await api.get(`/api/proteins?q=${encodeURIComponent(q)}`);
    if (r.total) { setView('proteins'); selectProtein(r.proteins[0].id); return; }
  } catch (e) { /* ignore */ }
  toast(`Ничего не найдено: «${q}»`, 'info');
}

/* ============================ ИНИЦИАЛИЗАЦИЯ ============================ */
async function loadConfig() {
  try {
    S.config = await api.get('/api/config');
  } catch (e) { /* server may be starting */ }
}

function wireUI() {
  $$('#nav .nav-item').forEach((b) => b.addEventListener('click', () => setView(b.dataset.view)));
  $('#sidebar-toggle').addEventListener('click', () => $('#sidebar').classList.toggle('collapsed'));
  $('#theme-toggle').addEventListener('click', () => {
    const root = document.documentElement;
    const next = root.dataset.theme === 'dark' ? 'light' : 'dark';
    root.dataset.theme = next;
    localStorage.setItem('oncocore_theme', next);
    rethemeProtein3D();
  });

  /* datasets */
  $$('.preset-btn').forEach((b) => b.addEventListener('click', () => {
    $$('.preset-btn').forEach((x) => x.classList.remove('btn-primary'));
    b.classList.add('btn-primary');
    const preset = b.dataset.preset;
    $('#harvest-cancer-type').hidden = preset !== 'by_cancer_type';
    $('#custom-study').hidden = preset !== 'custom_study';
    startHarvest(preset);
  }));
  $('#btn-harvest').addEventListener('click', () => {
    const preset = ($$('.preset-btn.btn-primary')[0] || {}).dataset?.preset || 'pancancer_reference';
    startHarvest(preset);
  });
  $('#sample-search').addEventListener('input', renderSamples);

  /* dropzone */
  const dz = $('#upload-dropzone');
  const fileInput = $('#file-input');
  $('#btn-browse').addEventListener('click', () => fileInput.click());
  fileInput.addEventListener('change', () => { if (fileInput.files[0]) uploadFile(fileInput.files[0]); });
  dz.addEventListener('dragover', (ev) => { ev.preventDefault(); dz.classList.add('drag'); });
  dz.addEventListener('dragleave', () => dz.classList.remove('drag'));
  dz.addEventListener('drop', (ev) => {
    ev.preventDefault(); dz.classList.remove('drag');
    if (ev.dataTransfer.files[0]) uploadFile(ev.dataTransfer.files[0]);
  });
  $('#btn-upload').addEventListener('click', () => fileInput.click());
  $('#btn-manual').addEventListener('click', submitManual);
  $('#btn-analyze').addEventListener('click', startAnalysis);

  /* genome */
  $('#browser-zoom-in').addEventListener('click', () => {
    const r = S.browserRange; const span = Math.max(2000, Math.round((r.end - r.start) / 2));
    const mid = Math.round((r.start + r.end) / 2);
    jumpToRegion(r.chrom, Math.max(1, mid - span / 2), mid + span / 2);
  });
  $('#browser-zoom-out').addEventListener('click', () => {
    const r = S.browserRange; const span = Math.round((r.end - r.start) * 2);
    const mid = Math.round((r.start + r.end) / 2);
    const meta = (S.genomeOverview?.chroms || []).find((c) => c.name === r.chrom);
    const len = meta ? meta.length : 100000;
    jumpToRegion(r.chrom, Math.max(1, mid - span / 2), Math.min(len, mid + span / 2));
  });
  $('#jump-locus').addEventListener('change', async () => {
    const gene = $('#jump-locus').value;
    if (!gene) return;
    try {
      const card = await api.get(`/api/drivers/${encodeURIComponent(gene)}`);
      const start = Math.max(1, (card.kb?.start || card.start || 55086724) - 20000);
      const end = (card.kb?.end || card.end || start + 60000) + 20000;
      if (!S.genomeOverview) await loadGenomeOverview();
      jumpToRegion(card.kb?.chrom || card.chrom || 'chr7', start, end);
    } catch (e) { toast(`Переход: ${e.message}`, 'error'); }
    $('#jump-locus').value = '';
  });

  /* drivers */
  $('#driver-pathway').addEventListener('change', () => { S.driverFilters.pathway = $('#driver-pathway').value; loadDrivers(); });
  $('#driver-role').addEventListener('change', () => { S.driverFilters.role = $('#driver-role').value; loadDrivers(); });
  $('#driver-search').addEventListener('input', () => { S.driverFilters.q = $('#driver-search').value; loadDrivers(); });
  $('#sig-scope').addEventListener('change', () => { S.sigScope = $('#sig-scope').value; loadSignatures(); });
  $('#btn-open-3d').addEventListener('click', () => {
    const gene = $('#btn-open-3d').dataset.gene;
    if (gene) openProteinTarget(gene);
  });

  /* proteins */
  $('#protein-search').addEventListener('input', loadProteins);
  $('#protein-sort').addEventListener('change', () => { S.proteinSort = $('#protein-sort').value; loadProteins(); });
  $('#score-preset').addEventListener('change', () => { S.scorePreset = $('#score-preset').value; applyScorePreset(S.scorePreset); });
  $('#structure-style').addEventListener('change', () => updateProtein3DStyle());
  $('#structure-color').addEventListener('change', () => { updateProtein3DStyle(); renderMolLegend($('#structure-color').value); });

  /* onco */
  $('#minzdrav-sample').addEventListener('change', () => {
    if ($('#minzdrav-sample').value) selectOncoSample($('#minzdrav-sample').value);
  });
  $('#mz-copy-btn').addEventListener('click', () => {
    const card = window._lastMinzdravCard;
    if (!card) return;
    const lines = [`Карточка образца ${card.sample_id} (${card.cancer_type_ru}) — RUO`,
      `ESCAT: ${card.highest_escat}; TMB ${bm(card)}; MSI ${card.biomarkers_summary?.msi_status}; HRD ${card.biomarkers_summary?.hrd_status}`,
      '', 'Чувствительность:'];
    function bm(c) { return `${c.biomarkers_summary?.tmb ?? '—'} (${c.biomarkers_summary?.tmb_status})`; }
    (card.sensitivity_matches || []).forEach((m) => lines.push(`  [${m.router_tier}] ${m.gene} ${m.biomarker} → ${m.therapy_class}: ${(m.drugs_ru || []).join(', ')} (ESCAT ${m.escat_tier})`));
    lines.push('', 'Резистентность:');
    (card.resistance_alerts || []).forEach((m) => lines.push(`  ${m.gene} ${m.biomarker}: скомпрометирован «${m.compromised_class}» → ${m.alternative_note_ru}`));
    lines.push('', card.ruo?.disclaimer || '');
    navigator.clipboard.writeText(lines.join('\n')).then(() => toast('Справка (RUO) скопирована', 'ok'));
  });

  /* split resizers */
  wireResizer($('#genome-resizer'), $('#genome-split'));
  wireResizer($('#proteins-resizer-a'), $('#proteins-cols'));
  wireResizer($('#proteins-resizer-b'), $('#proteins-cols'));

  /* jobbar */
  $('#jobbar-toggle').addEventListener('click', () => $('#jobbar-body').classList.toggle('open'));

  /* keyboard */
  document.addEventListener('keydown', (ev) => {
    if (ev.key === '/' && document.activeElement?.tagName !== 'INPUT'
        && document.activeElement?.tagName !== 'TEXTAREA') {
      ev.preventDefault(); $('#global-search').focus();
    } else if (ev.ctrlKey && ev.key.toLowerCase() === 'b') {
      ev.preventDefault(); $('#sidebar').classList.toggle('collapsed');
    } else if (ev.ctrlKey && ev.key.toLowerCase() === 'k') {
      ev.preventDefault(); openPalette();
    } else if (ev.key === 'Escape') {
      closePalette();
    } else if ($('#command-palette').classList.contains('open')
               && (ev.key === 'ArrowDown' || ev.key === 'ArrowUp')) {
      ev.preventDefault();
      const items = $$('#palette-list .cp-item');
      paletteIdx = Math.max(0, Math.min(items.length - 1,
        paletteIdx + (ev.key === 'ArrowDown' ? 1 : -1)));
      items.forEach((el, i) => el.classList.toggle('active', i === paletteIdx));
    } else if (ev.key === 'Enter' && $('#command-palette').classList.contains('open')) {
      runPaletteItem(window._paletteCmds || [], paletteIdx);
    }
  });
  $('#palette-open-badge').addEventListener('click', openPalette);
  $('#command-palette .cp-backdrop').addEventListener('click', closePalette);
  $('#palette-input').addEventListener('input', () => renderPalette($('#palette-input').value));

  /* molecular sub-tab switching */
  $$('.molecular-sub').forEach((b) => b.addEventListener('click', () => {
    const sub = b.dataset.sub;
    localStorage.setItem('molecular_sub', sub);
    // скрываем molecular-контейнер, показываем старую вкладку
    $$('#views .view').forEach((v) => {
      const vid = v.id.replace('view-', '');
      const radarViews = ['radar', 'rd_dossier', 'market', 'registries', 'audit', 'molecular'];
      v.hidden = radarViews.includes(vid) ? true : v.id !== `view-${sub}`;
    });
    $$('.molecular-sub').forEach((x) => x.classList.toggle('active', x.dataset.sub === sub));
    S.view = sub;  // внутренне переключаемся для обработки событий
    if (sub === 'genome' && !S.genomeOverview) loadGenomeOverview();
    if (sub === 'drivers') { loadDrivers(); loadSignatures(); }
    if (sub === 'proteins') loadProteins();
    if (sub === 'onco') loadOnco();
  }));

  /* radar */
  $('#btn-radar-load')?.addEventListener('click', () => loadRadarIssue());
  $('#radar-country')?.addEventListener('change', () => loadRadarIssue());
  $('#radar-phase')?.addEventListener('change', () => loadRadarIssue());
  $('#radar-negative-only')?.addEventListener('change', () => loadRadarIssue());
  $('#market-molecule')?.addEventListener('change', () => initMarket($('#market-molecule').value));
  $('#btn-export-xlsx')?.addEventListener('click', () => {
    const mid = $('#market-molecule')?.value || 'mol-saruparib';
    api.download(`/api/radar/export/market_model:${mid}`);
  });
  document.addEventListener('radar-open-dossier', (ev) => initRadarDossier(ev.detail?.molecule_id));

  /* global search */
  let searchTimer = null;
  $('#global-search').addEventListener('keydown', (ev) => {
    if (ev.key === 'Enter') globalSearch($('#global-search').value);
  });

  /* export grid */
  $$('#radar-export-grid .export-btn').forEach((b) =>
    b.addEventListener('click', () => api.download(`/api/radar/export/${b.dataset.rkind}`)));
  $$('#export-grid .export-btn').forEach((b) =>
    b.addEventListener('click', () => api.download(b.dataset.kind)));

  /* PCA basis switch */
  $('#pca-basis').addEventListener('change', () => {
    const basis = $('#pca-basis').value;
    const cached = window._pcaCache?.[basis];
    if (cached) renderPCA(cached, $('#chart-pca'));
    else api.get(`/api/onco/pca?basis=${basis}`).then((d) => renderPCA(d, $('#chart-pca')));
  });
}

function wireResizer(handle, container) {
  if (!handle || !container) return;
  let dragging = false;
  handle.addEventListener('mousedown', () => { dragging = true; document.body.style.cursor = 'col-resize'; });
  document.addEventListener('mousemove', (ev) => {
    if (!dragging) return;
    const rect = container.getBoundingClientRect();
    const pct = Math.min(85, Math.max(15, 100 * (ev.clientX - rect.left) / rect.width));
    const cols = container.classList.contains('cols-3') ? '0.9fr 6px 1.6fr 6px 1.3fr' : `${pct}fr 6px ${100 - pct}fr`;
    container.style.gridTemplateColumns = container.classList.contains('split-62') && pct
      ? `${pct}fr 6px ${100 - pct}fr` : cols;
    if (S.view === 'proteins') resizeProtein3DViewer();
  });
  document.addEventListener('mouseup', () => { dragging = false; document.body.style.cursor = ''; });
}

async function initRadarDossier(moleculeId) {
  const sel = document.getElementById('dossier-molecule');
  if (!sel) return;
  if (!sel.options.length) {
    try {
      const issue = await api.get('/api/radar/issue');
      sel.innerHTML = '<option value="">— выберите —</option>' +
        (issue.candidates || []).map((c) =>
          `<option value="${esc(c.molecule_id)}">${esc(c.canonical_name)} (${esc(c.current_max_phase || '')})</option>`).join('');
    } catch (e) { return; }
  }
  if (moleculeId) sel.value = moleculeId;
  const mid = sel.value;
  if (!mid) return;
  try {
    const d = await api.get(`/api/radar/dossier/${mid}`);
    renderRadarDossier(d);
    const b3d = $('#btn-dossier-3d');
    const bmk = $('#btn-dossier-market');
    if (b3d) { b3d.hidden = !d.protein_id; b3d.dataset.mid = mid; }
    if (bmk) bmk.hidden = false;
  } catch (e) { toast(`Досье: ${e.message}`, 'error'); }
}

function renderRadarDossier(d) {
  const el = document.getElementById('dossier-body');
  if (!el) return;
  el.classList.remove('muted');
  const blocks = [
    ['01. Когорта пациентов', d.block1_cohort],
    ['02. Препарат и альтернативы в РФ', d.block2_regimen_ru],
    ['03. Клинические доказательства', d.clinical_block],
    ['04. Рынок РФ (сводка)', d.market_result || d.market_result_json],
    ['05. Продуктовая гипотеза', d.hypothesis_block],
  ];
  el.innerHTML = blocks.map(([title, data]) => `
    <div class="panel" style="margin-bottom:14px">
      <div class="panel-row table-tools"><span class="panel-label">${esc(title)}</span></div>
      <pre class="mono muted" style="font-size:11px;white-space:pre-wrap;max-height:200px;overflow:auto">${esc(JSON.stringify(data, null, 2))}</pre>
    </div>`).join('')
    + `<div class="ruo-strip"><b>Проверяемость.</b> Пробелы: ${esc(JSON.stringify(d.data_gaps || []))} · Противоречия: ${esc(JSON.stringify(d.conflicts || []))}</div>`;
}

async function loadRadarQuality() {
  try {
    const q = await api.get('/api/radar/quality');
    const el = document.getElementById('radar-quality-block');
    if (el) el.innerHTML = `
      <p><b>Охват 3 стран:</b> ${q.countries_coverage_ok ? 'да' : 'нет'}
      (US: ${q.countries_coverage?.US || 0}, JP: ${q.countries_coverage?.JP || 0}, CN: ${q.countries_coverage?.CN || 0})</p>
      <p>Полнота тройных дат: <b>${q.dates_completeness_pct}%</b> ·
      Полнота source_url: <b>${q.source_url_completeness_pct}%</b></p>
      <p>Дубликаты: ${q.dedup?.events_duplicate || 0} из ${q.dedup?.events_total || 0} ·
      Уникальных пациентов: ${q.dedup?.patients_unique_total || 0}</p>
      <p>Пробелов: ${q.data_gaps?.length || 0} · Противоречий: ${q.conflicts?.length || 0}</p>
      <p>Время сбора: ${q.duration_sec}s · Стоимость: $${q.estimated_cost_usd} ·
      Ручных правок: ${q.manual_fixes_count}</p>
      <p class="muted">Следующие шаги: ${(q.next_steps || []).map((s) => `<li>${esc(s)}</li>`).join('')}</p>`;
  } catch (e) { /* тихо */ }
}

async function loadRegistries() {
  try {
    const dedup = await api.get('/api/radar/dedup');
    const dtb = document.getElementById('dedup-tbody');
    if (dtb) {
      dtb.innerHTML = (dedup.duplicates || []).map((d) => `
        <tr><td class="mono">${esc(d.molecule_id)}</td><td>${esc(d.registry)}</td>
        <td class="mono">${esc(d.registry_id)}</td><td>${esc(d.country)}</td>
        <td class="muted">${esc(d.duplicate_reason || '')}</td></tr>`).join('');
    }
    const pat = await api.get('/api/radar/patents');
    const ptb = document.getElementById('patents-tbody');
    if (ptb) {
      ptb.innerHTML = (pat.patents || []).map((p) => `
        <tr><td>${esc(p.jurisdiction)}</td><td class="mono">${esc(p.patent_number)}</td>
        <td>${esc(p.patent_type)}</td><td>${esc(p.holder)}</td>
        <td class="mono">${esc(p.expiry_date)}</td><td>${esc(p.fto_risk)}</td></tr>`).join('');
    }
  } catch (e) { /* тихо */ }
}

async function init() {
  const theme = localStorage.getItem('oncocore_theme');
  if (theme) document.documentElement.dataset.theme = theme;
  wireUI();
  connectWS();
  pollHealth();
  setInterval(pollHealth, 5000);
  await loadConfig();
  refreshDatasetsQuiet();
  setView('radar');
}

init();
