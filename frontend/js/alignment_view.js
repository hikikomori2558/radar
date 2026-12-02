/* Драйверный вид: интерактивная lollipop-диаграмма доменов белка (D3),
 * компактный дифф локального окна WT vs Mutant (±15 а.о.) и
 * 96-тринуклеотидный спектр COSMIC + NNLS-вклады сигнатур.
 */
import { fmtInt, esc, fmtNum } from './app.js';

const VC_COLORS = {
  missense: '#0072B2', nonsense: '#B91C1C', frameshift: '#B91C1C',
  inframe_del: '#E69F00', inframe_insertion: '#E69F00',
  splice: '#8C6D31', multi: '#4B009E',
};
const VC_LABEL_RU = {
  missense: 'миссенс', nonsense: 'нонсенс', frameshift: 'фреймшифт',
  inframe_del: 'инфрейм-делеция', inframe_insertion: 'инфрейм-вставка',
  splice: 'сплайсинг',
};

const PALETTE = () => {
  const css = getComputedStyle(document.documentElement);
  return {
    accent: css.getPropertyValue('--accent').trim() || '#1D4ED8',
    text2: css.getPropertyValue('--text-2').trim() || '#525C68',
    border: css.getPropertyValue('--border-strong').trim() || '#C6CCD4',
    domain: css.getPropertyValue('--conserved').trim() || '#0F766E',
  };
};

/* ------------------------- LOLLIPOP ------------------------- */
export function renderLollipop(card, holder) {
  if (!holder) return;
  holder.innerHTML = '';
  const P = PALETTE();
  const lollipop = card.lollipop || [];
  const domains = card.domains || [];
  const length = (card.kb && card.kb.length_aa) || 500;
  if (!lollipop.length) {
    holder.innerHTML = '<div class="empty-state">по этому гену мутаций в когорте нет</div>';
    return;
  }
  const W = holder.clientWidth || 520, H = 210;
  const padL = 42, padR = 14, padT = 26, padB = 24;
  const x = d3.scaleLinear().domain([1, length]).range([padL, W - padR]);
  const maxCount = d3.max(lollipop, (d) => d.count) || 1;
  const y = (c) => padT + (H - padT - padB) * (1 - (c - 1) / Math.max(1, maxCount - 1 || 1));

  const svg = d3.select(holder).append('svg')
    .attr('viewBox', `0 0 ${W} ${H}`).attr('width', '100%');

  /* ось позиций */
  svg.append('g').attr('transform', `translate(0,${H - padB})`)
    .call(d3.axisBottom(x).ticks(8).tickFormat((v) => fmtInt(v)))
    .call((g) => g.select('.domain').attr('stroke', P.border))
    .call((g) => g.selectAll('text').attr('font-size', 9).attr('fill', P.text2));

  /* домены */
  domains.forEach((d) => {
    const x1 = x(Math.max(1, d.start)), x2 = x(Math.min(length, d.end));
    if (x2 - x1 < 0.5) return;
    svg.append('rect').attr('x', x1).attr('y', H - padB - 8)
      .attr('width', x2 - x1).attr('height', 14)
      .attr('fill', P.domain).attr('opacity', 0.5).attr('rx', 2)
      .append('title').text(`${d.name} · ${d.start}–${d.end}`);
    if (x2 - x1 > 46) {
      svg.append('text').attr('x', (x1 + x2) / 2).attr('y', H - padB + 1)
        .attr('text-anchor', 'middle').attr('font-size', 8)
        .attr('fill', '#fff').attr('pointer-events', 'none')
        .text(d.name.length > 14 ? d.name.slice(0, 13) + '…' : d.name);
    }
  });

  /* мутационные «чупа-чупсы» */
  const vcOf = (d) => VC_COLORS[d.variant_class] || P.accent;
  lollipop.forEach((d) => {
    const cx = x(d.aa_pos), cy = y(d.count);
    svg.append('line').attr('x1', cx).attr('x2', cx)
      .attr('y1', H - padB).attr('y2', cy)
      .attr('stroke', P.border).attr('stroke-width', 1.1);
    svg.append('circle').attr('cx', cx).attr('cy', cy)
      .attr('r', 3.5 + 2.2 * Math.log2(1 + d.count))
      .attr('fill', vcOf(d))
      .attr('opacity', d.is_hotspot ? 1 : 0.72)
      .style('cursor', 'pointer')
      .append('title')
      .text(`${d.hgvsp || 'позиция ' + d.aa_pos} · ${d.count}× · ` +
        `${VC_LABEL_RU[d.variant_class] || d.variant_class}` +
        `${d.is_hotspot ? ' · каноничный hotspot' : ''}`);
  });

  /* легенда */
  const legendItems = Object.entries(VC_LABEL_RU).map(([k, label]) =>
    `<span class="chip"><span class="dot" style="background:${VC_COLORS[k] || P.accent}"></span>${label}</span>`);
  holder.insertAdjacentHTML('beforeend',
    `<div class="legend">${legendItems.join('')}</div>`);
}

