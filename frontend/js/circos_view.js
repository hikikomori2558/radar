/* D3.js Circos map of the human genome (GRCh38, 24 chromosomes) for the
 * pan-cancer tumour map + linear chromosome browser.
 * Tracks (outer -> inner): chromosome ideogram with centromeres, somatic
 * mutation density, CNV amplifications (crimson, outward) / homozygous
 * deletions (cobalt, inward), fusion gene chords through the centre.
 * Click on a chromosome arc opens it in the linear browser.
 */
import { api, fmtInt, esc } from './app.js';

let lastOverview = null;
let lastHooks = null;

const TRACK_COLORS = () => {
  const css = getComputedStyle(document.documentElement);
  return {
    accent: css.getPropertyValue('--accent').trim() || '#1D4ED8',
    conserved: css.getPropertyValue('--conserved').trim() || '#0F766E',
    warning: css.getPropertyValue('--warning').trim() || '#B45309',
    danger: css.getPropertyValue('--danger').trim() || '#B91C1C',
    border: css.getPropertyValue('--border-strong').trim() || '#C6CCD4',
    text: css.getPropertyValue('--text').trim() || '#111827',
    text2: css.getPropertyValue('--text-2').trim() || '#525C68',
    surface: css.getPropertyValue('--surface').trim() || '#FFFFFF',
    grid: css.getPropertyValue('--chart-grid').trim() || '#CBD5E1',
  };
};

const CNV_COLORS = { amp: '#B91C1C', del: '#1D4ED8' };
const IDEO_COLORS = ['#7FB3E8', '#B4C7DC'];   // p / q arm alternation

