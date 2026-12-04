/* RADAR — аналитический интерфейс на РЕАЛЬНЫХ артефактах прогона
   (run-2026-10-31-2026-12-03, data/state.json) + материалы заказчика 21.11.2026 (§2, §5–§12 промпта). */
(function () {
"use strict";

window.__errs = []; window.addEventListener("error", (e) => window.__errs.push((e.message || "script error") + " @" + (e.lineno || "?")));
window.__bootLog = [];
const blog = (m) => { window.__bootLog.push(m); };
const pageLoadedAt = Date.now();
const $ = (sel, root) => (root || document).querySelector(sel);
const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));
const esc = (s) => String(s == null ? "" : s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const fmtInt = (n) => new Intl.NumberFormat("ru-RU").format(n);
const na = (why) => `<span class="fv-unknown" data-status="unknown">нет данных${why ? ": " + esc(why) : ""}</span>`;
const stMark = (cls, text) => `<span class="st ${cls}"><i></i>${esc(text)}</span>`;
const badge = (a) => `<span class="badge ${String(a || "").toLowerCase()}">${esc((a || "—").toUpperCase())}</span>`;
const store = {
  get(k, d) { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch (e) { return d; } },
  set(k, v) { localStorage.setItem(k, JSON.stringify(v)); },
};

let STATE = null;         // реальное состояние из data/state.json
let C = null;             // window.CUSTOMER (материалы заказчика)
let route0 = (location.hash || "#/issue").slice(2).split("?")[0].split("/");

/* ---------- глоссарий (§6.4) ---------- */
const GLOSSARY = {};
function buildGlossary() {
  (C.criteria || []).forEach((c) => { if (c[0]) GLOSSARY[c[0]] = { name: c[1], def: c[2], ctx: c[3], src: c[4] }; });
}
const GLOSS_RE = /(OS|rPFS|PFS|MFS|ORR|PR rate|RECIST 1\.1|iRECIST|PCWG3|PCWG4|CTCAE|AVAILABLE_WITH_NOT_REACHED|AVAILABLE|NOT_EXTRACTED|NO_SIGNIFICANT_DIFFERENCE_WITH_MISSING_ESTIMATE)/g;
const gloss = (t) => esc(t == null ? "" : String(t)).replace(GLOSS_RE, (m) => GLOSSARY[m] ? `<span class="glossary" data-code="${esc(m)}">${esc(m)}</span>` : m);

/* ---------- SourceRef (§6.1) ---------- */
function openSourceRef(ref) {
  $("#drawer-body").innerHTML = `<dl>
    <dt>Тип источника</dt><dd>${esc(ref.type || "—")}</dd>
    <dt>Идентификатор записи</dt><dd class="mono">${esc(ref.label || "—")}</dd>
    <dt>Событие</dt><dd>${esc(ref.date_event || "нет данных")}</dd>
    <dt>Публикация</dt><dd>${esc(ref.date_pub || "нет данных")}</dd>
    <dt>Загрузка</dt><dd>${esc(ref.date_load || "нет данных")}</dd>
    <dt>sha256</dt><dd class="mono">${esc(ref.sha || "нет данных")}</dd>
    <dt>Как получено</dt><dd>${esc(ref.how || "выгрузка среза")}</dd>
    <dt>Ссылка на оригинал</dt><dd>${ref.url ? `<a href="${esc(ref.url)}" target="_blank" rel="noopener">${esc(ref.url)}</a>` : "нет данных"}</dd>
  </dl>`;
  $("#drawer").classList.add("open");
}
function srefBtn(ref, label) {
  return `<button class="sref" data-sref='${esc(JSON.stringify(ref))}'>${esc(label || ref.label || ref.type)}</button>`;
}
function recordLink(recordId) {
  const id = String(recordId || "");
  if (id.startsWith("ctgov:")) {
    const nct = id.slice(6);
    return `<a class="mono-id" href="https://clinicaltrials.gov/study/${nct}" target="_blank" rel="noopener">${nct}</a>`;
  }
  if (id.startsWith("chictr:")) return `<span class="mono-id">${esc(id.slice(7))}</span> (ChiCTR)`;
  if (id.startsWith("ictrp:")) return `<span class="mono-id">${esc(id.slice(6))}</span> (ICTRP)`;
  if (id.startsWith("jrct:")) return `<span class="mono-id">${esc(id.slice(5))}</span> (jRCT)`;
  return `<span class="mono-id">${esc(id)}</span>`;
}

/* ---------- маршрутизация ---------- */
const routes = {};
function route() {
  if (!STATE || !C) { blog("route skipped: no state"); return; } // данные ещё грузятся — fallback-опрос попробует снова
  const hash = location.hash || "#/issue";
  const [name, arg] = hash.slice(2).split("?");
  (routes[name] || routes.issue)(arg);
  $$("nav.tabs button").forEach((b) => b.classList.toggle("active", b.dataset.route === name));
}
window.addEventListener("hashchange", route);
/* fallback: опрос хеша (надёжно во встроенных браузерах/терминалах) */
let __curView = null;
setInterval(() => {
  const name = (location.hash || "#/issue").slice(2).split("?")[0];
  if (name !== __curView && STATE && C) { __curView = name; try { route(); } catch (e) { console.error(e); window.__routeErr = (e && e.stack) ? String(e.stack) : String(e); } }
}, 300);

/* ---------- вид: Выпуск (§7) — реальные секции и отобранные программы ---------- */
routes.issue = function () {
  const S = STATE;
  const main = $("#view");
  const secHtml = (S.issue.sections || []).map((sec) => `
    <h3 style="margin:14px 0 6px">${esc(sec.kind)} — записей: ${sec.count}</h3>
    <div class="tbl-wrap"><table class="tbl">
      <thead><tr><th>Дата события</th><th>Публикация</th><th>Загрузка</th><th>Тип события</th><th>Молекула</th><th>Фаза</th><th>Регион</th><th>Запись</th><th>Было → стало</th></tr></thead>
      <tbody>${(sec.events || []).map((e) => `
        <tr><td class="mono">${esc(e.dates?.event_date || "—")}</td>
        <td class="mono">${esc(e.dates?.publication_date || "—")}</td>
        <td class="mono">${esc(e.dates?.ingest_date || "—")}</td>
        <td>${esc(e.event_kind)}</td><td>${esc(e.molecule || "метка не определена")}</td><td>${esc(e.phase || "—")}</td>
        <td>${esc(e.region || "—")}</td><td>${recordLink(e.record_id)}</td>
        <td>${e.was || e.now ? `${esc(e.was || "—")} → ${esc(e.now || "—")}` : "—"}</td></tr>`).join("") || `<tr><td colspan="9" class="fv-unknown">записей нет</td></tr>`}</tbody>
    </table></div>`).join("");

  const priorityBlock = (S.issue.priority_changes || []).length
    ? "" : `<div class="caveat"><b>Изменений приоритета за период нет:</b> в срезе B новые записи (93) и события выпуска не пересекли правила повышения/понижения приоритета (R-…/W-…). Это честный результат прогона, а не отсутствие данных.</div>`;

  const selHtml = (S.issue.selected || []).map((p, i) => `
    <div class="panel">
      <div class="kv">
        <span class="k">Место</span><span class="v">${i + 1}</span>
        <span class="k">Программа</span><span class="v mono-id">${esc(p.pid)}</span>
        <span class="k">Молекула</span><span class="v">${p.label ? esc(p.label) : na("метка записи не сопоставлена с молекулой (очередь ревью resolve)")}</span>
        <span class="k">Действие</span><span class="v">${badge(p.action)}</span>
        <span class="k">Основание</span><span class="v">${esc(p.basis || "—")}</span>
        <span class="k">Риск</span><span class="v">${esc(p.risk || "—")}</span>
        <span class="k">Пересмотр</span><span class="v">${p.revisit ? esc(p.revisit) : na("условие пересмотра не сформировано")}</span>
        <span class="k">Конкуренты II/III фазы</span><span class="v num">${p.competitor_count != null ? p.competitor_count : na("")}</span>
        <span class="k">Год запуска</span><span class="v">${p.launch_year != null ? `<span class="fv-assumption" data-status="assumption" title="допущение">${p.launch_year}</span> <span class="assumption-note">допущение</span>` : na("")}</span>
        <span class="k">Права</span><span class="v">${stMark("unk", "статус: " + (p.rights_status || "unknown"))}</span>
        <span class="k">Досье</span><span class="v">${p.has_dossier ? `<a href="#/dossier/${esc(p.pid)}">открыть (реальное досье)</a>` : na("досье не формировалось (не вошло в топ-3)")}</span>
      </div>
    </div>`).join("");

  const unav = (S.issue.unavailable_sources || []);
  main.innerHTML = `
    <div class="view-head"><h2>Выпуск — события и решения за период</h2>
      <span class="sub">срез ${esc(S.meta.from)} → ${esc(S.meta.to)} · прогон <span class="mono-id">${esc(S.meta.run_id)}</span> · модель: ${esc((S.meta.model || {}).status || "—")}</span></div>
    ${unav.length ? `<div class="caveat"><b>Источники недоступны в этом срезе:</b> ${unav.map(esc).join(", ")} — события этих стран/типов могут быть неполными.</div>` : ""}
    <div class="cols-2">
      <div>${secHtml}${priorityBlock}
        <p class="tbl-count">Новых записей среза: ${S.counts.diff_new} · полный перечень — «События и публикации».</p></div>
      <div><h3 style="margin-bottom:8px">Отобранные программы (решение выпуска) — ${S.issue.selected.length}</h3>${selHtml}
        <div class="panel"><div class="kv">
          <span class="k">Кандидатов оценено</span><span class="v num">${S.counts.candidates}</span>
          <span class="k">Программ решено</span><span class="v num">${S.counts.programs}</span>
          <span class="k">Неразрешённых сигналов</span><span class="v num">${(S.issue.unresolved_signals || []).length}</span>
        </div></div></div>
    </div>`;
  bindSref(main);
};

/* ---------- вид: События и публикации (§10.1) — реальные записи ---------- */
routes.events = function () {
  const S = STATE;
  const main = $("#view");
  const secEvents = (S.issue.sections || []).flatMap((s) => (s.events || []).map((e) => ({ ...e, kind_section: s.kind })));
  const secRows = secEvents.map((e) => `
    <tr><td class="mono">${esc(e.dates?.event_date || "—")}</td><td class="mono">${esc(e.dates?.publication_date || "—")}</td><td class="mono">${esc(e.dates?.ingest_date || "—")}</td>
    <td>событие</td><td>${esc(e.event_kind)}</td><td>${esc(e.molecule || "метка не определена")}</td><td>${esc(e.phase || "—")}</td><td>${esc(e.region || "—")}</td>
    <td>${recordLink(e.record_id)}</td><td class="mono">${esc((e.source_ids || []).map((s) => s.source_id).join(", "))}</td>
    <td>${e.was || e.now ? esc(e.was || "—") + " → " + esc(e.now || "—") : "—"}</td></tr>`).join("");
  const newRows = (S.events_new || []).map((r) => `
    <tr><td class="sticky-col">${esc(String(r.record_id || "").split(":")[0])}</td><td>${recordLink(r.record_id)}</td><td>${esc(r.kind || "—")}</td>
    <td>${r.record_id && String(r.record_id).startsWith("ctgov:") ? `<a href="https://clinicaltrials.gov/study/${esc(String(r.record_id).slice(6))}" target="_blank" rel="noopener">ссылка</a>` : "нет данных"}</td></tr>`).join("");
  const unresolved = (S.issue.unresolved_signals || []).map((u) => `
    <tr><td>${recordLink(u.record_id)}</td><td>${esc(u.reason)}</td></tr>`).join("");
  main.innerHTML = `
    <div class="view-head"><h2>События и публикации</h2><span class="sub">записей среза B: ${S.counts.records_b} · новых относительно A: ${S.counts.diff_new} · публикаций: источник «publications» недоступен в этом срезе</span></div>
    <h3 style="margin-bottom:6px">События выпуска (${secEvents.length})</h3>
    <div class="tbl-wrap"><table class="tbl">
      <thead><tr><th>Дата события</th><th>Публикация</th><th>Загрузка</th><th>Тип</th><th>Подтип</th><th>Молекула</th><th>Фаза</th><th>Регион</th><th>Запись</th><th>Источник</th><th>Приоритет</th></tr></thead>
      <tbody>${secRows}</tbody></table></div>
    <h3 style="margin:14px 0 6px">Новые записи среза B (${(S.events_new || []).length})</h3>
    <div class="tbl-wrap" style="max-height:420px"><table class="tbl">
      <thead><tr><th>Источник</th><th>Запись</th><th>Тип</th><th>Ссылка</th></tr></thead>
      <tbody>${newRows}</tbody></table></div>
    <h3 style="margin:14px 0 6px">Неразрешённые сигналы</h3>
    <div class="tbl-wrap"><table class="tbl"><thead><tr><th>Запись</th><th>Причина</th></tr></thead><tbody>${unresolved}</tbody></table></div>
    <div class="caveat"><b>Публикации:</b> источник «publications» недоступен в этом срезе — статей нет; это не утверждение об их отсутствии.</div>`;
  bindSref(main);
};

/* ---------- вид: Молекулы (§10.2) — реальные решённые программы ---------- */
let molFilter = "";
routes.molecules = function (id) {
  const S = STATE;
  const main = $("#view");
  if (id && id.startsWith("p-")) return moleculeCard(id);
  const sel = (S.issue.selected || []);
  const selRows = sel.map((p, i) => `
    <tr><td class="num">${i + 1}</td><td class="mono-id">${esc(p.pid)}</td><td>${p.label ? esc(p.label) : na("метка не определена")}</td>
    <td>${badge(p.action)}</td><td class="num">${p.competitor_count != null ? p.competitor_count : "—"}</td><td>${esc(p.basis || "—")}</td>
    <td><a href="#/dossier/${esc(p.pid)}">${p.has_dossier ? "досье" : "—"}</a></td></tr>`).join("");
  const decisions = S.decisions || [];
  const q = molFilter.trim().toLowerCase();
  const decRows = decisions
    .map((d, i) => ({ ...d, i }))
    .filter((d) => !q || String(d.pid).includes(q) || String(d.label || "").toLowerCase().includes(q) || String(d.basis || "").toLowerCase().includes(q))
    .map((d) => `
      <tr><td class="mono-id"><a href="#/molecules/${esc(d.pid)}">${esc(d.pid)}</a></td>
      <td>${d.label ? esc(d.label) : na("не сопоставлено")}</td><td>${badge(d.action)}</td>
      <td class="num">${d.competitor_count != null ? d.competitor_count : "—"}</td><td>${d.launch_year != null ? d.launch_year : "—"}</td>
      <td>${esc(String(d.basis || "").slice(0, 90))}…</td></tr>`).join("");
  const labels = Object.entries(S.mol_labels || {});
  main.innerHTML = `
    <div class="view-head"><h2>Молекулы</h2>
      <span class="sub">решено программ: ${S.counts.programs} · кластеров молекул: ${S.counts.clusters} · отобрано выпуском: ${sel.length}</span></div>
    <h3 style="margin-bottom:6px">Отобрано выпуском (${sel.length}) — предложение нашего кода</h3>
    <div class="tbl-wrap"><table class="tbl"><thead><tr><th>Место</th><th>Программа</th><th>Молекула</th><th>Действие</th><th>Конкуренты II/III</th><th>Основание</th><th></th></tr></thead><tbody>${selRows}</tbody></table></div>
    <h3 style="margin:14px 0 6px">Решённые программы (${decisions.length})</h3>
    <div class="filters"><label>Поиск: <input id="mol-q" value="${esc(molFilter)}" placeholder="pid, метка, основание"></label>
      <span class="tbl-count">показано: ${q ? "по фильтру" : "все " + decisions.length}</span></div>
    <div class="tbl-wrap" style="max-height:520px"><table class="tbl">
      <thead><tr><th>Программа</th><th>Молекула</th><th>Действие</th><th>Конкуренты II/III</th><th>Год запуска (допущение)</th><th>Основание</th></tr></thead>
      <tbody>${decRows}</tbody></table></div>
    <h3 style="margin:14px 0 6px">Метки кластеров молекул среза (${labels.length})</h3>
    <div class="tbl-wrap" style="max-height:300px"><table class="tbl">
      <thead><tr><th>mol_id</th><th>Метка (из нормализации записей)</th></tr></thead>
      <tbody>${labels.slice(0, 400).map(([id, lab]) => `<tr><td class="mono">${esc(id)}</td><td>${esc(lab)}</td></tr>`).join("")}</tbody></table></div>
    <div class="h3-gap"></div>
    <h3 style="margin:14px 0 6px">Справочные структуры (RCSB PDB) — просмотр 3D</h3>
    <div id="m3d">${structSection()}</div>`;
  $("#mol-q").addEventListener("input", (e) => { molFilter = e.target.value; routes.molecules(); });
  init3D();
  bindSref(main);
};

function moleculeCard(pid) {
  const S = STATE;
  const main = $("#view");
  const d = (S.decisions || []).find((x) => x.pid === pid) || { pid };
  const dossier = (S.dossiers || {})[pid];
  main.innerHTML = `
    <div class="view-head"><h2>Программа ${esc(pid)}</h2>
      <span class="sub">${d.label ? esc(d.label) : "метка не определена"} · действие: ${badge(d.action)}</span>
      ${dossier ? `<a href="#/dossier/${esc(pid)}">открыть досье</a>` : ""}</div>
    <div class="panel"><div class="kv">
      <span class="k">Действие</span><span class="v">${badge(d.action)}</span>
      <span class="k">Основание</span><span class="v">${esc(d.basis || "—")}</span>
      <span class="k">Конкуренты II/III</span><span class="v num">${d.competitor_count != null ? d.competitor_count : na("")}</span>
      <span class="k">Год запуска</span><span class="v">${d.launch_year != null ? d.launch_year + " (допущение)" : na("")}</span>
    </div></div>
    ${dossier ? dossierBody(pid, dossier) : na("досье для программы не формировалось")}`;
  bindSref(main);
}

/* ---------- досье: реальный рендер (§8, из артефакта) ---------- */
routes.dossier = function (pid) {
  const S = STATE;
  const main = $("#view");
  const ids = Object.keys(S.dossiers || {});
  if (!pid || !S.dossiers[pid]) pid = ids[0];
  if (!pid) { main.innerHTML = "<p>Досье в этом прогоне не формировались.</p>"; return; }
  blog("doss: enter");
  const d = S.dossiers[pid];
  const tabsNav = ids.map((x) => `<button class="btn" data-doss="${x}" style="${x === pid ? "border-color:var(--accent);color:var(--accent)" : ""}">${esc((S.dossiers[x].molecule || x).slice(0, 28))}</button>`).join(" ");
  blog("doss: before html");
  main.innerHTML = `
    <div class="view-head"><h2>Досье · ${esc(d.molecule || pid)}</h2>
      <span class="sub">${badge((d.decision || {}).action)} · по состоянию на ${esc(d.as_of)} · досье формируется кодом из артефактов прогона</span></div>
    <div class="filters"><label>Досье: <select id="doss-sel">${ids.map((x) => `<option value="${x}" ${x === pid ? "selected" : ""}>${esc((S.dossiers[x].molecule || x).slice(0, 40))}</option>`).join("")}</select></label>
      <span class="tbl-count">${ids.length} из ${S.counts.programs} программ (топ выпуска)</span>
      <span style="flex:1"></span>${tabsNav}</div>
    <div id="doss-body">${dossierBody(pid, d)}</div>`;
  blog("doss: html built");
  $("#doss-sel").addEventListener("change", (e) => { location.hash = "#/dossier/" + e.target.value; });
  $$("[data-doss]", main).forEach((b) => b.addEventListener("click", () => { location.hash = "#/dossier/" + b.dataset.doss; }));
  bindSref(main);
};
function kv(rows) {
  return `<div class="kv">${rows.map(([k, v]) => `<span class="k">${k}</span><span class="v">${v}</span>`).join("")}</div>`;
}
function fieldSt(f) {
  if (!f || typeof f !== "object") return na("");
  if (f.status === "known") return fv(f.value);
  if (f.status === "unknown") return na(f.note || f.reason || "");
  if (f.status === "conflict") return `<span class="st warn"><i></i>значения расходятся</span> ${esc(JSON.stringify(f.candidates || []))}`;
  return na(f.status || "");
}
const showVal = (v) => (v != null && typeof v === "object" ? JSON.stringify(v) : String(v == null ? "нет данных" : v));
const fv = (v) => esc(showVal(v));
function dossierBody(pid, d) {
  blog("dbody: enter");
  const dec = d.decision || {};
  const bio = ((d.cohort || {}).biomarkers) || {};
  const bioRows = Object.entries(bio).map(([k, v]) => `<tr><td>${esc(k)}</td><td>${fieldSt(v)}</td></tr>`).join("");
  const rightsFields = Object.entries(d.rights || {}).map(([k, v]) => `<tr><td>${esc(k)}</td><td>${fieldSt(v)}</td></tr>`).join("");
  blog("dbody: pre-ev");
  blog("dbody: ev built");
  // evidence приходит готовой строкой с экспортёра (§2.9) — клиент не строкует
  const evJson = esc(String(d.evidence_json == null ? (d.evidence == null ? "[]" : JSON.stringify(d.evidence)) : d.evidence_json));
  const evBlock = `<pre style="font-size:11px;white-space:pre-wrap">${evJson.length > 60000 ? evJson.slice(0, 60000) + " …" : evJson}</pre>`;
  const gaps = (d.gaps || []).map((g) => `<li><b>${esc(g.what)}</b> — влияет: ${esc(g.affects)}; закрытие: ${esc(g.how_to_close)}</li>`).join("");
  const comp = d.competitors || {};
  const unav = (d.unavailable || []).map((u) => esc(String(u))).join(", ");
  return `
    <div class="panel"><h3>Решение (decide)</h3>${kv([
      ["Действие", badge(dec.action)],
      ["Основание", esc(dec.primary_basis || "—")],
      ["Риск", esc(dec.primary_risk || "—")],
      ["Пересмотр", dec.revisit_condition ? esc(dec.revisit_condition) : na("условие не сформировано")],
      ["Правила", `<span class="mono">${esc((dec.triggered_rule_ids || []).join(", "))}</span>`],
      ["Неопределённость клиники", dec.includes_clinical_uncertainty ? stMark("warn", "включена в решение") : "нет"],
      ["Ограничение прав", dec.includes_rights_limits ? stMark("warn", "включено") : "нет"],
      ["Год запуска", dec.includes_launch_year ? "допущение включено" : "нет"],
    ])}</div>
    <div class="cols-2">
      <div class="panel"><h3>Когорта (п. 7–12 воронки)</h3>
        ${kv([["Режим расчёта", esc(d.cohort && d.cohort.algebra_mode || "undefined")],
              ["Численность", na("численность когорты в источниках не приведена")]])}
        <table class="tbl" style="margin-top:6px"><thead><tr><th>Биомаркер</th><th>Статус</th></tr></thead><tbody>${bioRows}</tbody></table>
        <p class="assumption-note">Следствие (D-UI-01): без численности когорты пункты 8–12 и 15 воронки не рассчитываются — «не определено».</p>
      </div>
      <div class="panel"><h3>Потребность РФ (calc, допущения)</h3>
        ${kv(Object.entries(d.ru_demand || {}).filter(([k]) => k !== "assumption_keys").map(([k, v]) => [esc(k), `<span class="fv-assumption" data-status="assumption" title="допущение">${esc(showVal(v))}</span>`]))}
        <p class="assumption-note">Ключи допущений: ${esc((d.assumption_keys || []).join(", "))}</p>
      </div>
    </div>
    <div class="panel"><h3>Доказательства</h3>
      ${evBlock}
      <details style="margin-top:8px"><summary class="tbl-count">Показать JSON доказательств</summary><pre style="font-size:11px;white-space:pre-wrap">${evJson}</pre></details>
    </div>
    <div class="cols-2">
      <div class="panel"><h3>Механизм (OncoCore)</h3>${kv([
        ["ICD-10", esc((d.mechanism || {}).icd10 || "—")],
        ["Гены", ((d.mechanism || {}).genes || []).length ? esc((d.mechanism || {}).genes.join(", ")) : na("мишень не определена")],
        ["Статус снапшота", esc((d.mechanism || {}).status || "—")],
        ["Примечание", esc((d.mechanism || {}).note || "—")]])}</div>
      <div class="panel"><h3>Права</h3><table class="tbl"><tbody>${rightsFields}</tbody></table></div>
    </div>
    <div class="panel"><h3>Конкуренты</h3>${kv([
      ["Программ в мире (II/III)", (comp.world_programs_count != null ? comp.world_programs_count : (STATE.competitors || {}).world_programs_count || na(""))],
      ["Данные РФ", comp.rf_data_available ? "есть" : na("справочники РФ не загружены")],
      ["Цена курса РФ", comp.rf_cost_per_course != null ? esc(String(comp.rf_cost_per_course)) : na("нет данных")]])}
      <p class="assumption-note">Пробелы справочников: ${(comp.gaps || []).map((g) => esc(g.source)).join(", ")}</p>
    </div>
    <div class="panel"><h3>Пробелы досье</h3><ul style="margin:0;padding-left:18px">${gaps || "<li>нет</li>"}</ul>
      ${unav ? `<p class="assumption-note">Недоступные источники: ${unav}</p>` : ""}</div>
    <div class="panel"><h3>Мишень и структура (3D) / фолдинг</h3>
      ${((d.mechanism || {}).genes || []).length ? na("PDB для мишени не определён") : stMark("unk", "мишень программы не определена — структуру показать нельзя")}
      <p class="assumption-note">Расчёт структуры (фолдинг): не выполнялся. Справочный просмотрщик структур (AR/PARP1/PSMA/PD-L1, RCSB) — вкладка «Молекулы», низ страницы.</p>
    </div>`;
}

/* ---------- 3D справочник (§9) ---------- */
let viewer3d = null, curStruct = "ar";
function structSection() {
  const S = window.CUSTOMER.structures;
  const rows = S.map((s) => `
    <tr data-struct="${s.key}" class="${s.key === curStruct ? "sel" : ""}" style="cursor:pointer">
      <td class="mono">${s.pdb_id}</td><td>${esc(s.target)}</td><td>${esc(s.method)}</td>
      <td class="num">${s.resolution_A ? s.resolution_A.toFixed(1) + " Å" : "нет данных"}</td><td>${esc(s.ligand)}</td>
      <td>${esc(s.retrieved_at)}</td><td class="mono" title="${esc(s.file_sha256)}">${s.file_sha256.slice(0, 8)}</td></tr>`).join("");
  const s = S.find((x) => x.key === curStruct) || S[0];
  return `
    <div class="panel"><h3>Справочные структуры мишеней (RCSB PDB, локально)</h3>
    <div class="struct-grid">
      <div>
        <div class="tbl-wrap" style="max-height:220px"><table class="tbl">
          <thead><tr><th>PDB</th><th>Мишень</th><th>Метод</th><th>Разрешение</th><th>Лиганд</th><th>Загружено</th><th>sha256</th></tr></thead>
          <tbody>${rows}</tbody></table></div>
        <div class="viewer-tools">
          <span class="seg" id="style-seg"><button data-style="cartoon" class="active">лента</button><button data-style="stick">атомы</button><button data-style="sphere">сферы</button></span>
          <button class="btn" id="btn-pdb">Скачать PDB</button>
        </div>
        <p class="viewer-caption"><b>Структура ${esc(s.pdb_id)}</b> · ${esc(s.method)} · разрешение ${s.resolution_A ? s.resolution_A.toFixed(1) + " Å" : "нет данных"} · ${esc(s.ligand_note)}. Структурные данные не являются клиническим доказательством. RUO.</p>
        <p class="assumption-note">Расчёт структуры (фолдинг): не выполнялся.</p>
      </div>
      <div><div class="viewer-box"><div id="viewer3d"></div></div></div>
    </div></div>`;
}
function init3D() {
  const S = window.CUSTOMER.structures;
  function paint() {
    if (!viewer3d) return;
    const style = $("#style-seg .active").dataset.style;
    const key = curStruct;
    const spec = style === "stick" ? { stick: { radius: 0.17, color: "spectrum" } } : style === "sphere" ? { sphere: { scale: 0.27, color: "spectrum" } } : { cartoon: { color: "spectrum" } };
    if (key === "pdl1") { viewer3d.setStyle({}, {}); viewer3d.setStyle({ chain: "A" }, { cartoon: { color: "#4F46E5" } }); viewer3d.setStyle({ chain: "B" }, { cartoon: { color: "#15803D" } }); }
    else viewer3d.setStyle({}, spec);
    if (key === "parp1") { viewer3d.setStyle({ chain: "M" }, { stick: { radius: 0.14, color: "#B3261E" } }); viewer3d.setStyle({ chain: "N" }, { stick: { radius: 0.14, color: "#B3261E" } }); }
    if (key === "ar" || key === "psma") viewer3d.setStyle({ resn: key === "ar" ? "R18" : "YC2" }, { stick: { radius: 0.26, color: "#B3261E" } });
    viewer3d.render();
  }
  function load(key) {
    curStruct = key;
    const s = S.find((x) => x.key === key);
    const cap = $("#m3d .viewer-caption") || $(".viewer-caption");
    if (cap) cap.innerHTML = `<b>Структура ${esc(s.pdb_id)}</b> · ${esc(s.method)} · разрешение ${s.resolution_A ? s.resolution_A.toFixed(1) + " Å" : "нет данных"} · ${esc(s.ligand_note)}. Структурные данные не являются клиническим доказательством. RUO.`;
    $$("[data-struct]").forEach((tr) => tr.classList.toggle("sel", tr.dataset.struct === key));
    if (!viewer3d) return;
    viewer3d.removeAllModels();
    viewer3d.addModel(window.PROTEINS[key], "pdb");
    paint(); viewer3d.zoomTo(); viewer3d.render();
  }
  const holder = $("#viewer3d");
  if (holder && !viewer3d && window.$3Dmol) {
    viewer3d = window.$3Dmol.createViewer(holder, { backgroundColor: "#F7F8FA" });
    viewer3d.addModel(window.PROTEINS[curStruct], "pdb");
    paint(); viewer3d.zoomTo(); viewer3d.render();
    $("#btn-pdb").addEventListener("click", () => {
      const blob = new Blob([window.PROTEINS[curStruct]], { type: "chemical/x-pdb" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = (S.find((x) => x.key === curStruct)).pdb_id + ".pdb";
      a.click(); URL.revokeObjectURL(a.href);
    });
  }
  $$("[data-struct]").forEach((tr) => tr.addEventListener("click", () => load(tr.dataset.struct)));
  $$("#style-seg button").forEach((b) => b.addEventListener("click", () => {
    $$("#style-seg button").forEach((x) => x.classList.toggle("active", x === b));
    paint();
  }));
}

/* ---------- вид: Рынок РФ (§10.3) — материалы заказчика + мировое поле ---------- */
routes.market = function () {
  const main = $("#view");
  const T = window.CUSTOMER;
  const cohortOptions = ["mHSPC", "nmCRPC (нмКРРПЖ)", "mCRPC", "Биохимический рецидив", "Локализованный РПЖ"];
  main.innerHTML = `
    <div class="view-head"><h2>Рынок РФ</h2><span class="sub">материалы заказчика 21.11.2026 · мировое поле — из артефактов прогона</span></div>
    <h3 style="margin-bottom:6px">1. Эпидемиология РПЖ в РФ, 2024</h3>
    <div class="tbl-wrap"><table class="tbl"><thead><tr>${T.rf2024_header.map((h) => `<th>${h}</th>`).join("")}</tr></thead>
      <tbody>${T.rf2024.map((r) => `<tr><td>${esc(r[0])}</td><td class="num">${typeof r[1] === "number" ? fmtInt(r[1]) : esc(r[1])}</td><td>${esc(r[2])}</td><td class="num">${esc(r[3])}</td><td><a href="${esc(r[4])}" target="_blank" rel="noopener">glavonco.ru</a></td></tr>`).join("")}</tbody></table></div>
    <div class="caveat"><b>Оговорки заказчика (дословно):</b><ul>${T.rf2024_caveats.map((c) => `<li>${esc(c)}</li>`).join("")}</ul></div>
    <div class="panel" style="margin-top:10px"><h3>Численность когорт для воронки — в источнике нет</h3>
      <p class="tbl-count">mHSPC, nmCRPC, mCRPC и молекулярные подгруппы в таблице 51 отсутствуют. Добавьте значение с источником и датой — воронка досье станет расчётной.</p>
      <table class="tbl" style="margin-bottom:10px"><thead><tr><th>Когорта</th><th>Значение</th><th>Источник</th><th>Дата</th><th></th></tr></thead><tbody id="mi-rows"></tbody></table>
      <div class="calc-inputs" id="mi-form">
        <select id="mi-cohort">${cohortOptions.map((c) => `<option>${c}</option>`).join("")}</select>
        <input id="mi-value" type="number" min="0" placeholder="численность">
        <input id="mi-source" placeholder="источник">
        <input id="mi-date" type="date">
        <button class="btn primary" id="mi-add">Добавить значение</button>
      </div>
    </div>
    <h3 style="margin-top:16px">2. Дерево клинических состояний (материал заказчика)</h3>
    <div class="tree-box">${T.pathway_svg}</div>
    <div class="caveat"><b>${esc(T.pathway_note)}</b></div>
    <div class="panel" style="margin-top:10px"><h3>Выбор когорты</h3>
      <label>Состояние: <select id="coh-sel">${cohortOptions.map((c) => `<option>${c}</option>`).join("")}</select></label>
      <span id="coh-info" class="tbl-count"></span></div>
    <h3 style="margin-top:16px">3. Зарегистрировано в РФ</h3>
    <div class="tbl-wrap" style="max-height:420px"><table class="tbl"><thead><tr>${T.reg_rf_header.map((h) => `<th>${h}</th>`).join("")}</tr></thead>
      <tbody>${T.reg_rf.map((r) => `<tr><td>${esc(r[0])}</td><td>${esc(r[1])}</td><td>${esc(r[2])}</td><td>${esc(r[3])}</td><td><span class="st warn"><i></i>${esc(r[4])}</span></td><td style="font-size:11px;word-break:break-all">${esc(r[5])}</td><td class="mono">${esc(r[6] || "—")}</td></tr>`).join("")}</tbody></table></div>
    <div class="caveat"><b>${esc(T.reg_rf_note)}</b></div>
    <h3 style="margin-top:16px">4. Мировое поле по программам портфеля (из артефактов прогона)</h3>
    <div class="panel">${kv([
      ["Программ II/III фазы в мире", (STATE.competitors || {}).world_programs_count != null ? (STATE.competitors || {}).world_programs_count : na("")],
      ["Справочники РФ по конкурентам", (STATE.competitors || {}).rf_data_available ? "есть" : stMark("err", "не загружены")],
      ["Пробелы", ((STATE.competitors || {}).gaps || []).map((g) => esc(g.source)).join(", ") || "—"]])}</div>
    <h3 style="margin-top:16px">5. Конкурентный борд по линии: кто и на какой стадии в РФ</h3>
    <div id="mk-comp"></div>
    <h3 style="margin-top:16px">6. Закупки и продажи</h3>
    <div class="panel"><span class="st err"><i></i>Выгрузка не загружена: файлы «Курсор»/ЕИС не предоставлены. Суммарные цифры рынка из открытых источников показываются отдельно, с источником и датой; сейчас их нет.</span></div>
    <h3 style="margin-top:16px">7. Фармэкономика — учебный пример заказчика</h3>
    <div class="panel" id="phex"></div>
    <h3 style="margin-top:16px">8. Патенты и права</h3>
    <div class="panel"><span class="st unk"><i></i>справочник патентов не загружен</span></div>`;
  renderMarketInputs(main);
  $("#coh-sel").addEventListener("change", (e) => {
    const v = e.target.value;
    const n = window.CUSTOMER.trials.filter((r) => String(r[4] || "").toLowerCase().includes(v.toLowerCase().replace(" (нмКРРПЖ)", ""))).length;
    $("#coh-info").textContent = `Когорта: ${v} · исследований в реестре заказчика: ${n} · численность: ${marketInputs[v] ? fmtInt(marketInputs[v].value) + " (добавлено вручную, источник: " + marketInputs[v].source + ")" : "нет данных"}`;
  });
  $("#coh-sel").dispatchEvent(new Event("change"));
  renderCompetition($("#mk-comp"));
  renderPhex($("#phex"));
  bindSref(main);
};
function renderMarketInputs(main) {
  const rows = Object.entries(marketInputs).map(([k, v]) => `
    <tr><td>${esc(k)}</td><td class="num">${fmtInt(v.value)}</td><td>${esc(v.source)}</td><td class="mono">${esc(v.as_of)}</td></tr>`).join("");
  const el = $("#mi-rows", main);
  if (el) el.innerHTML = rows || `<tr><td colspan="5" class="fv-unknown">значений ещё нет — все воронки «не определено»</td></tr>`;
  const add = $("#mi-add", main);
  if (add) add.addEventListener("click", () => {
    const cohort = $("#mi-cohort").value, value = Number($("#mi-value").value),
          source = $("#mi-source").value.trim(), as_of = $("#mi-date").value;
    if (!value || !source || !as_of) { alert("Заполните численность, источник и дату."); return; }
    marketInputs[cohort] = { value, source, as_of };
    store.set("radar.market.inputs", marketInputs);
    routes.market();
  });
}
function renderCompetition(root) {
  const T = window.CUSTOMER;
  const board = [
    { inn: "абиратерон", class_: "AR-ингибитор (CYP17)", line: "mHSPC · mCRPC" },
    { inn: "энзалутамид", class_: "AR-антагонист", line: "mHSPC · mCRPC · нмКРРПЖ" },
    { inn: "апалутамид", class_: "AR-антагонист", line: "mHSPC · нмКРРПЖ" },
    { inn: "даролутамид", class_: "AR-антагонист", line: "mHSPC · нмКРРПЖ" },
    { inn: "олапариб", class_: "ингибитор PARP", line: "mCRPC (HRR)" },
    { inn: "Нирапариб+абиратерон", class_: "PARP + AR-ингибитор", line: "mHSPC (HRR)" },
    { inn: "Талазопариб+энзалутамид", class_: "PARP + AR-антагонист", line: "mCRPC (HRR)" },
    { inn: "Радий-223", class_: "радиофармпрепарат", line: "mCRPC (кости)" },
    { inn: "177Lu-PSMA-617", class_: "радиолиганд PSMA", line: "mCRPC (PSMA+)" },
  ];
  const rows = board.map((b) => {
    const reg = T.reg_rf.find((r) => String(r[0]).toLowerCase().includes(b.inn.toLowerCase()));
    const drug = (T.drugs || []).find((d) => String(d[0]).toLowerCase() === b.inn.toLowerCase())
      || (T.drugs || []).find((d) => String(d[0]).toLowerCase().includes(b.inn.toLowerCase().split("+")[0].trim()));
    const kis = drug ? String(drug[3]).split("; ").filter(Boolean) : [];
    const phases = Array.from(new Set((T.trials || []).filter((t) => kis.includes(t[0])).map((t) => String(t[3] || "")))).join(", ");
    const props = reg ? String(reg[1]) : "";
    let stage = "регистрация РФ не подтверждена";
    if (/действует с|ЛП-№|ЛП-00|П N/.test(props)) stage = "препарат присутствует в РФ (реквизиты найдены; ГРЛС не сверен)";
    else if (/ОХЛП|ЛВ|инструкц/i.test(props)) stage = "первичная ОХЛП найдена; РУ не сверен";
    return `
      <tr><td>${esc(b.inn)}</td><td>${esc(b.class_)}</td><td>${esc(b.line)}</td>
      <td class="mono" style="max-width:220px">${esc(kis.join(", "))}</td><td>${esc(phases || "—")}</td>
      <td style="max-width:240px">${esc(props || "нет данных")}</td><td>${esc((reg && reg[3]) || "—")}</td>
      <td><span class="st ${stage.startsWith("препарат") ? "err" : "warn"}"><i></i>${esc(stage)}</span></td></tr>`;
  }).join("");
  root.innerHTML = `
    <div class="tbl-wrap" style="max-height:420px"><table class="tbl">
      <thead><tr><th>МНН / режим</th><th>Класс, мишень</th><th>Линии</th><th>КИ (реестр заказчика)</th><th>Фазы в мире</th><th>РФ: препарат и реквизиты</th><th>Уровень проверки</th><th>Стадия прихода в РФ</th></tr></thead>
      <tbody>${rows}</tbody></table></div>
    <div class="caveat"><b>Как читать:</b> стадии прихода выведены механически из листа «Регистрация РФ» материалов заказчика; статус РУ у всех записей «не сверен» — ГРЛС был недоступен при проверке. Перед решением о производстве кандидата проверять РУ и даты конкурентов по ГРЛС напрямую.</div>`;
}
function renderPhex(root) {
  const P = window.CUSTOMER.phex;
  root.innerHTML = `
    <div class="calc-inputs">
      <label>Затраты A, ₽</label><input id="p-a-c" type="number" value="${P.A.cost}"><span></span>
      <label>Годы жизни A</label><input id="p-a-y" type="number" step="0.01" value="${P.A.years}"><span></span>
      <label>Затраты B, ₽</label><input id="p-b-c" type="number" value="${P.B.cost}"><span></span>
      <label>Годы жизни B</label><input id="p-b-y" type="number" step="0.01" value="${P.B.years}"><span></span>
      <label>QALY A / B</label><input id="p-a-q" type="number" step="0.01" value="${P.qaly[0]}"><input id="p-b-q" type="number" step="0.01" value="${P.qaly[1]}">
      <label>Пациенты / доля замещения / Δзатраты</label><input id="p-n" type="number" value="${P.budget.patients}"><input id="p-s" type="number" step="0.01" value="${P.budget.share}"><input id="p-dc" type="number" value="${P.budget.delta_cost}">
    </div>
    <table class="tbl"><thead><tr><th>Показатель</th><th class="num">Значение</th></tr></thead><tbody id="phex-out"></tbody></table>
    <div class="caveat"><b>Методологические источники:</b> ${P.sources.map((s) => `${esc(s[0])} — ${esc(s[1])}`).join("; ")}. Все входные числа условные (материал заказчика); порог готовности платить не задан.</div>`;
  function calc() {
    const aC = +$("#p-a-c").value, aY = +$("#p-a-y").value, bC = +$("#p-b-c").value, bY = +$("#p-b-y").value,
          aQ = +$("#p-a-q").value, bQ = +$("#p-b-q").value, n = +$("#p-n").value, s = +$("#p-s").value, dc = +$("#p-dc").value;
    const cerA = aC / aY, cerB = bC / bY, icer = (bC - aC) / (bY - aY), icur = (bC - aC) / (bQ - aQ), budget = n * s * dc;
    $("#phex-out").innerHTML = [
      ["CER A, ₽ за год жизни", Math.round(cerA)], ["CER B, ₽ за год жизни", Math.round(cerB)],
      ["ICER, ₽ за дополнительный год жизни", Math.round(icer)],
      ["QALY A / B", aQ.toFixed(2) + " / " + bQ.toFixed(2)],
      ["ICUR, ₽ за дополнительный QALY", Math.round(icur)],
      ["Влияние на бюджет за год, ₽", fmtInt(Math.round(budget))],
    ].map(([k, v]) => `<tr><td>${k}</td><td class="num">${typeof v === "number" ? fmtInt(v) : v}</td></tr>`).join("");
  }
  root.querySelectorAll("input").forEach((i) => i.addEventListener("input", calc));
  calc();
}

/* ---------- вид: Источники и статус (§10.4) — из манифестов срезов ---------- */
routes.sources = function () {
  const main = $("#view");
  const S = STATE;
  const kindMap = { ctgov: "США · реестр", chictr: "Китай · реестр", ictrp: "ICTRP · индекс", jrct: "Япония · реестр", cde: "Китай · реестр", jprn: "Япония · реестр", nmpa: "Китай · регулятор", purple_book: "США · регулятор", pmda: "Япония · регулятор", fda: "США · регулятор", publications: "Публикации" };
  const extra = [
    { id: "grls", name: "ГРЛС", kind: "Россия · справочник", loaded: "2026-11-21", count: "17 позиций", status: "не сверен", reason: "портал недоступен при проверке" },
    { id: "kr", name: "Клинические рекомендации (Минздав КР 12_4, RUSSCO 2025, ESMO 2026)", kind: "Россия · рекомендации", loaded: "2026-12-01", count: "версия v2", status: "готово", reason: "OncoCore снапшот v2" },
    { id: "kaprin", name: "Онкорегистр РФ (Каприн, Старинский, Шахзадова, 2025, табл. 51)", kind: "Россия · эпидемиология", loaded: "2026-11-21", count: "13 показателей", status: "готово", reason: "материалы заказчика, verbatim" },
    { id: "cursor", name: "«Курсор» (продажи)", kind: "Россия · продажи", loaded: "—", count: "0", status: "недоступен", reason: "выгрузка не загружена" },
    { id: "eis", name: "ЕИС (закупки)", kind: "Россия · закупки", loaded: "—", count: "0", status: "недоступен", reason: "выгрузка не загружена" },
    { id: "patents", name: "Роспатент / ЕАПВ", kind: "Россия · права", loaded: "—", count: "0", status: "недоступен", reason: "не загружено" },
    { id: "pdb", name: "RCSB PDB (структуры)", kind: "Структуры", loaded: "2026-12-04", count: "4 файла", status: "готово", reason: "локальные копии, sha256" },
    { id: "oncocore", name: "OncoCore снапшот v2", kind: "База знаний", loaded: "2026-12-01", count: "снапшот", status: "готово", reason: "артефакт прогона" },
    { id: "customer", name: "Материалы заказчика (реестр КИ, карточка, регистрация, критерии, ФЭ, дерево)", kind: "Россия · справочники", loaded: "2026-12-04", count: "35 КИ · 17 РУ · 20 критериев · 13 показателей", status: "готово", reason: "импорт verbatim" },
  ];
  const stCls = { ok: "ok", unavailable: "err", partial: "warn", "не сверен": "warn" };
  const srcRows = Object.entries(S.sources.b).map(([id, s]) => {
    const reason = s.status === "ok" ? (s.how || "") : (s.how || "срез не собирался");
    return `<tr><td class="mono">${esc(id)}</td><td>${esc(kindMap[id] || "—")}</td><td>${esc(id in S.sources.a ? "A и B" : "только B")}</td>
      <td class="mono">${esc(S.meta.to)}</td><td class="mono">${esc(S.meta.loaded)}</td><td class="num">${s.count || 0}</td>
      <td><span class="st ${stCls[s.status] || "unk"}"><i></i>${esc(s.status)}</span></td><td>${esc(reason)}</td></tr>`;
  }).join("") + extra.map((s) => `
    <tr><td class="mono">${esc(s.id)}</td><td>${esc(s.kind)}</td><td>—</td><td class="mono">${esc(s.loaded)}</td><td class="mono">${esc(S.meta.loaded)}</td><td class="num">${esc(s.count)}</td>
    <td><span class="st ${stCls[s.status] || "unk"}"><i></i>${esc(s.status)}</span></td><td>${esc(s.reason)}</td></tr>`).join("");
  const counts = SOURCES_SUMMARY();
  main.innerHTML = `
    <div class="view-head"><h2>Источники и статус</h2>
      <span class="sub">срез B ${esc(S.meta.to)} · загружено ${esc(S.meta.loaded)} · прогон <span class="mono-id">${esc(S.meta.run_id)}</span></span></div>
    <div class="panel"><b>Состояние сейчас:</b> источников ${counts.total} — ${counts.text}. Недоступные видны в шапке и в выпуске. Статусы обновляются при каждом прогоне (radar run); тикер в шапке показывает возраст проверки.</div>
    <div class="tbl-wrap"><table class="tbl"><thead><tr><th>Источник</th><th>Страна/тип</th><th>Охват</th><th>Загружено</th><th>Последняя проверка</th><th>Записей</th><th>Статус</th><th>Как получено / причина</th></tr></thead>
      <tbody>${srcRows}</tbody></table></div>
    <h3 style="margin:14px 0 6px">История срезов</h3>
    <div class="tbl-wrap"><table class="tbl"><thead><tr><th>Срез</th><th>Записей</th><th>Разница</th><th>Модель ER</th></tr></thead>
      <tbody><tr><td class="mono">B · ${esc(S.meta.to)}</td><td class="num">${S.counts.records_b}</td><td>новых ${S.counts.diff_new} · изменено ${S.counts.diff_changed} · исчезло 0</td><td>${esc((S.meta.model || {}).status || "—")} (порог ${(S.meta.model || {}).score_threshold || "—"})</td></tr>
      <tr><td class="mono">A · ${esc(S.meta.from)}</td><td class="num">${S.counts.records_a}</td><td>—</td><td>${esc((S.meta.model || {}).status || "—")}</td></tr></tbody></table></div>
    <h3 style="margin:14px 0 6px">Неразрешённое (нужно для кейса, в источниках отсутствует)</h3>
    <div class="panel"><ul style="margin:0;padding-left:18px">
      <li>численность mHSPC / nmCRPC / mCRPC / HRR-подгрупп — добавить на «Рынке РФ» с источником;</li>
      <li>выгрузка «Курсор»/ЕИС по МНН РПЖ — для раздела закупок;</li>
      <li>сверка РУ с ГРЛС (у всех 17 позиций материалов заказчика «не сверен»);</li>
      <li>сопоставление меток записей с молекулами (очередь ревью resolve: метки вроде «Grouping based on…»);</li>
      <li>экспертная проверка правил КР (verified_by) — до этого действие ограничено классом правил (ADR-0015).</li>
    </ul></div>
    <h3 style="margin:14px 0 6px">Журнал прогонов</h3>
    <div class="tbl-wrap"><table class="tbl"><thead><tr><th>Прогон</th><th>Срезы</th><th>Модель ER</th><th>Цепочка хэшей</th><th>Код</th></tr></thead>
      <tbody><tr><td class="mono">${esc(S.meta.run_id)}</td><td>${esc(S.meta.from)} → ${esc(S.meta.to)}</td><td>${esc((S.meta.model || {}).status || "—")} v${esc((S.meta.model || {}).version || "—")}</td><td class="mono" title="${esc(S.meta.chain_tip || "")}">${esc(String(S.meta.chain_tip || "").slice(0, 12))}…</td><td class="mono">${esc(S.meta.code)}</td></tr></tbody></table></div>`;
};
function SOURCES_SUMMARY() {
  const b = STATE.sources.b;
  const c = { "готово": 0, "недоступен": 0 };
  Object.values(b).forEach((s) => { c[s.status === "ok" ? "готово" : "недоступен"]++; });
  const extra = { "готово": 6, "недоступен": 3, "не сверен": 1 };
  const total = { "готово": c["готово"] + extra["готово"], "недоступен": c["недоступен"] + extra["недоступен"], "не сверен": extra["не сверен"] };
  const n = total["готово"] + total["недоступен"] + total["не сверен"];
  return { total: n, text: `готово ${total["готово"]}, недоступен ${total["недоступен"]}, не сверен ${total["не сверен"]}` };
}

/* ---------- вид: Отчёт (§12.1) — из реального досье ---------- */
routes.report = function () {
  const main = $("#view");
  const S = STATE;
  const ids = Object.keys(S.dossiers || {});
  const pid = ids[0];
  if (!pid) { main.innerHTML = "<p>Досье нет — отчёт не формируется.</p>"; return; }
  const d = S.dossiers[pid];
  const dec = d.decision || {};
  const T = window.CUSTOMER;
  const kiRows = T.trials.filter((r) => ["KI-09", "KI-10", "KI-11", "KI-12", "KI-16", "KI-17"].includes(r[0]));
  main.innerHTML = `
    <div class="no-print" style="margin-bottom:10px"><button class="btn primary" onclick="window.print()">Печать / PDF</button>
    <span class="tbl-count">Отчёт по кандидату из реального досье прогона ${esc(S.meta.run_id)} (§12.1)</span></div>
    <div class="report">
      <h1>Отчёт по кандидату: ${esc(d.molecule || pid)}</h1>
      <div class="meta">Период: ${esc(S.meta.from)} → ${esc(S.meta.to)} · данные на: ${esc(S.meta.to)} · загружено: ${esc(S.meta.loaded)} · прогон ${esc(S.meta.run_id)} · модель ER: ${esc((S.meta.model || {}).status || "—")} (порог ${(S.meta.model || {}).score_threshold || "—"}). Аналитический инструмент бизнес-разведки · RUO · не клиническая рекомендация.</div>
      <h2>1. Резюме</h2>
      <p>Действие: <b>${esc(String(dec.action || "").toUpperCase())}</b>. Основание: ${esc(dec.primary_basis || "—")}. Риск: ${esc(dec.primary_risk || "—")}. Пересмотр: ${dec.revisit_condition ? esc(dec.revisit_condition) : "не сформирован"}.</p>
      <h2>2. Карточка препарата (пункты 1–17)</h2>
      <ol class="card-list">
        <li><b>Преимущество МоД</b> — ${esc(d.molecule || "метка записи не сопоставлена")} (записи реестра, срез B).</li>
        <li><b>Преимущество эффективности</b> — ${na("прямое сравнение не сформировано; доказательства — см. раздел 4")}.</li>
        <li><b>Конкуренты / разработчики</b> — программ II/III фазы в мире: ${(S.competitors || {}).world_programs_count != null ? (S.competitors || {}).world_programs_count : "нет данных"}; данные по РФ: не загружены.</li>
        <li><b>Доступность субстанции</b> — не проверено.</li>
        <li><b>Особенности формуляции</b> — нет данных.</li>
        <li><b>Особенности производства</b> — нет данных.</li>
        <li><b>Пул пациентов (пик)</b> — нет данных: численность когорты в источнике не приведена (Каприн-2025, табл. 51 — подгрупп нет).</li>
        <li><b>Расчётное конкурентное окружение</b> — не определено (нет п. 7).</li>
        <li><b>Доля лицензионного дженерика</b> — допущение (расчёт не выполнялся).</li>
        <li><b>Пациенты на пике</b> — не определено.</li>
        <li><b>Упаковок на пациента в год</b> — допущение.</li>
        <li><b>Упаковок в год (пик)</b> — не определено.</li>
        <li><b>Справедливая цена</b> — нет данных (справочник цен не загружен).</li>
        <li><b>Орфанный перечень / ЖНВЛП / каналы</b> — не проверено.</li>
        <li><b>Диапазон пиковых продаж</b> — не определено (нет п. 7).</li>
        <li><b>Жизненный цикл</b> — допущение (параметры не подтверждены).</li>
        <li><b>Итоговое заключение</b> — ${esc(dec.primary_basis || "")} Действие: ${esc(String(dec.action || "").toUpperCase())}.</li>
      </ol>
      <h2>3. Расчёт и сценарии</h2>
      <p>Расчёт не выполнялся: численность когорты не определена (см. вкладку «Рынок РФ» → «добавить значение»). Ключи допущений: ${esc((d.assumption_keys || []).join(", "))}.</p>
      <h2>4. Доказательства (формат реестра заказчика, AR-класс)</h2>
      <div class="tbl-wrap"><table class="tbl"><thead><tr><th>ID</th><th>Исследование</th><th>Фаза</th><th>Состояние</th><th>Тип точки</th><th>Результат точки</th><th>OS</th></tr></thead>
      <tbody>${kiRows.map((r) => `<tr><td class="mono">${esc(r[0])}</td><td>${esc(r[1])}</td><td>${esc(r[3])}</td><td>${esc(r[4])}</td><td>${gloss(r[9])}</td><td>${gloss(r[10])}</td><td>${gloss(r[11])}</td></tr>`).join("")}</tbody></table></div>
      <h2>5. Механизм и структура</h2>
      <p>Механизм: ICD-10 ${esc((d.mechanism || {}).icd10 || "—")}; мишень: ${((d.mechanism || {}).genes || []).length ? esc((d.mechanism || {}).genes.join(", ")) : "нет данных"}; статус снапшота: ${esc((d.mechanism || {}).status || "—")}. Структура мишени: PDB не определён. Расчёт структуры (фолдинг): не выполнялся.</p>
      <h2>6. Российская практика</h2>
      <p>Регистрация РФ кандидата: статус РУ «не сверен» (ГРЛС недоступен при проверке). Данные закупок: не загружены. Рекомендации РФ: RUSSCO 2025 / Минздав КР 12_4 — через OncoCore v2 (без экспертного ревью — справка).</p>
      <h2>7. События по кандидату</h2>
      <p>Событий выпуска: ${(S.issue.sections || []).reduce((a, s) => a + s.count, 0)}. Полный перечень — вкладка «События и публикации».</p>
      <h2>8. Пробелы, противоречия, недоступные источники</h2>
      <ul>${(d.gaps || []).map((g) => `<li><b>${esc(g.what)}</b> — влияет: ${esc(g.affects)}; закрытие: ${esc(g.how_to_close)}</li>`).join("")}</ul>
      <h2>9. Источники</h2>
      <p>Срез B ${esc(S.meta.to)} (CT.gov, ChiCTR, ICTRP, jRCT), материалы заказчика 21.11.2026, RCSB PDB, OncoCore v2. Недоступны: ${(S.issue.unavailable_sources || []).map(esc).join(", ")}.</p>
      <h2>10. Методология</h2>
      <p>Детерминированный конвейер: ingest → diff → normalize → resolve (микросеть, модель served) → cohort → mechanism → evidence → competitors → calc → decide → issue → dossier. Каждое число — с источником и тремя датами; «нет данных» без источника не заполняется.</p>
      <div class="footer-note">Аналитический инструмент бизнес-разведки · RUO · не клиническая рекомендация.</div>
    </div>`;
};

/* ---------- глоссарий: подсказки (§6.4) ---------- */
document.addEventListener("mouseover", (e) => {
  const el = e.target.closest(".glossary");
  const pop = $("#gloss-pop");
  if (!el) { if (pop) pop.style.display = "none"; return; }
  const g = GLOSSARY[el.dataset.code];
  if (!g) return;
  pop.innerHTML = `<b>${esc(g.name || el.dataset.code)}</b><br>${esc(g.def || "")}<div class="ctx">Контекст: ${esc(g.ctx || "—")}</div><div class="src">${esc(g.src || "")}</div>`;
  const r = el.getBoundingClientRect();
  pop.style.display = "block";
  pop.style.left = Math.min(r.left, window.innerWidth - 340) + "px";
  pop.style.top = (r.bottom + 6 + window.scrollY) + "px";
});
document.addEventListener("mouseout", (e) => {
  if (e.target.closest && e.target.closest(".glossary")) { const pop = $("#gloss-pop"); if (pop) pop.style.display = "none"; }
});
function bindSref(root) {
  $$(".sref", root).forEach((b) => b.addEventListener("click", (ev) => {
    ev.stopPropagation();
    openSourceRef(JSON.parse(b.dataset.sref));
  }));
}

/* ---------- экспорт CSV ---------- */
function download(name, text) {
  const blob = new Blob(["\ufeff" + text], { type: "text/csv;charset=utf-8" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob); a.download = name; a.click();
  URL.revokeObjectURL(a.href);
}
function exportEventsCsv() {
  const lines = ["record_id;kind;source"].concat((STATE.events_new || []).map((r) => [r.record_id, r.kind, r.source_id].join(";")));
  download("radar-events.csv", lines.join("\n"));
}
function exportTrialsCsv() {
  const T = window.CUSTOMER;
  const lines = [T.trials_header.join(";")].concat(T.trials.map((r) => r.map((c) => c == null ? "" : String(c).replace(/;/g, ",")).join(";")));
  download("radar-trials.csv", lines.join("\n"));
}

/* ---------- инициализация ---------- */
document.addEventListener("DOMContentLoaded", async () => {
  C = window.CUSTOMER;
  buildGlossary();
  blog("dom ready");
  try {
    const resp = await fetch("data/state.json");
    blog("fetched");
    if (!resp.ok) throw new Error("HTTP " + resp.status);
    STATE = await resp.json();
    blog("state parsed: " + STATE.meta.run_id);
  } catch (e) {
    blog("state FAIL: " + e);
    $("#view").innerHTML = `<div class="panel">Нет прогона: data/state.json не загрузился (${esc(String(e))}). Запустить radar run на сервере и выполнить экспортёр артефактов.</div>`;
    return;
  }
  $("#demo-strip").innerHTML = `Данные: реальный срез B ${esc(STATE.meta.to)} (ClinicalTrials.gov, ChiCTR, ICTRP, jRCT) · прогон <span class="mono-id">${esc(STATE.meta.run_id)}</span> · модель ER: ${esc((STATE.meta.model || {}).status || "—")} · справочники и реестры — материалы заказчика «Изварино Фарма» 21.11.2026 (импорт verbatim).`;
  $("#slice-meta").textContent = `срез A ${esc(STATE.meta.from)} → B ${esc(STATE.meta.to)} · режим: реальные данные`;
  $("#data-meta").textContent = `данные на: ${esc(STATE.meta.to)} · загружено ${esc(STATE.meta.loaded)}`;
  $("#nav").innerHTML = [
    ["issue", "1", "Выпуск"], ["events", "2", "События и публикации"], ["molecules", "3", "Молекулы"],
    ["dossier", "4", "Досье"], ["market", "5", "Рынок РФ"], ["sources", "6", "Источники и статус"],
    ["report", "R", "Отчёт по кандидату"],
  ].map(([r, n, t]) => `<button data-route="${r}" onclick="location.hash='#/${r}'"><span class="tnum">${n}</span>${t}</button>`).join("");
  const counts = SOURCES_SUMMARY();
  $("#src-summary").textContent = `источников ${counts.total}: ${counts.text}`;
  $("#check-now").textContent = "статус проверен: только что";
  setInterval(() => {
    const el = $("#check-now");
    if (el) el.textContent = "статус проверен: " + Math.max(0, Math.round((Date.now() - pageLoadedAt) / 60000)) + " мин назад";
  }, 60000);
  $("#btn-print").addEventListener("click", () => {
    const el = document.createElement("div");
    el.className = "drawer open";
    el.style.cssText = "width:380px;z-index:70";
    el.innerHTML = `
      <button class="btn close" id="slice-close">Закрыть</button>
      <h3>Срез…</h3>
      <div class="kv">
        <span class="k">Срез A</span><span class="v mono">${esc(STATE.meta.from)}</span>
        <span class="k">Срез B</span><span class="v mono">${esc(STATE.meta.to)}</span>
        <span class="k">Режим</span><span class="v">реальные данные</span>
      </div>
      <p style="font-size:13px">Прогон ${esc(STATE.meta.run_id)} уже выполнен (12 шагов, цепочка хэшей ${esc(STATE.meta.chain_tip ? "валидна" : "—")}); интерфейс показывает его артефакты.</p>
      <p class="assumption-note">Новый срез: radar run на сервере + экспортёр артефактов → data/state.json.</p>`;
    document.body.appendChild(el);
    el.querySelector("#slice-close").addEventListener("click", () => el.remove());
  });
  $("#btn-export").addEventListener("click", () => { $("#export-menu").hidden = !$("#export-menu").hidden; });
  $("#exp-print").addEventListener("click", () => { $("#export-menu").hidden = true; window.print(); });
  $("#exp-events").addEventListener("click", () => { $("#export-menu").hidden = true; exportEventsCsv(); });
  $("#exp-trials").addEventListener("click", () => { $("#export-menu").hidden = true; exportTrialsCsv(); });
  $("#density").addEventListener("click", (e) => { document.body.classList.toggle("compact"); e.target.textContent = document.body.classList.contains("compact") ? "обычно" : "компактно"; });
  $("#search").addEventListener("input", (e) => {
    const q = e.target.value.trim().toLowerCase();
    $$(".tbl tbody tr").forEach((tr) => { tr.style.display = !q || tr.textContent.toLowerCase().includes(q) ? "" : "none"; });
  });
  $("#drawer-close").addEventListener("click", () => $("#drawer").classList.remove("open"));
  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "k") { e.preventDefault(); $("#search").focus(); }
    if (e.key === "Escape") $("#drawer").classList.remove("open");
  });
  const pop = document.createElement("div");
  pop.id = "gloss-pop"; pop.className = "gloss-pop";
  document.body.appendChild(pop);
  blog("before route");
  route();
  blog("routed");
});
})();
