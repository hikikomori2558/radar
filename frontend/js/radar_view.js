/* RADAR view: выпуск молекул (US/JP/CN), события с 3 датами, источники.
 * Импортирует api из app.js; no CDN, Swiss style, русский интерфейс.
 */
import { api, esc, fmtNum, toast } from './app.js';

const REG_BADGE = { 'ClinicalTrials.gov': 'acc', 'jRCT': '', 'ChiCTR': 'warn',
  'NMPA': 'warn', 'FDA_DrugsAtFDA': 'acc', 'FDA_PurpleBook': 'acc',
  'CDE': 'warn', 'PubMed': '', 'ГРЛС': 'ok' };
const MODALITY_RU = { small_molecule: 'Мал. молекула', biologic_mab: 'Антитело',
  adc: 'ADC', cell_therapy: 'CAR-T', radioligand: 'Радиолиганд', rna_gene: 'РНК' };

export async function loadRadarIssue(holder) {
  try {
    const sid = $('#radar-snapshot')?.value || 'radar-t2-2026q1';
    const country = $('#radar-country')?.value || '';
    const phase = $('#radar-phase')?.value || '';
    const onlyNeg = $('#radar-negative-only')?.checked || false;
    const qs = new URLSearchParams({ snapshot_id: sid, country, phase, only_negative: onlyNeg });
    const issue = await api.get(`/api/radar/issue?${qs}`);
    renderEvents(issue.events || []);
    renderCandidates(issue.candidates || []);
    renderSourceHealth(issue.source_health || []);
    renderConflicts(issue.conflicts || []);
  } catch (e) { toast(`Радар: ${e.message}`, 'error'); }
}

function renderEvents(events) {
  const tb = document.getElementById('radar-events-tbody');
  if (!tb) return;
  tb.innerHTML = events.map((e) => `
    <tr data-eid="${esc(e.event_id)}">
      <td class="mono">${esc(e.molecule_id)}</td>
      <td>${esc(e.country)}</td>
      <td><span class="tag ${REG_BADGE[e.registry] || ''}">${esc(e.registry)}</span></td>
      <td>${esc(e.phase)}</td>
      <td>${esc(e.event_type)}</td>
      <td class="num mono">${esc(e.event_date)}</td>
      <td class="num mono">${esc(e.publication_date)}</td>
      <td class="num mono muted">${esc((e.fetched_at || '').slice(0, 10))}</td>
      <td>${e.is_negative ? '<span class="tag err">Негатив</span>' : ''}</td>
      <td>${e.is_duplicate ? '<span class="tag warn">дубль</span>' : ''}</td>
    </tr>`).join('') || '<tr><td colspan="10" class="empty-state">нет событий по фильтру</td></tr>';
}

function renderCandidates(candidates) {
  const tb = document.getElementById('radar-candidates-tbody');
  const cnt = document.getElementById('radar-candidates-count');
  if (cnt) cnt.textContent = `${candidates.length} кандидатов`;
  if (!tb) return;
  tb.innerHTML = candidates.map((c) => `
    <tr data-mid="${esc(c.molecule_id)}">
      <td class="mono" style="font-weight:600">${esc(c.canonical_name)}</td>
      <td>${esc(MODALITY_RU[c.modality] || c.modality || '—')}</td>
      <td>${esc(c.current_max_phase || '—')}</td>
      <td>${esc(c.indication_ru || '—')}</td>
      <td class="num">${c.priority_score != null ? c.priority_score.toFixed(1) : '—'}</td>
      <td><span class="tag ${c.priority_tier === 'Высокий' ? 'ok' : c.has_negative_signal ? 'err' : ''}">${esc(c.priority_tier || '—')}</span></td>
      <td>${esc(c.recommended_action_ru || c.recommended_action || '—')}</td>
      <td><button class="btn btn-sm" onclick="window._radarOpenDossier('${esc(c.molecule_id)}')">Досье</button></td>
    </tr>`).join('') || '<tr><td colspan="8" class="empty-state">нет кандидатов</td></tr>';
  window._radarOpenDossier = (mid) => {
    const sel = document.getElementById('dossier-molecule');
    if (sel) { sel.value = mid; }
    const viewBtn = document.querySelector('[data-view="rd_dossier"]');
    if (viewBtn) viewBtn.click();
    document.dispatchEvent(new CustomEvent('radar-open-dossier', { detail: { molecule_id: mid } }));
  };
}

function renderSourceHealth(health) {
  const el = document.getElementById('radar-source-health');
  if (!el) return;
  const status_ru = { live_ok: 'живой', cached: 'кэш',
    unavailable_fallback_snapshot: 'офлайн-срез', unavailable: 'недоступен' };
  el.innerHTML = health.map((h) => `
    <div class="bar-row">
      <span class="bar-label mono">${esc(h.registry)}</span>
      <span class="chip ${h.status === 'live_ok' ? 'ok' : h.status === 'cached' ? '' : 'err'}">
        ${esc(status_ru[h.status] || h.status)}${h.latency_ms ? ` (${h.latency_ms}мс)` : ''}
      </span>
    </div>`).join('');
}

function renderConflicts(conflicts) {
  const el = document.getElementById('radar-source-health');
  if (!el || !conflicts?.length) return;
  el.innerHTML += conflicts.map((c) => `
    <div class="bar-row"><span class="bar-label mono err">конфликт</span>
    <span>${esc(c.description_ru)}</span></div>`).join('');
}