export function initCircos(holder, overview, hooks = {}) {
  if (!holder) return;
  lastOverview = overview;
  lastHooks = hooks;
  holder.querySelector('svg')?.remove();
  const stale = holder.querySelector('div:not(.circos-hud)');
  if (stale) stale.remove();
  const C = TRACK_COLORS();
  const size = Math.min(holder.clientWidth || 620, holder.clientHeight || 620);
  const width = size, height = size;
  const svg = d3.select(holder).append('svg')
    .attr('viewBox', `0 0 ${width} ${height}`)
    .attr('preserveAspectRatio', 'xMidYMid meet');

  const center = width / 2;
  const outerR = width / 2 - 34;
  // radial layout (rim inward): labels | ideogram | CNV | SNP density
  const rIdeo1 = outerR - 12, rIdeo2 = outerR - 34;
  const rCnvIn2 = rIdeo2 - 20;                       // CNV del inward edge
  const rSnp1 = rCnvIn2 - 4, rSnpSpan = 26;
  const chordR = rSnp1 - 10;

  const chroms = overview.chroms || [];
  const totalLen = chroms.reduce((a, c) => a + c.length, 0) || 1;
  const gapAngle = 0.032;                       // gap between chromosomes
  const usable = 2 * Math.PI - gapAngle * chroms.length;

  // proportional arcs starting at 12 o'clock
  let acc = 0;
  const arcs = chroms.map((c) => {
    const a1 = acc + gapAngle / 2;
    acc += (c.length / totalLen) * usable + gapAngle;
    const a2 = a1 + (c.length / totalLen) * usable;
    return { ...c, a1, a2, cMid: (a1 + a2) / 2 };
  });
  const arcOf = (chromName) => arcs.find((a) => a.name === chromName);

  const angleOf = (chromName, pos) => {
    const arc = arcOf(chromName);
    if (!arc) return null;
    return arc.a1 + (pos / arc.length) * (arc.a2 - arc.a1);
  };
  const pt = (r, a) => [center + r * Math.cos(a), center + r * Math.sin(a)];

  const g = svg.append('g');

  /* ---- track 1: chromosome ideograms with centromere gaps + labels ---- */
  arcs.forEach((arc) => {
    const [cenS, cenE] = arc.centromere || [arc.length * 0.4, arc.length * 0.42];
    // p arm
    g.append('path').attr('d', d3.arc()({
      innerRadius: rIdeo1, outerRadius: rIdeo2,
      startAngle: arc.a1, endAngle: angleOf(arc.name, cenS),
    })).attr('transform', `translate(${center},${center})`)
      .attr('fill', IDEO_COLORS[0]).attr('opacity', 0.9)
      .style('cursor', 'pointer')
      .on('click', () => hooks.onSelect && hooks.onSelect(arc.name))
      .append('title').text(`${arc.name} · p-плечо · ${fmtInt(arc.length)} п.н.`);
    // q arm
    g.append('path').attr('d', d3.arc()({
      innerRadius: rIdeo1, outerRadius: rIdeo2,
      startAngle: angleOf(arc.name, cenE), endAngle: arc.a2,
    })).attr('transform', `translate(${center},${center})`)
      .attr('fill', IDEO_COLORS[1]).attr('opacity', 0.9)
      .style('cursor', 'pointer')
      .on('click', () => hooks.onSelect && hooks.onSelect(arc.name))
      .append('title').text(`${arc.name} · q-плечо`);
    // centromere (thin stripe)
    g.append('path').attr('d', d3.arc()({
      innerRadius: rIdeo1, outerRadius: rIdeo2,
      startAngle: angleOf(arc.name, cenS), endAngle: angleOf(arc.name, cenE),
    })).attr('transform', `translate(${center},${center})`)
      .attr('fill', '#8C6D31').attr('opacity', 0.75);
    // label
    const lp = pt(outerR + 12, arc.cMid);
    g.append('text').attr('x', lp[0]).attr('y', lp[1])
      .attr('text-anchor', 'middle').attr('dominant-baseline', 'middle')
      .attr('font-size', 10).attr('fill', C.text2)
      .attr('font-family', 'var(--font-mono)')
      .attr('pointer-events', 'none')
      .text(arc.name.replace('chr', ''));
  });

  /* ---- track 2: CNV amplifications (crimson, outward) ---- */
  const ampData = overview.cnv_amp || {};
  arcs.forEach((arc) => {
    const bins = ampData[arc.name] || [];
    if (!bins.length) return;
    const maxV = Math.max(1, d3.max(bins));
    const binA = (arc.a2 - arc.a1) / Math.max(1, bins.length);
    bins.forEach((v, i) => {
      if (!v) return;
      const h = 14 * (v / maxV);
      g.append('path').attr('d', d3.arc()({
        innerRadius: rIdeo1, outerRadius: rIdeo1 + h,
        startAngle: arc.a1 + i * binA, endAngle: arc.a1 + (i + 1) * binA - 0.001,
      })).attr('transform', `translate(${center},${center})`)
        .attr('fill', CNV_COLORS.amp).attr('opacity', 0.8)
        .append('title').text(`${arc.name}: амплификации в бине — ${v}`);
    });
  });

  /* ---- track 3: homozygous deletions (cobalt, inward) ---- */
  const delData = overview.cnv_del || {};
  arcs.forEach((arc) => {
    const bins = delData[arc.name] || [];
    if (!bins.length) return;
    const maxV = Math.max(1, d3.max(bins));
    const binA = (arc.a2 - arc.a1) / Math.max(1, bins.length);
    bins.forEach((v, i) => {
      if (!v) return;
      const h = 18 * (v / maxV);
      g.append('path').attr('d', d3.arc()({
        innerRadius: rCnvIn2 - h, outerRadius: rCnvIn2,
        startAngle: arc.a1 + i * binA, endAngle: arc.a1 + (i + 1) * binA - 0.001,
      })).attr('transform', `translate(${center},${center})`)
        .attr('fill', CNV_COLORS.del).attr('opacity', 0.8)
        .append('title').text(`${arc.name}: гомозиготные делеции — ${v}`);
    });
  });

  /* ---- track 4: somatic mutation density ---- */
  const densData = overview.mutation_density || {};
  arcs.forEach((arc) => {
    const bins = densData[arc.name] || [];
    if (!bins.length) return;
    const maxV = Math.max(1, d3.max(bins));
    const binA = (arc.a2 - arc.a1) / Math.max(1, bins.length);
    bins.forEach((v, i) => {
      if (!v) return;
      const h = rSnpSpan * (v / maxV);
      g.append('path').attr('d', d3.arc()({
        innerRadius: rSnp1, outerRadius: rSnp1 + h,
        startAngle: arc.a1 + i * binA, endAngle: arc.a1 + (i + 1) * binA - 0.001,
      })).attr('transform', `translate(${center},${center})`)
        .attr('fill', C.warning).attr('opacity', 0.78)
        .append('title').text(`${arc.name}: соматических мутаций в бине — ${v}`);
    });
  });

  /* ---- fusion chords through the centre ---- */
  const fusions = (overview.fusions || []).filter((f) =>
    arcOf(f.chrom_5p) && arcOf(f.chrom_3p));
  fusions.forEach((f) => {
    const a1 = angleOf(f.chrom_5p, f.pos_5p || 0);
    const a2 = angleOf(f.chrom_3p, f.pos_3p || 0);
    if (a1 == null || a2 == null) return;
    const p1 = pt(chordR, a1), p2 = pt(chordR, a2);
    const midA = (a1 + a2) / 2;
    const midR = chordR * (Math.abs(a2 - a1) > Math.PI ? 0.15 : 0.5);
    const mid = pt(midR, midA);
    const path = `M${p1[0]},${p1[1]}Q${mid[0]},${mid[1]} ${p2[0]},${p2[1]}`;
    g.append('path').attr('d', path).attr('fill', 'none')
      .attr('stroke', C.accent)
      .attr('stroke-width', Math.min(4, 1 + Math.log2(1 + (f.count || 1))))
      .attr('opacity', 0.55)
      .append('title').text(`${f.gene_5p}–${f.gene_3p} · слияний: ${f.count || 1}`);
    if (f.is_driver) {
      [p1, p2].forEach((p) => g.append('circle')
        .attr('cx', p[0]).attr('cy', p[1]).attr('r', 2.2)
        .attr('fill', CNV_COLORS.amp).attr('opacity', 0.9));
    }
  });

  /* ---- center label ---- */
  g.append('text').attr('x', center).attr('y', center - 8)
    .attr('text-anchor', 'middle').attr('font-size', 13)
    .attr('fill', C.text).text('GRCh38 · 24 хромосомы');
  g.append('text').attr('x', center).attr('y', center + 10)
    .attr('text-anchor', 'middle').attr('font-size', 11)
    .attr('fill', C.text2).text(`${fmtInt(Math.round(totalLen / 1e6))} Мб · соматический профиль`);

  renderLegend();
}