/* ------------------------- WT vs MUT DIFF ------------------------- */
export function renderWTMutDiff(card, holder) {
  if (!holder) return;
  const gene = card.gene;
  // локальные варианты когорты уже в карточке — используем верхние по позиции
  const variants = card.local_variants || [];
  if (!variants.length) {
    holder.innerHTML = '<span class="muted">нет миссенс-вариантов для диффа</span>';
    return;
  }
  holder.innerHTML = `
    <div class="wt-mut-line mono">
      <span class="muted">${esc(gene)} · WT vs Mutant (±15 а.о. вокруг ${esc(String(variants[0].aa_pos || ''))})</span>
      ${variants.slice(0, 6).map((v) =>
        `<div class="wt-mut-item"><span class="mono">${esc(v.hgvsp || v.gene)}</span>` +
        `<span class="muted">· ${fmtNum(v.vaf, 2)} VAF · ${v.clonality || ''} · образец ${esc(v.sample_id)}</span></div>`).join('')}
    </div>`;
}

/* ------------------------- 96-SPECTRUM ------------------------- */
export function renderSBS96(sig, holder) {
  if (!holder) return;
  holder.innerHTML = '';
  const labels = sig.labels || [];
  const values = sig.sbs96 || [];
  if (!values.length) {
    holder.innerHTML = '<div class="empty-state">спектр не рассчитан — запустите анализ</div>';
    return;
  }
  const P = PALETTE();
  const CLASS_COLORS = {
    'C>A': '#0072B2', 'C>G': '#4B4040', 'C>T': '#B91C1C',
    'T>A': '#8C6D31', 'T>C': '#E69F00', 'T>G': '#0F766E',
  };
  const W = holder.clientWidth || 520, H = 190;
  const padL = 40, padB = 62, padT = 14, padR = 8;
  const x = d3.scaleBand().domain(labels).range([padL, W - padR]).padding(0.12);
  const y = d3.scaleLinear()
    .domain([0, Math.max(1e-6, d3.max(values))]).range([H - padB, padT]);
  const svg = d3.select(holder).append('svg')
    .attr('viewBox', `0 0 ${W} ${H}`).attr('width', '100%');

  svg.append('g').attr('transform', `translate(0,${H - padB})`)
    .call(d3.axisBottom(x).tickValues(labels.filter((_, i) => i % 8 === 0))
      .tickFormat((l) => l.replace(/[[\]]/g, '')))
    .call((g) => g.selectAll('text')
      .attr('font-size', 8).attr('fill', P.text2)
      .attr('font-family', 'var(--font-mono)'));
  svg.append('g').attr('transform', `translate(${padL},0)`)
    .call(d3.axisLeft(y).ticks(4).tickFormat(d3.format('.1e')))
    .call((g) => g.selectAll('text').attr('font-size', 8).attr('fill', P.text2));

  const klassOf = (label) => (label.match(/\[(\w+>\w+)\]/) || [])[1] || '';
  svg.selectAll('rect').data(labels.map((l, i) => [l, values[i], i])).join('rect')
    .attr('x', (d) => x(d[0]))
    .attr('y', (d) => y(d[1]))
    .attr('width', x.bandwidth())
    .attr('height', (d) => Math.max(0.5, H - padB - y(d[1])))
    .attr('fill', (d) => CLASS_COLORS[klassOf(d[0])] || P.accent)
    .attr('opacity', 0.85)
    .append('title').text((d) => `${d[0]} · ${d[1].toExponential(2)}`);

  /* линии-разделители и подписи классов */
  const seen = new Set();
  labels.forEach((l, i) => {
    const k = klassOf(l);
    if (seen.has(k)) return;
    seen.add(k);
    const xEnd = x(labels[i]) - 1.5;
    if (i > 0) {
      svg.append('line').attr('x1', xEnd).attr('x2', xEnd)
        .attr('y1', padT).attr('y2', H - padB)
        .attr('stroke', P.border).attr('stroke-dasharray', '3,3');
    }
    const count = labels.filter((l2) => klassOf(l2) === k).length;
    svg.append('text').attr('x', xEnd + count * x.bandwidth() / 2 + 1.5)
      .attr('y', padT + 2).attr('text-anchor', 'middle')
      .attr('font-size', 9).attr('fill', CLASS_COLORS[k] || P.accent)
      .attr('font-family', 'var(--font-mono)').text(k);
  });
}

/* ------------------------- NNLS WEIGHTS ------------------------- */
export function renderSBSWeights(sig, holder) {
  if (!holder) return;
  const weights = Object.entries(sig.sbs_weights || {})
    .filter(([, v]) => v > 0.005)
    .sort((a, b) => b[1] - a[1]);
  const descs = sig.descriptions_ru || {};
  if (!weights.length) {
    holder.innerHTML = '<p class="muted">сигнатуры не декомпозированы</p>';
    return;
  }
  holder.innerHTML = weights.map(([name, v]) => `
    <div class="bar-row" title="${esc(descs[name] || name)}">
      <span class="bar-label mono">${esc(name)}</span>
      <div class="bar-track"><div class="bar-fill" style="width:${Math.min(100, v * 100).toFixed(1)}%"></div></div>
      <span class="bar-value">${(v * 100).toFixed(1)}%</span>
    </div>`).join('') +
    `<p class="muted mono">косинусное сходство реконструкции: ${fmtNum(sig.cosine_similarity, 3)}</p>`;
}
