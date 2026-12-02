/* 3Dmol.js viewer for the pan-oncological protein passports.
 * Coloring modes: pLDDT (AlphaFold confidence bands), mutation hotspots
 * (normalised 0..1 density profile), plain N->C spectrum.
 * The somatic mutation under study is highlighted with a carmine sphere.
 * Structure fetches carry the auth token; background follows the UI theme.
 */
import { api } from './app.js';

let viewer = null;
let currentProtein = null;
let currentStyle = 'cartoon';
let currentColor = 'plddt';
let highlightResidue = null;   // номер остатка (1-based) для подсветки мутации
let highlightLabel = '';

const esc = (s) => String(s ?? '').replace(/[&<>"]/g,
  (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

const PLDDT_BANDS = [   // AlphaFold pLDDT canonical color scale
  [50, '#E06A6A'], [70, '#E7B54C'], [90, '#65B8CD'], [101, '#4B69C9'],
];

function themeBackground() {
  const css = getComputedStyle(document.documentElement);
  return css.getPropertyValue('--surface').trim() || '#FFFFFF';
}

export function renderProtein3D(protein, opts = {}) {
  currentProtein = protein;
  const hi = opts.highlight || opts.highlightResidue;
  highlightResidue = typeof hi === 'object' ? hi.pos : hi || null;
  highlightLabel = opts.labelText || (protein.mutation_label || '');
  bindMolToolbar();
  setMolLoading(true);
  const holder = document.getElementById('protein-3d');
  if (!holder) return;
  // стираем только результат прошлого рендера — тулбар и индикатор
  // загрузки живут в разметке и не должны пересоздаваться
  Array.from(holder.children).forEach((ch) => {
    if (ch.id !== 'mol-toolbar' && ch.id !== 'mol-loading') ch.remove();
  });
  updateMolTitle(protein);

  const fail = (msg) => {
    setMolLoading(false);
    Array.from(holder.children).forEach((ch) => {
      if (ch.id !== 'mol-toolbar' && ch.id !== 'mol-loading') ch.remove();
    });
    holder.insertAdjacentHTML('beforeend', `<div class="empty-state">${msg}</div>`);
  };

  if (!protein.uniprot_acc) {
    fail('Нет записи UniProt — модель AlphaFold недоступна. ' +
      'Нажмите «Обогатить» на карточке белка при доступе в интернет.');
    return;
  }
  loadStructure(protein).then((text) => {
    if (!text) {
      fail(`Структура не кэширована для ${protein.gene} — ` +
        'нажмите «Обогатить», чтобы загрузить её сейчас.');
      return;
    }
    // eslint-disable-next-line no-undef
    viewer = $3Dmol.createViewer(holder, { backgroundColor: themeBackground() });
    const isCif = text.startsWith('data_') || text.includes('_atom_site.');
    const fmt = isCif ? 'cif' : 'pdb';
    viewer.addModel(text, fmt);
    if (isCif) currentProtein._plddt = parseResiduePLDDT(text);
    applyStyle();
    if (highlightResidue) {
      // центрируем камеру на мутировавшем остатке
      viewer.zoomTo({ resi: highlightResidue }, 900);
    } else {
      viewer.zoomTo();
    }
    viewer.render();
    setMolLoading(false);
  }).catch((err) => {
    fail('3D-просмотр недоступен: ' +
      esc(String(err && err.message || err)).slice(0, 200));
  });
}

function updateMolTitle(protein) {
  const t = document.getElementById('protein-3d-title');
  if (!t) return;
  t.textContent = highlightResidue
    ? `3D-структура · ${protein.gene} · подсвечен остаток ${highlightResidue}${highlightLabel ? ` (${highlightLabel})` : ''}`
    : `3D-структура · ${protein.gene || ''}`;
}

export async function rethemeProtein3D() {
  if (viewer && currentProtein) {
    viewer.setBackgroundColor(themeBackground());
    viewer.render();
  }
}

async function loadStructure(protein) {
  try {
    return await api.text(`/api/proteins/${protein.id}/structure`);
  } catch (e) { return null; }
}

function perResidueColors(protein, mode) {
  const n = protein.length || 1;
  const colors = new Array(n).fill('#999999');
  if (mode === 'hotspots' && Array.isArray(protein.hotspot_profile)) {
    const prof = protein.hotspot_profile;
    const step = Math.max(1, Math.round(n / prof.length));
    for (let i = 0; i < n; i++) {
      const t = Math.max(0, Math.min(1, prof[Math.min(prof.length - 1, Math.floor(i / step))] || 0));
      colors[i] = d3.interpolateRgbBasis(['#DFE3E8', '#E69F00', '#B91C1C'])(t);
    }
  } else if (mode === 'spectrum') {
    for (let i = 0; i < n; i++) colors[i] = d3.interpolateViridis(i / Math.max(1, n - 1));
  }
  return colors;
}

/* Parse per-residue pLDDT (AlphaFold stores it in the mmCIF B-factor column
 * `_atom_site.B_iso_or_equiv`). Returns {resIdx: plddt} or null. */
function parseResiduePLDDT(cifText) {
  try {
    const lines = cifText.split('\n');
    const tagIdx = {};
    let inLoop = false, headerEnd = -1, headers = [];
    for (let i = 0; i < lines.length; i++) {
      const ln = lines[i].trim();
      if (ln.startsWith('loop_')) { inLoop = true; headers = []; continue; }
      if (inLoop && ln.startsWith('_atom_site.')) {
        headers.push(ln);
        headerEnd = i;
        continue;
      }
      if (inLoop && headers.length && headerEnd === i - 1) {
        // first data row of the atom_site loop
        headers.forEach((h, k) => { tagIdx[h.replace('_atom_site.', '')] = k; });
        const colResi = tagIdx['label_seq_id'] ?? tagIdx['auth_seq_id'];
        const colB = tagIdx['B_iso_or_equiv'];
        if (colResi == null || colB == null) return null;
        const out = {};
        for (let j = i; j < lines.length; j++) {
          const row = lines[j].trim();
          if (!row || row.startsWith('#') || row.startsWith('_') || row.startsWith('loop_')) break;
          const cols = row.split(/\s+/);
          const resi = parseInt(cols[colResi], 10);
          const b = parseFloat(cols[colB]);
          if (Number.isFinite(resi) && Number.isFinite(b)) {
            // AlphaFold: all atoms of a residue share the residue pLDDT;
            // take the max defensively
            out[resi] = Math.max(out[resi] ?? 0, b);
          }
        }
        return Object.keys(out).length ? out : null;
      }
      if (inLoop && ln && !ln.startsWith('_')) { /* data rows handled above */ }
      if (ln.startsWith('_') && !ln.startsWith('_atom_site.')) inLoop = false;
    }
  } catch (e) { /* malformed cif */ }
  return null;
}

function plddtColor(v) {
  if (v < 50) return PLDDT_BANDS[0][1];
  if (v < 70) return PLDDT_BANDS[1][1];
  if (v < 90) return PLDDT_BANDS[2][1];
  return PLDDT_BANDS[3][1];
}

function applyStyle() {
  if (!viewer || !currentProtein) return;
  viewer.setStyle({}, {});
  const colorMode = document.getElementById('structure-color')?.value || currentColor;
  const styleMode = document.getElementById('structure-style')?.value || currentStyle;

  if (colorMode === 'plddt' && currentProtein._plddt) {
    const map = {};
    for (const [resi, v] of Object.entries(currentProtein._plddt)) {
      map[resi] = plddtColor(v).replace('#', '0x');
    }
    viewer.setStyle({}, { [styleMode]: { colorscheme: { prop: 'resi', map } } });
  } else {
    const colors = perResidueColors(currentProtein, colorMode);
    if (colors) {
      const map = {};
      colors.forEach((c, i) => { map[String(i + 1)] = c.replace('#', '0x'); });
      viewer.setStyle({}, { [styleMode]: { colorscheme: { prop: 'resi', map } } });
    } else {
      viewer.setStyle({}, { [styleMode]: { color: '0x1D4ED8' } });
    }
  }
  // онко-мотивы: палочки поверх
  (currentProtein.motifs || []).forEach((m) => {
    viewer.addStyle({ resi: [m.start, m.end] }, { stick: { color: '0xB45309', radius: 0.25 } });
  });
  // соматическая мутация: карминные сферы + подпись
  if (highlightResidue) {
    viewer.addStyle({ resi: highlightResidue }, {
      sphere: { color: '0xB91C1C', radius: 1.3 },
      stick: { color: '0xB91C1C', radius: 0.3 },
    });
    const lbl = highlightLabel || `остаток ${highlightResidue}`;
    viewer.addLabel(esc(lbl), {
      position: { resi: highlightResidue },
      backgroundColor: '#B91C1C', fontColor: 'white', fontSize: 12,
      showBackground: true, padding: 4,
    });
  }
  viewer.render();
}

export function updateProtein3DStyle() {
  currentStyle = document.getElementById('structure-style')?.value || currentStyle;
  currentColor = document.getElementById('structure-color')?.value || currentColor;
  if (viewer) applyStyle();
}

export function showMolPlaceholder(msg) {
  const holder = document.getElementById('protein-3d');
  if (holder) holder.innerHTML = `<div class="empty-state">${msg}</div>`;
}

/* ---- индикатор загрузки структуры ---- */
export function setMolLoading(show) {
  const el = document.getElementById('mol-loading');
  if (el) el.hidden = !show;
}

/* ---- перерисовка вьюера после перетаскивания разделителя ---- */
export function resizeProtein3DViewer() {
  if (viewer) { try { viewer.resize(); viewer.render(); } catch (e) { /* noop */ } }
}

/* ---- плавающая приборная панель 3D-вьюера ---- */
let _toolbarBound = false;
let _spinOn = false;
function bindMolToolbar() {
  if (_toolbarBound) return;
  _toolbarBound = true;
  const q = (id) => document.getElementById(id);
  const resetBtn = q('mol-btn-reset');
  const spinBtn = q('mol-btn-spin');
  const snapBtn = q('mol-btn-snap');
  const expandBtn = q('mol-btn-expand');
  if (resetBtn) resetBtn.addEventListener('click', () => {
    if (!viewer || !currentProtein) return;
    if (highlightResidue) viewer.zoomTo({ resi: highlightResidue }, 900);
    else viewer.zoomTo();
    viewer.render();
  });
  if (spinBtn) spinBtn.addEventListener('click', () => {
    if (!viewer) return;
    _spinOn = !_spinOn;
    viewer.spin(_spinOn ? 'y' : false, _spinOn ? 0.4 : undefined);
    spinBtn.classList.toggle('active', _spinOn);
  });
  if (snapBtn) snapBtn.addEventListener('click', () => {
    if (!viewer) return;
    try {
      const uri = viewer.pngURI();
      const a = document.createElement('a');
      a.href = uri;
      a.download = `${(currentProtein && currentProtein.gene) || 'protein'}_3d.png`;
      a.click();
    } catch (e) { /* noop */ }
  });
  if (expandBtn) expandBtn.addEventListener('click', () => {
    const panel = document.getElementById('protein-3d-panel');
    if (!panel) return;
    const expanded = panel.classList.toggle('mol-expanded');
    expandBtn.classList.toggle('active', expanded);
    setTimeout(() => resizeProtein3DViewer(), 60);
  });
}

/* ---- компактная легенда шкалы раскраски под 3D-вьюером ---- */
export function renderMolLegend(mode = 'plddt') {
  const el = document.getElementById('mol-legend');
  if (!el) return;
  if (mode === 'plddt') {
    el.innerHTML = [
      ['<50', '#E06A6A'], ['50–70', '#E7B54C'], ['70–90', '#65B8CD'], ['>90', '#4B69C9'],
    ].map(([v, c]) => `<span class="ml-item"><span class="ml-sw" style="background:${c}"></span>${v}</span>`).join('') +
      '<span class="ml-note">pLDDT</span>';
  } else if (mode === 'hotspots') {
    el.innerHTML = [
      ['фон', '#DFE3E8'], ['умеренно', '#E69F00'], ['горячая точка', '#B91C1C'],
    ].map(([v, c]) => `<span class="ml-item"><span class="ml-sw" style="background:${c}"></span>${v}</span>`).join('') +
      '<span class="ml-note">плотность мутаций</span>';
  } else {
    el.innerHTML = [
      ['N-конец', '#5C4FA1'], ['середина', '#35799C'], ['C-конец', '#77B676'],
    ].map(([v, c]) => `<span class="ml-item"><span class="ml-sw" style="background:${c}"></span>${v}</span>`).join('') +
      '<span class="ml-note">позиция в цепи</span>';
  }
}