function renderLegend() {
  const el = document.getElementById('circos-legend');
  if (!el) return;
  const items = [
    ['Плотность мутаций', TRACK_COLORS().warning],
    ['CNV амплификации', CNV_COLORS.amp],
    ['Гомозиготные делеции', CNV_COLORS.del],
    ['Слияния генов (дуги)', TRACK_COLORS().accent],
    ['Центромера', '#8C6D31'],
  ];
  el.innerHTML = items.map(([label, color]) =>
    `<span class="chip"><span class="dot" style="background:${color}"></span>${label}</span>`).join(' ');
}

/* ================= LINEAR CHROMOSOME BROWSER ================= */
/* Compact region view: scale bar, driver genes, CNV bands, variant dots and
 * drag-to-pan along the scale (GUARD-6: `prev` is captured BEFORE panStart
 * is cleared so the shift computation always sees the stored window). */
export function renderLinearBrowser(region, chrom, start, end, chromLength,
                                    hooks = {}) {
  const holder = document.getElementById('linear-browser');
  if (!holder) return;
  holder.innerHTML = '';
  const C = TRACK_COLORS();
  const W = holder.clientWidth || 560, H = 300;
  const span = Math.max(1, end - start);
  const x = (pos) => 46 + (pos - start) / span * (W - 60);
  const svg = d3.select(holder).append('svg')
    .attr('viewBox', `0 0 ${W} ${H}`).attr('width', '100%');
  const root = svg.append('g');   // общий контейнер для drag-to-pan

  /* scale bar */
  root.append('line').attr('x1', 46).attr('x2', W - 14).attr('y1', 16).attr('y2', 16)
    .attr('stroke', C.border);
  for (let i = 0; i <= 4; i++) {
    const pos = start + span * i / 4;
    root.append('text').attr('x', x(pos)).attr('y', 30)
      .attr('text-anchor', 'middle').attr('font-size', 10)
      .attr('fill', C.text2).attr('font-family', 'var(--font-mono)')
      .text(fmtInt(Math.round(pos)));
    root.append('line').attr('x1', x(pos)).attr('x2', x(pos))
      .attr('y1', 12).attr('y2', 16).attr('stroke', C.border);
  }

  /* driver gene bands (two staggered rows) */
  const genes = (region.drivers || []).filter((d) => d.start != null).slice(0, 26);
  genes.forEach((gn, i) => {
    const y = 58 + (i % 4) * 22;
    const x1 = Math.max(46, x(gn.start)), x2 = Math.min(W - 14, x(gn.end || gn.start + 1000));
    if (x2 - x1 < 1) return;
    const color = gn.role === 'oncogene' ? TRACK_COLORS().danger :
      gn.role === 'tsg' ? TRACK_COLORS().accent :
      '#8C6D31';
    root.append('rect').attr('x', x1).attr('y', y - 8)
      .attr('width', Math.max(1, x2 - x1)).attr('height', 16)
      .attr('fill', color).attr('opacity', 0.85).attr('rx', 2)
      .style('cursor', 'pointer')
      .on('click', () => hooks.onGene && hooks.onGene(gn.gene))
      .append('title').text(`${gn.gene} · ${gn.role || ''} · ` +
        `${(gn.pathway || '')} · встречаемость ${gn.prevalence ?? '—'}%`);
    if (x2 - x1 > 30) {
      root.append('text').attr('x', (x1 + x2) / 2).attr('y', y - 11)
        .attr('text-anchor', 'middle').attr('font-size', 8.5)
        .attr('fill', C.text2).attr('font-family', 'var(--font-mono)')
        .attr('pointer-events', 'none')
        .text(gn.gene);
    }
  });

  /* CNV bands */
  (region.cnv || []).filter((c) => c.start).slice(0, 80).forEach((c) => {
    const x1 = Math.max(46, x(c.start)), x2 = Math.min(W - 14, x(c.end || c.start + 1000));
    if (x2 <= x1) return;
    root.append('rect').attr('x', x1).attr('y', 148)
      .attr('width', Math.max(1, x2 - x1)).attr('height', 14)
      .attr('fill', c.cn_state === 'AMP' ? CNV_COLORS.amp : CNV_COLORS.del)
      .attr('opacity', 0.7)
      .append('title').text(`${c.gene || ''} ${c.cn_state} (образец ${c.sample_id})`);
  });

  /* somatic variant dots */
  (region.variants || []).filter((v) => v.pos).slice(0, 160).forEach((v) => {
    root.append('circle').attr('cx', x(v.pos)).attr('cy', 178)
      .attr('r', v.is_driver ? 3.4 : 2)
      .attr('fill', v.is_driver ? TRACK_COLORS().danger : C.text2)
      .attr('opacity', 0.85)
      .style('cursor', 'pointer')
      .on('click', () => hooks.onGene && v.gene && hooks.onGene(v.gene))
      .append('title').text(`${v.gene || '—'} ${v.hgvsp || ''} @ ${fmtInt(v.pos)}` +
        ` · VAF ${v.vaf != null ? v.vaf.toFixed(2) : '—'}`);
  });

  /* region caption */
  root.append('text').attr('x', 46).attr('y', 210)
    .attr('font-size', 10).attr('fill', C.text2)
    .text(`${chrom} · ${fmtInt(start)}–${fmtInt(end)} (${fmtInt(span)} п.н. из ` +
      `${fmtInt(chromLength)}) · драйверных генов: ${genes.length}`);

  /* drag-to-pan по шкале координат. GUARD-6: prev сохраняется ДО обнуления
   * panStart — иначе panStart.start читается уже как null. */
  const px2bp = (W - 60) / span;
  const panOverlay = svg.append('rect')
    .attr('x', 0).attr('y', 0).attr('width', W).attr('height', 40)
    .attr('fill', 'transparent').style('cursor', 'grab');
  let panStart = null;
  panOverlay.on('mousedown', (ev) => {
    ev.stopPropagation();
    panStart = { x: d3.pointer(ev, svg.node())[0], start, end };
    panOverlay.style('cursor', 'grabbing');
  });
  svg.on('mousemove.pan', (ev) => {
    if (!panStart) return;
    const dx = d3.pointer(ev, svg.node())[0] - panStart.x;
    root.attr('transform', `translate(${dx},0)`);
  });
  d3.select(window).on('mouseup.pan', (ev) => {
    if (!panStart) return;
    const dx = d3.pointer(ev, svg.node())[0] - panStart.x;
    panOverlay.style('cursor', 'grab');
    const shift = Math.round(dx / px2bp);
    const prev = panStart;
    panStart = null;
    if (shift === 0) { root.attr('transform', null); return; }
    let ns = prev.start - shift, ne = prev.end - shift;
    ns = Math.max(1, Math.min(ns, chromLength - span));
    ne = Math.min(chromLength, ns + span);
    hooks.onPan && hooks.onPan(chrom, Math.round(ns), Math.round(ne));
  });
}

/* ================= ACTIVE WINDOW HIGHLIGHT ================= */
/* Подсветка активного окна браузера на кольце (вызывается из app.js). */
export function circosJump(holder, info) {
  // info = { chrom, start, end }
  const holder2 = document.getElementById('circos');
  if (!holder2 || !info || !lastOverview) return;
  holder2.querySelectorAll('svg .active-window').forEach((n) => n.remove());
  const chroms = lastOverview.chroms || [];
  const totalLen = chroms.reduce((a, c) => a + c.length, 0) || 1;
  const sizeEl = holder2.querySelector('svg');
  if (!sizeEl) return;
  const vbW = parseFloat(sizeEl.getAttribute('viewBox').split(' ')[2]) || 620;
  const center = vbW / 2;
  const outerR = vbW / 2 - 34;
  const gapAngle = 0.032;
  const usable = 2 * Math.PI - gapAngle * chroms.length;
  let acc = 0;
  let arc = null;
  for (const c of chroms) {
    const a1 = acc + gapAngle / 2;
    acc += (c.length / totalLen) * usable + gapAngle;
    const a2 = a1 + (c.length / totalLen) * usable;
    if (c.name === info.chrom) { arc = { a1, a2, length: c.length }; break; }
  }
  if (!arc) return;
  const w1 = arc.a1 + (info.start / arc.length) * (arc.a2 - arc.a1);
  const w2 = arc.a1 + (Math.min(info.end, arc.length) / arc.length) * (arc.a2 - arc.a1);
  d3.select(sizeEl).append('path').attr('class', 'active-window')
    .attr('d', d3.arc()({
      innerRadius: outerR + 2, outerRadius: outerR + 9,
      startAngle: w1, endAngle: Math.max(w1 + 0.002, w2),
    })).attr('transform', `translate(${center},${center})`)
    .attr('fill', 'none').attr('stroke', TRACK_COLORS().accent)
    .attr('stroke-width', 2).attr('opacity', 0.9)
    .attr('pointer-events', 'none');
}

/* Internal fetch helper kept for compatibility with the original flow. */
export async function renderLinearBrowserFromState() {
  const el = document.getElementById('browser-range');
  if (!el) return;
  const m = el.textContent.match(/([\d,\s]+)\s*–\s*([\d,\s]+)/);
  if (!m) return;
  const start = parseInt(m[1].replace(/,/g, ''), 10);
  const end = parseInt(m[2].replace(/,/g, ''), 10);
  try {
    const data = await api.get(`/api/genome/region?start=${start}&end=${end}`);
    renderLinearBrowser(data, 'chr?', start, end, 100000, {});
  } catch (e) { /* endpoint requires analysis data */ }
}
