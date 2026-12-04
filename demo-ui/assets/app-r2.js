/* RADAR — интерфейс на реальных артефактах прогона (§5–§12) + ручное дополнение по 5 кандидатам.
   Данные: data/state.json (run-2026-10-31-2026-12-03), CUSTOMER (материалы заказчика), CANDIDATE_EXTRA (ресёрч 04.12.2026). */
(function () {
"use strict";

window.__errs = []; window.addEventListener("error", (e) => window.__errs.push((e.message || "script error") + " @" + (e.lineno || "?")));
window.__bootLog = [];
const blog = (m) => { window.__bootLog.push(m); };
const pageLoadedAt = Date.now();

const $ = (sel, root) => (root || document).querySelector(sel);
const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));
const esc = (s) => String(s == null ? "" : s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const showVal = (v) => (v != null && typeof v === "object" ? JSON.stringify(v) : String(v == null ? "нет данных" : v));
const fv = (v) => esc(showVal(v));
const fmtInt = (n) => new Intl.NumberFormat("ru-RU").format(n);
const na = (why) => `<span class="fv-unknown" data-status="unknown">нет данных${why ? ": " + esc(why) : ""}</span>`;
const stMark = (cls, text) => `<span class="st ${cls}"><i></i>${esc(text)}</span>`;
const badge = (a) => `<span class="badge ${String(a || "").toLowerCase()}">${esc((a || "—").toUpperCase())}</span>`;
const kv = (rows) => `<div class="kv">${rows.map(([k, v]) => `<span class="k">${k}</span><span class="v">${v}</span>`).join("")}</div>`;
function fieldSt(v) {
  if (v == null) return na("");
  if (typeof v === "object") {
    const st = String(v.status || v.state || "");
    const val = v.value != null ? v.value : (v.text != null ? v.text : null);
    const cls = st === "known" || st === "ok" ? "ok" : st === "conflict" ? "err" : st === "assumption" ? "warn" : "unk";
    const chip = st ? stMark(cls, "статус: " + st) : "";
    return (chip ? chip + " " : "") + (val != null ? esc(showVal(val)) : st ? "" : esc(showVal(v)));
  }
  return esc(showVal(v));
}

const store = {
  get(k, d) { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch (e) { return d; } },
  set(k, v) { localStorage.setItem(k, JSON.stringify(v)); },
};

let STATE = null;
let C = null;
let CURPID = null;
let VIEW = null;               // {holder, viewer, key, fmt, resn, spin}
let curStruct = "ar";
let molFilter = "";
let evFilter = { type: "", ongoing: false, country: "" };
let runCtl = { from: "", to: "", countries: [] };   // фильтр «Запустить»
let dosTab = "cogorta";
let __structThumbs = {};       // key → dataURL (для отчёта)
const watchlist = new Set(store.get("radar.watchlist", []));
const marketInputs = store.get("radar.market.inputs", {});

/* ---------- глоссарий (§6.4) ---------- */
const GLOSSARY = {};
function buildGlossary() { (C.criteria || []).forEach((c) => { if (c[0]) GLOSSARY[c[0]] = { name: c[1], def: c[2], ctx: c[3], src: c[4] }; }); }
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
const srefBtn = (ref, label) => `<button class="sref" data-sref='${esc(JSON.stringify(ref))}'>${esc(label || ref.label || ref.type)}</button>`;
function recordLink(recordId) {
  const id = String(recordId || "");
  if (id.startsWith("ctgov:")) { const n = id.slice(6); return `<a class="mono-id" style="font-family:var(--mono);font-size:12px;color:var(--accent)" href="https://clinicaltrials.gov/study/${n}" target="_blank" rel="noopener">${n}</a>`; }
  if (id.startsWith("chictr:")) return `<span class="mono" style="font-size:12px">${esc(id.slice(7))}</span> (ChiCTR)`;
  if (id.startsWith("ictrp:JPRN")) return `<span class="mono" style="font-size:12px">${esc(id.slice(6))}</span> (jRCT)`;
  if (id.startsWith("ictrp:")) return `<span class="mono" style="font-size:12px">${esc(id.slice(6))}</span> (ICTRP)`;
  if (id.startsWith("jrct:")) return `<span class="mono" style="font-size:12px">${esc(id.slice(5))}</span> (jRCT)`;
  return `<span class="mono" style="font-size:12px">${esc(id)}</span>`;
}
/* ref факта прогона: прогон + срез + цепочка хэшей */
const runRef = (what) => ({ type: "артефакт прогона", label: `${what} · ${STATE.meta.run_id}`, date_event: STATE.meta.from, date_pub: STATE.meta.to, date_load: STATE.meta.loaded, sha: STATE.meta.chain_tip, how: "детерминированный прогон radar run; артефакт верифицируется цепочкой хэшей" });

/* ---------- кандидаты ---------- */
function candList() { return (STATE.issue.selected || []); }
function CE(pid) { return (window.CANDIDATE_EXTRA || {})[pid] || null; }
function curCand() {
  const list = candList();
  return list.find((p) => p.pid === CURPID) || list[0] || { pid: CURPID || "—", action: "watch" };
}
function setCand(pid) {
  CURPID = pid; store.set("radar.candid", pid);
  const sel = $("#cand-sel"); if (sel) sel.value = pid;
  route();
}
function candBanner() {
  const p = curCand(); const ce = CE(p.pid);
  return `<div class="cand-banner"><span class="lbl">Кандидат:</span>
    <span class="mono" style="font-size:12px">${esc(p.pid)}</span>
    <span>${ce ? `<b>${esc(ce.short)}</b> · ` : ""}${p.label ? esc(p.label) : na("метка записи не сопоставлена (очередь ревью resolve)")}</span>
    <span>${badge(p.action)}</span>
    <span class="lbl">конкурентов II/III фазы в мире: ${p.competitor_count != null ? p.competitor_count : na("")}</span>
    <a href="#/dossier/${esc(p.pid)}">досье</a> · <a href="#/competitors">конкуренты</a> · <a href="#/report">отчёт</a></div>`;
}

/* ---------- маршрутизация ---------- */
const routes = {};
let __curView = null;
function route() {
  if (!STATE || !C) return;
  const hash = location.hash || "#/issue";
  const [name, arg] = hash.slice(2).split("?");
  if (!CURPID) CURPID = store.get("radar.candid", null) || candList()[0]?.pid || null;
  (routes[name] || routes.issue)(arg);
  $$("nav.tabs button").forEach((b) => b.classList.toggle("active", b.dataset.route === name));
}
window.addEventListener("hashchange", route);
setInterval(() => {
  const name = (location.hash || "#/issue").slice(2).split("?")[0];
  if (name !== __curView && STATE && C) { __curView = name; try { route(); } catch (e) { console.error(e); window.__routeErr = String(e && e.stack || e); } }
}, 300);

/* ---------- вид: Выпуск (§7 + сценарий слайда 6) ---------- */
function eventCountry(e) {
  const rid = String(e.record_id || "");
  if (rid.startsWith("ctgov:")) return "США";
  if (rid.startsWith("chictr:") || rid.startsWith("cde:")) return "Китай";
  if (rid.startsWith("jrct:") || rid.includes("JPRN")) return "Япония";
  return "Индекс ВОЗ";
}
routes.issue = function () {
  const main = $("#view");
  if (!runCtl.from) { runCtl.from = STATE.meta.from; runCtl.to = STATE.meta.to; }
  const sections = STATE.issue.sections || [];
  const secHtml = sections.map((sec) => {
    const evs = (sec.events || []).filter((e) => {
      const di = (e.dates || {}).ingest_date || "";
      const inRange = (!runCtl.from || di >= runCtl.from) && (!runCtl.to || di <= runCtl.to);
      const inCountry = !runCtl.countries.length || runCtl.countries.includes(eventCountry(e));
      return inRange && inCountry;
    });
    return `
    <h3 style="margin:12px 0 6px">${esc(sec.kind)} — записей: ${sec.count}${(runCtl.countries.length || runCtl.from !== STATE.meta.from || runCtl.to !== STATE.meta.to) ? ` · показано после фильтра: ${evs.length}` : ""}</h3>
    <div class="tbl-wrap"><table class="tbl">
      <thead><tr><th>Дата события</th><th>Публикация</th><th>Загрузка</th><th>Тип события</th><th>Молекула</th><th>Фаза</th><th>Страна</th><th>Запись</th><th>Было → стало</th></tr></thead>
      <tbody>${evs.map((e) => `
        <tr><td class="mono">${esc(e.dates?.event_date || "—")}</td><td class="mono">${esc(e.dates?.publication_date || "—")}</td><td class="mono">${esc(e.dates?.ingest_date || "—")}</td>
        <td>${esc(e.event_kind)}</td><td>${esc(e.molecule || "метка не определена")}</td><td>${esc(e.phase || "—")}</td><td>${esc(eventCountry(e))}</td>
        <td>${recordLink(e.record_id)}</td><td>${e.was || e.now ? `${esc(e.was || "—")} → ${esc(e.now || "—")}` : "—"}</td></tr>`).join("") || `<tr><td colspan="9" class="fv-unknown">записей нет (после фильтра)</td></tr>`}</tbody>
    </table></div>`;
  }).join("");
  const unav = (STATE.issue.unavailable_sources || []);
  const dupNote = `<div class="caveat okay"><b>Дубли склеены:</b> одна молекула из разных реестров объединена в единый сигнал (микросеть resolve, модель served ${(STATE.meta.model || {}).score_threshold || "—"}). Источники вроде NMPA/PMDA не ответили в этом срезе — они честно помечены «недоступен», ничего не додумывается.</div>`;
  const leader = (candList().find((p) => CE(p.pid) && CE(p.pid).axes && p.has_dossier)) || candList()[0];
  const lce = CE(leader.pid);
  const axes = lce ? lce.axes : null;
  main.innerHTML = `
    <div class="view-head"><h2>Выпуск — события и решения</h2>
      <span class="sub">срез ${esc(STATE.meta.from)} → ${esc(STATE.meta.to)} · прогон <span class="mono">${esc(STATE.meta.run_id)}</span> · модель ER: ${esc((STATE.meta.model || {}).status || "—")}</span></div>
    <div class="panel run-ctl"><b>Параметры среза:</b>
      <label>с даты <input type="date" id="rc-from" value="${esc(runCtl.from)}"></label>
      <label>по дату <input type="date" id="rc-to" value="${esc(runCtl.to)}"></label>
      ${["США", "Япония", "Китай", "Индекс ВОЗ"].map((c) => `<label class="chk"><input type="checkbox" data-country="${c}" ${runCtl.countries.includes(c) ? "checked" : ""}> ${c}</label>`).join("")}
      <button class="btn primary" id="rc-run">Запустить</button>
      <span class="tbl-count">Фильтр работает по срезу последнего прогона ${esc(STATE.meta.run_id)}. Полный перезапуск пайплайна — на сервере (radar run): интерфейс не выдумывает новые данные.</span>
    </div>
    ${unav.length ? `<div class="caveat"><b>Недоступен источник:</b> ${unav.map(esc).join(", ")} — события этих стран/типов могут быть неполными; система ничего не додумывает.</div>` : ""}
    ${dupNote}
    <div class="cols-2">
      <div>${secHtml}
        <p class="tbl-count">Новых записей среза: ${STATE.counts ? STATE.counts.diff_new : "—"} · полный перечень — «События и публикации».</p></div>
      <div><h3 style="margin-bottom:8px">Отобранные программы — ${candList().length} (решение выпуска)</h3>
        ${candList().slice(0, 3).map((p, i) => `
          <div class="panel" style="margin-bottom:8px">
            <div class="kv">
              <span class="k">Место · программа</span><span class="v">${i + 1} · <span class="mono" style="font-size:12px">${esc(p.pid)}</span></span>
              <span class="k">Молекула</span><span class="v">${CE(p.pid) ? `<b>${esc(CE(p.pid).short)}</b> · ` : ""}${p.label ? esc(p.label) : na("метка не сопоставлена")}</span>
              <span class="k">Действие</span><span class="v">${badge(p.action)}</span>
              <span class="k">Основание</span><span class="v">${esc(p.basis || "—")}</span>
              <span class="k">Риск</span><span class="v">${esc(p.risk || "—")}</span>
              <span class="k">Пересмотр</span><span class="v">${p.revisit ? esc(p.revisit) : na("не сформировано")}</span>
              <span class="k">Конкуренты II/III</span><span class="v num">${p.competitor_count != null ? p.competitor_count : na("")}</span>
              <span class="k">Права</span><span class="v">${stMark("unk", "статус: " + (p.rights_status || "unknown"))}</span>
              <span class="k">Досье</span><span class="v">${p.has_dossier ? `<a href="#/dossier/${esc(p.pid)}">открыть</a>` : na("не формировалось")}</span>
            </div>
          </div>`).join("")}
        ${axes ? `<div class="panel axes"><h3>Лидер — ${esc(lce.short)}: сводка по 4 осям кейса</h3>
          <div class="axes-grid">
            <div class="axis"><b>Клинические данные</b><p>${esc(axes.clinic)}</p></div>
            <div class="axis"><b>Конкуренты</b><p>${esc(axes.competitors)}</p></div>
            <div class="axis"><b>Российская практика</b><p>${esc(axes.rf)}</p></div>
            <div class="axis"><b>Возможности компании</b><p>${esc(axes.company)}</p></div>
          </div>
          <p class="tbl-count"><a href="#/dossier/${esc(leader.pid)}">Открыть досье лидера</a> · сводка собрана из ручного ресёрча 04.12.2026 (вкладка «Источники» — ссылки)</p></div>` : ""}
        <div class="panel"><div class="kv">
          <span class="k">Кандидатов оценено</span><span class="v num">${STATE.counts.candidates}</span>
          <span class="k">Программ решено</span><span class="v num">${STATE.counts.programs}</span>
          <span class="k">Неразрешённых сигналов</span><span class="v num">${(STATE.issue.unresolved_signals || []).length}</span>
        </div></div></div>
    </div>`;
  $("#rc-run").addEventListener("click", () => {
    runCtl.from = $("#rc-from").value; runCtl.to = $("#rc-to").value;
    runCtl.countries = $$("input[data-country]:checked").map((i) => i.dataset.country);
    routes.issue();
  });
  bindSref(main);
};

/* ---------- вид: События и публикации ---------- */
routes.events = function () {
  const main = $("#view");
  const secEvents = (STATE.issue.sections || []).flatMap((s) => (s.events || []).map((e) => ({ ...e, kind_section: s.kind })));
  const visible = secEvents.filter((e) => (!evFilter.type || e.kind_section === evFilter.type) && (!evFilter.country || eventCountry(e) === evFilter.country));
  const rows = visible.map((e) => `
    <tr><td class="mono">${esc(e.dates?.event_date || "—")}</td><td class="mono">${esc(e.dates?.publication_date || "—")}</td><td class="mono">${esc(e.dates?.ingest_date || "—")}</td>
    <td>событие</td><td>${esc(e.event_kind)}</td><td>${esc(e.molecule || "метка не определена")}</td><td>${esc(e.phase || "—")}</td><td>${esc(eventCountry(e))}</td>
    <td>${recordLink(e.record_id)}</td><td class="mono">${esc((e.source_ids || []).map((s) => s.source_id).join(", "))}</td>
    <td>${e.was || e.now ? esc(e.was || "—") + " → " + esc(e.now || "—") : "—"}</td></tr>`).join("");
  const newRows = (STATE.events_new || []).map((r) => `
    <tr><td class="sticky-col">${esc(String(r.record_id || "").split(":")[0])}</td><td>${recordLink(r.record_id)}</td><td>${esc(r.kind || "—")}</td></tr>`).join("");
  const unresolved = (STATE.issue.unresolved_signals || []).map((u) => `<tr><td>${recordLink(u.record_id)}</td><td>${esc(u.reason)}</td></tr>`).join("");
  main.innerHTML = `
    <div class="view-head"><h2>События и публикации</h2><span class="sub">записей среза B: ${STATE.counts.records_b} · новых: ${STATE.counts.diff_new} · публикации: источник недоступен в этом срезе</span></div>
    <div class="filters">
      <label>Раздел <select id="f-type"><option value="">все</option>${(STATE.issue.sections || []).map((s) => `<option value="${esc(s.kind)}" ${evFilter.type === s.kind ? "selected" : ""}>${esc(s.kind)}</option>`).join("")}</select></label>
      <label>Страна <select id="f-country"><option value="">все</option>${["США", "Япония", "Китай", "Индекс ВОЗ"].map((c) => `<option ${evFilter.country === c ? "selected" : ""}>${c}</option>`).join("")}</select></label>
      <span class="tbl-count">найдено: ${visible.length} из ${secEvents.length}</span>
    </div>
    <div class="tbl-wrap"><table class="tbl">
      <thead><tr><th>Дата события</th><th>Публикация</th><th>Загрузка</th><th>Тип</th><th>Подтип</th><th>Молекула</th><th>Фаза</th><th>Страна</th><th>Запись</th><th>Источник</th><th>Приоритет</th></tr></thead>
      <tbody>${rows}</tbody></table></div>
    <h3 style="margin:14px 0 6px">Новые записи среза B (${(STATE.events_new || []).length})</h3>
    <div class="tbl-wrap" style="max-height:380px"><table class="tbl">
      <thead><tr><th>Источник</th><th>Запись</th><th>Тип</th></tr></thead><tbody>${newRows}</tbody></table></div>
    <h3 style="margin:14px 0 6px">Неразрешённые сигналы</h3>
    <div class="tbl-wrap"><table class="tbl"><thead><tr><th>Запись</th><th>Причина</th></tr></thead><tbody>${unresolved}</tbody></table></div>
    <div class="caveat"><b>Публикации:</b> источник «publications» недоступен в этом срезе — статей нет; это не утверждение об их отсутствии.</div>`;
  $("#f-type").addEventListener("change", (e) => { evFilter.type = e.target.value; routes.events(); });
  $("#f-country").addEventListener("change", (e) => { evFilter.country = e.target.value; routes.events(); });
  bindSref(main);
};

/* ---------- 3D: каталог структур и ленивая загрузка ---------- */
const STRUCTS = {
  ar: { pdb: "1E3G", file: null, fmt: "pdb", resn: "R18", target: "Рецептор андрогенов (AR), LBD", resolution_A: 2.4, cite: "материалы заказчика «Структуры»", uniprot: "P10275" },
  parp1: { pdb: "4DQY", file: null, fmt: "pdb", resn: null, target: "PARP1 (осевой справочник)", resolution_A: 3.25, cite: "материалы заказчика", uniprot: "P09874" },
  psma: { pdb: "3D7H", file: null, fmt: "pdb", resn: "YC2", target: "PSMA/FOLH1", resolution_A: 1.55, cite: "материалы заказчика", uniprot: "Q04609" },
  pdl1: { pdb: "4ZQK", file: null, fmt: "pdb", resn: null, target: "PD-L1 (осевой справочник)", resolution_A: 2.45, cite: "материалы заказчика", uniprot: "Q9NZQ7", special: "pdl1" },
  vegfr2: { pdb: "4AGC", file: "vegfr2", fmt: "pdb", resn: "AXI", target: "VEGFR2 (KDR) + акситиниб", resolution_A: 2.0, cite: "McTigue et al., PNAS 2012", uniprot: "P35968" },
  parp1_saru: { pdb: "9ETQ", file: "parp1_saru", fmt: "cif", resn: "A1H63", target: "PARP1 + сарупариб (AZD5305)", resolution_A: 1.59, cite: "Johannes et al., J Med Chem 2024", uniprot: "P09874" },
  pd1_pembo: { pdb: "5JXE", file: "pd1_pembo", fmt: "pdb", resn: null, target: "PD-1 + Fab пембролизумаба", resolution_A: 2.9, cite: "Na et al., Cell Res 2017", uniprot: "Q15116", special: "pd1pembo" },
  nectin4: { pdb: "4FRW", file: "nectin4", fmt: "pdb", resn: null, target: "Nectin-4 D1–D2 (мишень ADC)", resolution_A: null, cite: "RCSB/NYSGRC", uniprot: "Q96N19" },
};
function loadProtein(key) {
  return new Promise((resolve, reject) => {
    if (window.PROTEINS && window.PROTEINS[key]) return resolve(window.PROTEINS[key]);
    const s = STRUCTS[key];
    if (!s || !s.file) return reject(new Error("нет файла для " + key));
    const el = document.createElement("script");
    el.src = "assets/pdb/" + s.file + ".js?v=3";
    el.onload = () => window.PROTEINS[key] ? resolve(window.PROTEINS[key]) : reject(new Error("файл не определил структуру " + key));
    el.onerror = () => reject(new Error("не загрузился " + el.src));
    document.head.appendChild(el);
  });
}
function paintStruct() {
  if (!VIEW || !VIEW.viewer) return;
  const v = VIEW.viewer, key = VIEW.key, spec = STRUCTS[key];
  const style = $("#style-seg .active");
  const mode = style ? style.dataset.style : "cartoon";
  const spec1 = mode === "stick" ? { stick: { radius: 0.15, color: "spectrum" } } : mode === "sphere" ? { sphere: { scale: 0.25, color: "spectrum" } } : { cartoon: { color: "spectrum" } };
  v.setStyle({}, {});
  if (spec && spec.special === "pdl1") { v.setStyle({}, { cartoon: { color: "#3B47E5" } }); }
  else if (spec && spec.special === "pd1pembo") { v.setStyle({ chain: "H" }, { cartoon: { color: "#3B47E5" } }); v.setStyle({ chain: "L" }, { cartoon: { color: "#7A64B5" } }); v.setStyle({ chain: "A" }, { cartoon: { color: "#1E7A45" } }); }
  else v.setStyle({}, spec1);
  if (spec && spec.resn) v.setStyle({ resn: spec.resn }, { stick: { radius: 0.3, color: "#B3261E" } });
  v.render();
}
async function showStruct(key) {
  const spec = STRUCTS[key];
  if (!VIEW || !VIEW.viewer) return;
  curStruct = key;
  const cap = $("#struct-caption");
  if (cap) cap.innerHTML = `<b>Структура ${esc(spec.pdb)}</b> · ${esc(spec.target)} · ${spec.resolution_A ? "разрешение " + spec.resolution_A.toFixed(1) + " Å · " : ""}${esc(spec.cite)}. Структурные данные не являются клиническим доказательством. RUO.`;
  $$("[data-struct]").forEach((tr) => tr.classList.toggle("sel", tr.dataset.struct === key));
  try {
    const txt = await loadProtein(key);
    VIEW.viewer.removeAllModels();
    VIEW.viewer.addModel(txt, spec.fmt);
    paintStruct();
    VIEW.viewer.zoomTo();
    VIEW.viewer.render();
  } catch (e) { blog("3D err " + key + ": " + e.message); }
}
function viewerTools() {
  return `<div class="viewer-tools">
    <span class="seg" id="style-seg"><button data-style="cartoon" class="active">лента</button><button data-style="stick">атомы</button><button data-style="sphere">сферы</button></span>
    <button class="btn" id="btn-spin">Вращать</button>
    <button class="btn" id="btn-zin">Приблизить</button>
    <button class="btn" id="btn-zout">Отдалить</button>
    <button class="btn" id="btn-reset">Сброс</button>
    <button class="btn" id="btn-fix" title="Снимок текущего вида — попадает в отчёт">Зафиксировать вид</button>
    <button class="btn" id="btn-pdb" title="Скачать исходный файл структуры">Скачать файл</button>
  </div>`;
}
function bindViewer(holder, defaultKey) {
  if (!holder || !window.$3Dmol) return;
  VIEW = { holder, viewer: window.$3Dmol.createViewer(holder, { backgroundColor: "#F7F4FC" }), key: defaultKey, spin: false };
  showStruct(defaultKey);
  $("#btn-spin").addEventListener("click", (e) => { VIEW.spin = !VIEW.spin; VIEW.viewer.spin(VIEW.spin ? "y" : false); e.target.textContent = VIEW.spin ? "Стоп" : "Вращать"; });
  $("#btn-zin").addEventListener("click", () => { VIEW.viewer.zoom(1.6); VIEW.viewer.render(); });
  $("#btn-zout").addEventListener("click", () => { VIEW.viewer.zoom(0.7); VIEW.viewer.render(); });
  $("#btn-reset").addEventListener("click", () => { VIEW.viewer.zoomTo(); VIEW.viewer.render(); });
  $("#btn-fix").addEventListener("click", () => {
    const uri = VIEW.viewer.pngURI(false, "image/png");
    __structThumbs[VIEW.key] = uri;
    const slot = $("#fig-slot");
    if (slot) slot.innerHTML = `<img src="${uri}" alt="Зафиксированный вид ${esc(STRUCTS[VIEW.key].pdb)}"><div class="viewer-caption">Зафиксированный вид · ${esc(STRUCTS[VIEW.key].pdb)} · ${esc(STRUCTS[VIEW.key].target)}. RUO.</div>`;
  });
  $("#btn-pdb").addEventListener("click", () => {
    const key = VIEW.key, s = STRUCTS[key];
    const blob = new Blob([window.PROTEINS[key]], { type: s.fmt === "cif" ? "chemical/x-cif" : "chemical/x-pdb" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob); a.download = s.pdb + (s.fmt === "cif" ? ".cif" : ".pdb");
    a.click(); URL.revokeObjectURL(a.href);
  });
  $$("#style-seg button").forEach((b) => b.addEventListener("click", () => { $$("#style-seg button").forEach((x) => x.classList.toggle("active", x === b)); paintStruct(); }));
}
/* снимок структуры для отчёта — офскрин-рендер */
async function structThumb(key) {
  if (__structThumbs[key]) return __structThumbs[key];
  try {
    const txt = await loadProtein(key);
    const holder = document.createElement("div");
    holder.style.cssText = "position:fixed;left:-4000px;top:0;width:420px;height:340px;";
    document.body.appendChild(holder);
    const v = window.$3Dmol.createViewer(holder, { backgroundColor: "#F7F4FC" });
    v.addModel(txt, STRUCTS[key].fmt);
    const spec = STRUCTS[key];
    v.setStyle({}, { cartoon: { color: "spectrum" } });
    if (spec.resn) v.setStyle({ resn: spec.resn }, { stick: { radius: 0.3, color: "#B3261E" } });
    if (spec.special === "pd1pembo") { v.setStyle({}, {}); v.setStyle({ chain: "H" }, { cartoon: { color: "#3B47E5" } }); v.setStyle({ chain: "L" }, { cartoon: { color: "#7A64B5" } }); v.setStyle({ chain: "A" }, { cartoon: { color: "#1E7A45" } }); }
    v.zoomTo(); v.render();
    await new Promise((r) => setTimeout(r, 300));
    const uri = v.pngURI(false, "image/png");
    document.body.removeChild(holder);
    __structThumbs[key] = uri;
    return uri;
  } catch (e) { blog("thumb err " + key + ": " + e.message); return null; }
}

/* ---------- вид: Молекулы (§10.2) + биохимический 3D-отдел ---------- */
routes.molecules = function (id) {
  if (id && id.startsWith("p-")) return moleculeCard(id);
  const main = $("#view");
  const q = molFilter.trim().toLowerCase();
  const cand = curCand();
  const ce = CE(cand.pid);
  const rows = (STATE.decisions || [])
    .filter((d) => !q || String(d.pid).includes(q) || String(d.label || "").toLowerCase().includes(q) || String(d.basis || "").toLowerCase().includes(q))
    .map((d) => `
      <tr><td class="sticky-col"><a class="mono" style="font-size:12px;color:var(--accent)" href="#/molecules/${esc(d.pid)}">${esc(d.pid)}</a></td>
      <td>${CE(d.pid) ? `<b>${esc(CE(d.pid).short)}</b> · ` : ""}${d.label ? esc(d.label) : na("не сопоставлено")}</td><td>${badge(d.action)}</td>
      <td class="num">${d.competitor_count != null ? d.competitor_count : "—"}</td><td>${d.launch_year != null ? d.launch_year : "—"}</td>
      <td>${esc(String(d.basis || "").slice(0, 110))}…</td></tr>`).join("");
  const labels = Object.entries(STATE.mol_labels || {});
  const bio = ce ? biochemSection(ce) : `<div class="panel">Для текущего кандидата молекулярный профиль не собран — выберите кандидата в шапке (акситиниб или сарупариб имеют профили; наблюдательная когорта — «не лекарственная программа»).</div>`;
  main.innerHTML = `
    ${candBanner()}
    <div class="view-head"><h2>Молекулы</h2><span class="sub">решено программ: ${STATE.counts.programs} · кластеров молекул: ${STATE.counts.clusters} · биохимический 3D-отдел — по выбранному кандидату</span></div>
    <div class="filters"><label>Поиск: <input id="mol-q" value="${esc(molFilter)}" placeholder="pid, метка, основание"></label>
      <span class="tbl-count">показано: ${q ? "по фильтру" : "все"}</span></div>
    <div class="tbl-wrap" style="max-height:340px"><table class="tbl">
      <thead><tr><th>Программа</th><th>Молекула (метка из записей)</th><th>Действие</th><th>Конкуренты II/III</th><th>Год запуска (допущение)</th><th>Основание</th></tr></thead>
      <tbody>${rows}</tbody></table></div>
    <h3 style="margin:14px 0 6px">Метки кластеров молекул среза (${labels.length})</h3>
    <div class="tbl-wrap" style="max-height:220px"><table class="tbl">
      <thead><tr><th>mol_id</th><th>Метка</th></tr></thead>
      <tbody>${labels.slice(0, 200).map(([mid, lab]) => `<tr><td class="mono">${esc(mid)}</td><td>${esc(lab)}</td></tr>`).join("")}</tbody></table></div>
    ${bio}`;
  $("#mol-q").addEventListener("input", (e) => { molFilter = e.target.value; routes.molecules(); });
  const holder = $("#viewer3d");
  if (holder && window.$3Dmol) {
    bindViewer(holder, ce && ce.structures && ce.structures.length ? ce.structures[0].key : "ar");
    $$("[data-struct]").forEach((tr) => tr.addEventListener("click", () => showStruct(tr.dataset.struct)));
  }
  bindSref(main);
};
/* биохимический 3D-отдел: структуры кандидата + селективность + фолдинг */
function biochemSection(ce) {
  const structs = (ce.structures || []).map((s) => {
    const spec = STRUCTS[s.key] || {};
    return `<tr data-struct="${s.key}" class="${s.key === curStruct ? "sel" : ""}" style="cursor:pointer">
      <td class="mono">${esc(s.pdb)}</td><td>${esc(s.target)}</td><td>${esc(s.method || "рентгеновская кристаллография")}</td>
      <td class="num">${(s.resolution_A || spec.resolution_A) ? (s.resolution_A || spec.resolution_A).toFixed(1) + " Å" : "нет данных"}</td><td>${esc(s.ligand || "—")}</td>
      <td class="mono" title="UniProt ${esc(s.uniprot || "")}">${esc(s.uniprot || "—")}</td></tr>`;
  }).join("");
  const selRows = (ce.selectivity || []).map((r) => `<tr><td>${esc(r[0])}</td><td>${esc(r[1])}</td><td>${esc(r[2] || "—")}</td></tr>`).join("");
  const refs = (ce.sources || []).map((s) => `<li><a href="${esc(s[1])}" target="_blank" rel="noopener">${esc(s[0])}</a> <span class="tbl-count">(обращение 04.12.2026)</span></li>`).join("");
  return `
  <div class="panel"><h3>Биохимический 3D-отдел — ${esc(ce.short)}</h3>
    <div class="struct-grid">
      <div>
        <h4 style="margin:4px 0 6px">Экспериментальные структуры (RCSB, ленивая загрузка)</h4>
        ${structs ? `<div class="tbl-wrap" style="max-height:180px"><table class="tbl">
          <thead><tr><th>PDB</th><th>Мишень</th><th>Метод</th><th>Разрешение</th><th>Лиганд</th><th>UniProt</th></tr></thead>
          <tbody>${structs}</tbody></table></div>` : na("для кандидата структур не подобрано (не лекарственная программа или структура не депонирована)")}
        ${viewerTools()}
        <p id="struct-caption" class="viewer-caption"></p>
        <p class="assumption-note">${esc(ce.folding_note || "Фолдинг-расчёт не выполнялся.")}</p>
        <h4 style="margin:10px 0 6px">Селективность / биохимия мишени</h4>
        ${selRows ? `<table class="tbl"><thead><tr><th>Мишень / параметр</th><th>Значение</th><th>Источник</th></tr></thead><tbody>${selRows}</tbody></table>` : na("панель селективности не собрана")}
        ${refs ? `<h4 style="margin:10px 0 6px">Источники профиля</h4><ul style="margin:0;padding-left:18px">${refs}</ul>` : ""}
      </div>
      <div>
        <div class="viewer-box"><div id="viewer3d"></div></div>
        <div class="figure-slot" id="fig-slot"><div class="ph">Вид не зафиксирован. «Зафиксировать вид» — рисунок попадёт в отчёт по кандидату.</div></div>
      </div>
    </div></div>`;
}
/* ---------- вид: 3D и фолдинг — отдельный биохимический отдел ---------- */
const CASE_REF_STRUCTS = [
  { key: "ar", why: "осевой справочник кейса (РПЖ): лиганд-связывающий домен AR" },
  { key: "psma", why: "осевой справочник кейса: PSMA с лигандом YC2" },
  { key: "parp1", why: "осевой справочник: PARP1 (контекст PARP-класса)" },
];
routes.bio3d = function () {
  const main = $("#view");
  const cand = curCand();
  const ce = CE(cand.pid);
  const groups = candList().map((p, i) => {
    const c = CE(p.pid);
    return { pid: p.pid, n: i + 1, label: c ? c.short : (p.label || p.pid), structs: c ? (c.structures || []) : [], sel: c ? (c.selectivity || []) : [], folding: c ? (c.folding_note || "") : "" };
  }).filter((g) => g.structs.length);
  const refRows = CASE_REF_STRUCTS.map((r) => {
    const s = STRUCTS[r.key];
    return `<tr data-struct="${r.key}" class="${r.key === curStruct ? "sel" : ""}" style="cursor:pointer">
      <td class="mono">${esc(s.pdb)}</td><td>${esc(s.target)}</td><td>справочник кейса</td>
      <td class="num">${s.resolution_A ? s.resolution_A.toFixed(1) + " Å" : "—"}</td><td>${esc(r.why)}</td></tr>`;
  }).join("");
  const candRows = groups.flatMap((g) => g.structs.map((s) => {
    const spec = STRUCTS[s.key] || {};
    return `<tr data-struct="${s.key}" class="${s.key === curStruct ? "sel" : ""}" style="cursor:pointer">
      <td class="mono">${esc(s.pdb)}</td><td>${esc(s.target)}</td><td>${g.n}. ${esc(g.label)}</td>
      <td class="num">${(s.resolution_A || spec.resolution_A) ? (s.resolution_A || spec.resolution_A).toFixed(1) + " Å" : "—"}</td>
      <td>${esc(s.ligand || "—")}</td><td class="mono">${esc(s.uniprot || spec.uniprot || "—")}</td><td>${esc(s.cite || spec.cite || "—")}</td></tr>`;
  })).join("");
  main.innerHTML = `
    ${candBanner()}
    <div class="view-head"><h2>3D и фолдинг — биохимический отдел</h2>
      <span class="sub">экспериментальные структуры RCSB (ленивая загрузка), селективность мишеней, статус расчёта фолдинга · RUO</span></div>
    <div class="cols-2r">
      <div>
        <div class="panel"><h3>Каталог структур кандидатов</h3>
          <div class="tbl-wrap" style="max-height:240px"><table class="tbl">
            <thead><tr><th>PDB</th><th>Мишень / комплекс</th><th>Кандидат</th><th>Разрешение</th><th>Лиганд</th><th>UniProt</th><th>Источник</th></tr></thead>
            <tbody>${candRows}</tbody></table></div>
        </div>
        <div class="panel"><h3>Справочные структуры кейса</h3>
          <div class="tbl-wrap" style="max-height:150px"><table class="tbl">
            <thead><tr><th>PDB</th><th>Мишень</th><th>Роль</th><th>Разрешение</th><th>Почему в кейсе</th></tr></thead>
            <tbody>${refRows}</tbody></table></div>
        </div>
        <div class="panel"><h3>Фолдинг — статус по каждой мишени</h3>
          <div class="tbl-wrap"><table class="tbl"><thead><tr><th>Мишень / комплекс</th><th>Эксперимент</th><th>Расчётный фолдинг</th><th>AFDB-модель (справочно)</th></tr></thead>
          <tbody>
            <tr><td>VEGFR2 (акситиниб)</td><td>${stMark("ok", "4AGC, 2,0 Å — карман определён")}</td><td>не выполнялся — избыточен при экспериментальной структуре</td><td class="mono">AF-P35968-F1</td></tr>
            <tr><td>PARP1 (сарупариб)</td><td>${stMark("ok", "9ETQ, 1,59 Å")}</td><td>не выполнялся; селективность объяснена биохимически (Illuzzi 2022)</td><td class="mono">AF-P09874-F1</td></tr>
            <tr><td>PD-1 + пембролизумаб</td><td>${stMark("ok", "5JXE, 2,9 Å")}</td><td>не выполнялся</td><td class="mono">AF-Q15116-F1</td></tr>
            <tr><td>Nectin-4 (ADC)</td><td>${stMark("ok", "4FRW, D1–D2")}</td><td>не выполнялся; ADC целиком не кристаллизуется</td><td class="mono">AF-Q96N19-F2</td></tr>
            <tr><td>AR / PSMA (справочник)</td><td>${stMark("ok", "1E3G / 3D7H")}</td><td>не выполнялся</td><td class="mono">AF-P10275 / AF-Q04609</td></tr>
          </tbody></table></div>
          <p class="assumption-note">Прогон AlphaFold на своих весах (ab initio) — TODO_HUMAN: требует GPU-ресурсов и утверждённой методики. AFDB-модели указаны справочно, в интерфейсе не загружались. Структурные данные — справочный контекст отбора, не клиническое доказательство (RUO).</p>
        </div>
        <div class="panel"><h3>Селективность / биохимия мишеней</h3>
          ${(() => {
            const rows = groups.flatMap((g) => (g.sel || []).map((r) => `<tr><td>${esc(g.label)}</td><td>${esc(r[0])}</td><td>${esc(r[1])}</td><td>${esc(r[2] || "—")}</td></tr>`));
            return rows.length ? `<div class="tbl-wrap"><table class="tbl"><thead><tr><th>Кандидат</th><th>Мишень / параметр</th><th>Значение</th><th>Источник</th></tr></thead><tbody>${rows.join("")}</tbody></table></div>` : na("панели селективности не собраны");
          })()}
        </div>
      </div>
      <div>
        <div class="panel"><h3>Просмотрщик (RCSB, локально)</h3>
          <div class="viewer-box"><div id="viewer3d"></div></div>
          ${viewerTools()}
          <p id="struct-caption" class="viewer-caption"></p>
          <div class="figure-slot" id="fig-slot"><div class="ph">Вид не зафиксирован. «Зафиксировать вид» — снимок уйдёт в отчёт кандидата.</div></div>
        </div>
        <div class="panel"><h3>Галерея снимков структур</h3>
          <p class="tbl-count">Снимки строятся локально при первом открытии вкладки; клик — загрузить структуру в просмотрщик.</p>
          <div class="thumb-grid" id="thumb-grid"><div class="tbl-count">рендер…</div></div>
        </div>
      </div>
    </div>`;
  const holder = $("#viewer3d");
  if (holder && window.$3Dmol) {
    const firstKey = (ce && ce.structures && ce.structures.length) ? ce.structures[0].key : "ar";
    bindViewer(holder, firstKey);
    $$("[data-struct]").forEach((tr) => tr.addEventListener("click", () => showStruct(tr.dataset.struct)));
  }
  // галерея снимков — асинхронно
  (async () => {
    const grid = $("#thumb-grid");
    if (!grid) return;
    const keys = Array.from(new Set([
      ...groups.flatMap((g) => g.structs.map((s) => s.key)),
      ...CASE_REF_STRUCTS.map((r) => r.key),
    ]));
    const parts = [];
    for (const k of keys) {
      const uri = await structThumb(k);
      const s = STRUCTS[k];
      const body = uri
        ? `<img data-thumb="${k}" src="${uri}" alt="${esc(s.pdb)}">`
        : `<div class="ph" data-thumb="${k}" title="снимок не построен — откройте структуру в просмотрщике">снимок не построен</div>`;
      parts.push(`<figure class="fig thumb">${body}<figcaption class="mono">${esc(s.pdb)} · ${esc((s.target || "").slice(0, 40))}</figcaption></figure>`);
      grid.innerHTML = parts.join("");
    }
    $$("[data-thumb]", grid).forEach((el) => el.addEventListener("click", () => showStruct(el.dataset.thumb)));
  })();
  bindSref(main);
};

function moleculeCard(pid) {
  const main = $("#view");
  const d = (STATE.decisions || []).find((x) => x.pid === pid) || { pid };
  const dossier = (STATE.dossiers || {})[pid];
  const ce = CE(pid);
  main.innerHTML = `
    ${candBanner()}
    <div class="view-head"><h2>Программа ${esc(pid)}</h2>
      <span class="sub">${ce ? esc(ce.short) + " · " : ""}${d.label ? esc(d.label) : "метка не определена"} · действие: ${badge(d.action)}</span>
      ${dossier ? `<a href="#/dossier/${esc(pid)}">открыть досье</a>` : ""}</div>
    ${ce ? `<div class="panel"><h3>Идентификация</h3>${kv([
      ["Что это", esc(ce.identity.what)],
      ["Рекорд", recordLink(ce.identity.record)],
      ["Спонсор события", esc(ce.identity.sponsor || ce.identity.sponsor_event || "—")],
      ["Характер", esc(ce.identity.nature || "лекарственная программа")],
      ["Показание", esc(ce.identity.indication || "—")]])}</div>
    <div class="panel axes"><h3>Сводка по 4 осям кейса</h3><div class="axes-grid">
      <div class="axis"><b>Клинические данные</b><p>${esc(ce.axes.clinic)}</p></div>
      <div class="axis"><b>Конкуренты</b><p>${esc(ce.axes.competitors)}</p></div>
      <div class="axis"><b>Российская практика</b><p>${esc(ce.axes.rf)}</p></div>
      <div class="axis"><b>Возможности компании</b><p>${esc(ce.axes.company)}</p></div></div></div>
    ${biochemSection(ce)}` : ""}
    <div class="panel"><h3>Артефакт решателя</h3>${kv([
      ["Действие", badge(d.action)],
      ["Основание", esc(d.basis || "—")],
      ["Конкуренты II/III", d.competitor_count != null ? d.competitor_count : na("")],
      ["Год запуска", d.launch_year != null ? d.launch_year + " (допущение)" : na("")]])}</div>
    ${dossier ? dossierBody(pid, dossier) : na("досье для программы не формировалось")}`;
  const holder = $("#viewer3d");
  if (holder && window.$3Dmol && ce && ce.structures && ce.structures.length) {
    bindViewer(holder, ce.structures[0].key);
    $$("[data-struct]").forEach((tr) => tr.addEventListener("click", () => showStruct(tr.dataset.struct)));
  }
  bindSref(main);
}

/* ---------- досье: вкладки кейса + интерактив (§8) ---------- */
function calcInputs(pid) {
  const d = (STATE.dossiers || {})[pid];
  const f = ((d || {}).decision || {}).facts || {};
  const elRaw = store.get("radar.eligible." + pid, null);
  const elVal = elRaw ? (typeof elRaw === "object" ? Number(elRaw.value || 0) : Number(elRaw)) : 0;
  return {
    thresholds: f.thresholds || { revenue_watch: "10000000", treated_watch: "100" },
    stored_action: ((d || {}).decision || {}).action || "watch",
    rd: (d || {}).ru_demand || {},
    eligible: elVal,
    price: store.get("radar.price." + pid, 50000),
    share: store.get("radar.share." + pid, 0.2),
    access: store.get("radar.access." + pid, Number(f.rd_access || (d && d.ru_demand && d.ru_demand.access_share) || 0.6)),
    packs: store.get("radar.packs." + pid, 6),
  };
}
const DOS_TABS = [
  ["cogorta", "Когорта"], ["preparat", "Препарат"], ["voronka", "Воронка и пересчёт"],
  ["dokaz", "Доказательства"], ["rf", "Потребность в РФ"], ["gipoteza", "Продуктовая гипотеза"],
  ["meh3d", "Механизм и 3D"], ["konkpravo", "Конкуренты и права"], ["probely", "Пробелы и источники"],
];
routes.dossier = function (pid) {
  const S = STATE;
  const main = $("#view");
  const ids = Object.keys(S.dossiers || {});
  if (!CURPID || !S.dossiers[CURPID]) {
    if (pid && S.dossiers[pid]) CURPID = pid;
    else CURPID = ids[0] || candList()[0]?.pid || null;
  }
  if (!CURPID) { main.innerHTML = `<div class="panel">Досье в прогоне не формировались.</div>`; return; }
  const d = S.dossiers[CURPID];
  const ce = CE(CURPID);
  const tabs = DOS_TABS.map(([k, t]) => `<button data-dtab="${k}" class="${k === dosTab ? "active" : ""}">${t}</button>`).join("");
  main.innerHTML = `
    ${candBanner()}
    <div class="view-head"><h2>Досье · ${ce ? esc(ce.short) : esc((d.molecule || CURPID).slice(0, 40))}</h2>
      <span class="sub">${badge((d.decision || {}).action)} · по состоянию на ${esc(d.as_of)} · сформировано кодом из артефактов прогона + ручной ресёрч 04.12.2026</span></div>
    <nav class="dos-tabs">${tabs}</nav>
    <div id="dos-body"></div>
    <h3 style="margin:14px 0 6px">Доказательства — формат реестра заказчика (справочно, AR-класс)</h3>
    <div id="ev-trials"></div>`;
  $$("[data-dtab]").forEach((b) => b.addEventListener("click", () => { dosTab = b.dataset.dtab; routes.dossier(pid); }));
  renderDosTab(CURPID, d, ce);
  renderTrialsTable($("#ev-trials"), {});
  bindSref(main);
};
function renderDosTab(pid, d, ce) {
  const body = $("#dos-body");
  const dec = d.decision || {};
  if (dosTab === "cogorta") {
    const bio = ((d.cohort || {}).biomarkers) || {};
    const bioRows = Object.entries(bio).map(([k, v]) => `<tr><td>${esc(k)}</td><td>${fieldSt(v)}</td></tr>`).join("");
    const ceBio = ce && ce.identity && ce.identity.indication ? `<div class="caveat okay"><b>Ресёрч по кандидату:</b> ${esc(ce.identity.indication)} — ось HRR/BRCA прямо соответствует биомаркерам когорты. PETRA включал пациентов с мутациями BRCA1/2, PALB2, RAD51C/D (AACR 2024).</div>` : "";
    body.innerHTML = `<div class="panel"><h3>Когорта (артефакт cohort)</h3>
      ${kv([["Состояние болезни", fieldSt((d.cohort || {}).disease_state)],
            ["Линия терапии", fieldSt((d.cohort || {}).line_of_therapy)],
            ["Метастазы", fieldSt((d.cohort || {}).metastasis)],
            ["Ключ когорты", `<span class="mono" style="font-size:12px">${esc((d.cohort || {}).cohort_key || "—")}</span>`]])}
      <table class="tbl" style="margin-top:6px"><thead><tr><th>Биомаркер</th><th>Статус</th></tr></thead><tbody>${bioRows}</tbody></table></div>
      ${ceBio || ""}`;
  } else if (dosTab === "preparat") {
    body.innerHTML = `<div class="panel"><h3>Препарат (карточка)</h3>
      ${ce ? kv([
        ["Что это", esc(ce.identity.what)],
        ["Рекорд/событие", recordLink(ce.identity.record)],
        ["Спонсор", esc(ce.identity.sponsor_event || ce.identity.sponsor || "—")],
        ["Характер", esc(ce.identity.nature || "лекарственная программа")],
        ["Мишень", esc((ce.mechanism || {}).target || "—")],
        ["Модальность", esc((ce.mechanism || {}).modality || "—")],
        ["Путь", esc((ce.mechanism || {}).pathway || "—")],
        ["ICD-10", esc((ce.mechanism || {}).icd10 || "—")]]) : kv([
        ["Молекула (метка)", esc(d.molecule || "—")],
        ["Схема", esc(((d.regimen || {}).administration) || "—")],
        ["Сравниваемые режимы", ((d.regimen || {}).comparator_regimens || []).length ? esc((d.regimen || {}).comparator_regimens.join("; ")) : na("не определено")]])}
    </div>
    <div class="panel"><h3>Решение (decide) — «Решение восстановимо»</h3>${restorable(dec, d)}</div>`;
  } else if (dosTab === "voronka") {
    const calc = calcInputs(pid);
    const hint = ce && ce.funnel ? `<div class="caveat okay"><b>Ресёрч по кандидату:</b> численность (оц.): ${esc(ce.funnel.eligible_calc || "не определено")}${ce.funnel.eligible_basis ? ` · базис: ${esc(ce.funnel.eligible_basis)}` : ""}</div>` : "";
    body.innerHTML = `<div class="panel"><h3>Воронка и живой пересчёт (п. 7–15)</h3>
      ${funnelBlock(pid, calc)}
      <div style="margin-top:8px;display:flex;gap:8px;flex-wrap:wrap">
        <button class="btn" id="f-case">Учебный пример кейса (1000 × 60% × 20% × 6 уп. × 40 тыс.)</button>
        ${ce && ce.funnel && ce.funnel.eligible_default ? `<button class="btn" id="f-cand">Загрузить оценку кандидата (${fmtInt(ce.funnel.eligible_default)})</button>` : ""}
      </div>
      <div style="margin-top:6px" id="funnel-fig"></div>
    </div>${hint}`;
    wireCalc(pid, calc);
    const bCase = $("#f-case");
    if (bCase) bCase.addEventListener("click", () => {
      const F = window.CASE_DEMO_FUNNEL;
      store.set("radar.eligible." + pid, { value: F.eligible, source: F.source, as_of: "2026-11-21" });
      store.set("radar.price." + pid, F.price); store.set("radar.share." + pid, F.share);
      store.set("radar.access." + pid, F.access); store.set("radar.packs." + pid, F.packs);
      routes.dossier(pid);
    });
    const bCand = $("#f-cand");
    if (bCand) bCand.addEventListener("click", () => {
      const F = ce.funnel;
      store.set("radar.eligible." + pid, { value: F.eligible_default, source: F.eligible_basis, as_of: "2026-12-04" });
      if (F.price_default) store.set("radar.price." + pid, F.price_default);
      if (F.packs_default) store.set("radar.packs." + pid, F.packs_default);
      routes.dossier(pid);
    });
  } else if (dosTab === "dokaz") {
    body.innerHTML = `<div class="panel"><h3>Доказательства кандидата (ресёрч 04.12.2026)</h3>
      ${ce && ce.evidence && ce.evidence.length ? `<div class="tbl-wrap"><table class="tbl">
        <thead><tr><th>Исследование</th><th>Фаза</th><th>Популяция</th><th>Сравнение</th><th>Результат</th><th>Одобрение/статус</th></tr></thead>
        <tbody>${ce.evidence.map((r) => `<tr><td>${esc(r[0])}</td><td>${esc(r[1])}</td><td>${esc(r[2])}</td><td>${esc(r[3])}</td><td>${gloss(r[4])}</td><td>${esc(r[5] || "—")}</td></tr>`).join("")}</tbody></table></div>` : na("реестр не собран")}
    </div>
    <div class="panel"><h3>Доказательства артефакта</h3>${evidenceBlock(d)}</div>`;
  } else if (dosTab === "rf") {
    const calc = calcInputs(pid);
    body.innerHTML = `<div class="panel"><h3>Потребность РФ (calc, артефакт)</h3>
      ${kv(Object.entries(d.ru_demand || {}).filter(([k]) => k !== "assumption_keys").map(([k, v]) => [esc(k), `<span class="fv-assumption" title="допущение прогона">${esc(showVal(v))}</span>`]))}
      <p class="assumption-note">Ключи допущений: ${esc((d.assumption_keys || []).join(", "))}</p></div>
    <div class="panel"><h3>Российская практика (ресёрч)</h3>
      ${ce ? kv([
        ["Регистрация РФ", esc((ce.axes.rf || "").slice(0, 240))],
        ["Цены", esc((ce.market || {}).rf_price || "нет данных")],
        ["Эпидемиология", esc((ce.market || {}).rf_incidence || (ce.market || {}).rf_cohort_calc || "—")]]) : na("ресёрч не собран")}</div>`;
  } else if (dosTab === "gipoteza") {
    const hyp = d.product_hypothesis || {};
    body.innerHTML = `<div class="panel"><h3>Продуктовая гипотеза (артефакт)</h3>${kv([
      ["Гипотеза", esc(hyp.statement || "—")],
      ["Следующий шаг", esc(hyp.next_step || "—")],
      ["Условие пересмотра", esc(hyp.revisit_condition || "—")]])}
    <p class="assumption-note">Кейс-связка: ${ce ? esc(CE(pid) ? (ce.verdict_hint || "") : "") : "—"}</p></div>
    <div class="panel"><h3>Рыночный потенциал (артефакт + ресёрч)</h3>
      ${kv([["Рынок РФ (артефакт)", esc((d.market_potential || {}).rf_market || "данных нет")],
            ["Мировой рынок", esc((d.market_potential || {}).world_market || "данных нет")],
            ["Патентная защита", esc((d.market_potential || {}).patent_protection || "данных нет")]])}
      ${ce && ce.market ? `<table class="tbl" style="margin-top:8px"><thead><tr><th>Показатель</th><th>Значение (ресёрч 04.12.2026)</th></tr></thead><tbody>
        ${Object.entries(ce.market).map(([k, v]) => `<tr><td>${esc(k)}</td><td>${esc(v || "—")}</td></tr>`).join("")}</tbody></table>` : ""}</div>`;
  } else if (dosTab === "meh3d") {
    body.innerHTML = `<div class="panel"><h3>Механизм (OncoCore + ресёрч)</h3>${kv([
      ["ICD-10", esc((d.mechanism || {}).icd10 || "—")],
      ["Мишень (артефакт)", ((d.mechanism || {}).genes || []).length ? esc((d.mechanism || {}).genes.join(", ")) : na("мишень не определена в прогоне")],
      ["Мишень (ресёрч)", ce && ce.mechanism ? esc(ce.mechanism.target) : "—"],
      ["Модальность", ce && ce.mechanism ? esc(ce.mechanism.modality) : "—"],
      ["Статус снапшота", esc((d.mechanism || {}).status || "—")],
      ["Примечание", esc((d.mechanism || {}).note || "—")]])}</div>
    ${ce && ce.structures && ce.structures.length ? biochemSection(ce) : `<div class="panel">${stMark("unk", "структура мишени для кандидата не подобрана (не лекарственная программа или нет депонированной структуры)")} <p class="assumption-note">Расчёт структуры (фолдинг): не выполнялся.</p></div>`}`;
    const holder = $("#viewer3d");
    if (holder && window.$3Dmol && ce && ce.structures && ce.structures.length) {
      bindViewer(holder, ce.structures[0].key);
      $$("[data-struct]").forEach((tr) => tr.addEventListener("click", () => showStruct(tr.dataset.struct)));
    }
  } else if (dosTab === "konkpravo") {
    body.innerHTML = `
      <div class="panel"><h3>Конкуренты (ресёрч 04.12.2026)</h3>
      ${ce && ce.competitors_list && ce.competitors_list.length ? `<div class="tbl-wrap"><table class="tbl">
        <thead><tr><th>Препарат / программа</th><th>Класс</th><th>Показание</th><th>Стадия прихода в РФ</th></tr></thead>
        <tbody>${ce.competitors_list.map((r) => `<tr><td>${esc(r[0])}</td><td>${esc(r[1])}</td><td>${esc(r[2])}</td><td><span class="st warn"><i></i>${esc(r[3])}</span></td></tr>`).join("")}</tbody></table></div>` : na("конкуренты по кандидату не собраны (наблюдательная программа)")}</div>
      <div class="panel"><h3>Права (ресёрч)</h3>
      ${ce && ce.rights && ce.rights.length ? `<table class="tbl"><tbody>${ce.rights.map((r) => `<tr><td>${esc(r[0])}</td><td>${esc(r[1])}</td></tr>`).join("")}</tbody></table>` : na("права не собраны")}
      <div class="panel" style="margin:10px 0 0"><h4 style="margin:0 0 6px">Права (артефакт)</h4><table class="tbl"><tbody>${Object.entries(d.rights || {}).map(([k, v]) => `<tr><td>${esc(k)}</td><td>${fieldSt(v)}</td></tr>`).join("")}</tbody></table></div></div>
      <div class="panel"><h3>Конкурентный борд линии (материалы заказчика «Регистрация РФ»)</h3>${competitorBoardTable()}</div>`;
  } else {
    const gaps = (d.gaps || []).map((g) => `<li><b>${esc(g.what)}</b> — влияет: ${esc(g.affects)}; закрытие: ${esc(g.how_to_close)}</li>`).join("");
    const refs = ce && ce.sources ? ce.sources.map((s) => `<li><a href="${esc(s[1])}" target="_blank" rel="noopener">${esc(s[0])}</a> <span class="tbl-count">(обращение 04.12.2026)</span></li>`).join("") : "";
    body.innerHTML = `<div class="panel"><h3>Пробелы досье</h3><ul style="margin:0;padding-left:18px">${gaps || "<li>нет</li>"}</ul>
      ${(d.unavailable || []).length ? `<p class="assumption-note">Недоступные источники: ${(d.unavailable || []).map((u) => esc(u.source_id || String(u))).join(", ")}</p>` : ""}</div>
      <div class="panel"><h3>Источники ресёрча кандидата</h3>${refs ? `<ul style="margin:0;padding-left:18px">${refs}</ul>` : na("ссылки не собраны")}</div>`;
  }
}
function restorable(dec, d) {
  const f = dec.facts || {};
  const sref = runRef("decide · " + (d.dossier_id || CURPID));
  return kv([
    ["Правило", `<span class="mono" style="font-size:12px">${esc((dec.triggered_rule_ids || []).join(", ") || "—")}</span>`],
    ["Входы", `конкурентов II/III: ${srefNum(sref, String(f.competitor_count != null ? f.competitor_count : "—"))} · год запуска: ${srefNum(sref, String(f.launch_year != null ? f.launch_year : "—"))} (допущение) · сопоставимость: ${esc(f.comparable || "unknown")}`],
    ["Пороги", `выручка ≥ ${srefNum(sref, fmtInt(Number((f.thresholds || {}).revenue_watch || 0)))} ₽ · пациентов ≥ ${srefNum(sref, fmtInt(Number((f.thresholds || {}).treated_watch || 0)))}`],
    ["Итог", `${badge(dec.action)} — ${esc(dec.primary_basis || "—")}`],
    ["Риск", esc(dec.primary_risk || "—")],
    ["Пересмотр", esc(dec.revisit_condition || "—")],
    ["Неопределённость клиники", dec.includes_clinical_uncertainty ? stMark("warn", "включена в решение") : "нет"],
    ["Ограничение прав", dec.includes_rights_limits ? stMark("warn", "включено") : "нет"],
    ["Восстановление", `любое число с подчёркиванием кликабельно: открывает запись, хэш цепочки прогона и три даты. ${srefBtn(sref, "открыть провенанс решения")}`],
  ]);
}
const srefNum = (ref, label) => `<button class="sref num-sref" data-sref='${esc(JSON.stringify(ref))}'>${esc(label)}</button>`;
function funnelBlock(pid, calc) {
  if (!(Number(calc.eligible) > 0)) {
    return `
    <div class="eligible-box">
      <span><b>Численность когорты</b> не определена — воронка не рассчитывается (D-UI-01).</span>
      <input id="e-value" type="number" min="1" placeholder="численность">
      <input id="e-source" placeholder="источник (например: оценка по табл. 51)">
      <button class="btn primary" id="e-save">Ввести допущение</button>
      <span class="hint">Значение сохраняется как допущение с пометкой; в отчёте помечается.</span>
    </div>
    <p class="assumption-note">Следствие (D-UI-01): без численности когорты пункты 8–12 и 15 — «не определено». Допущения из прогона: доступ ${Math.round(calc.access * 100)}%, доля ${Math.round(calc.share * 100)}%, цена ${fmtInt(calc.price)} ₽.</p>`;
  }
  return `
  <div class="funnel-line"><span class="k">Численность когорты (введено)</span><span class="v">${srefNum(runRef("вход воронки"), fmtInt(calc.eligible))} / год</span></div>
  <div class="funnel-line"><span class="k">Доля назначений (допущение)</span><span class="v">${Math.round(calc.share * 100)}%</span></div>
  <div class="funnel-line"><span class="k">Доступ к терапии (допущение)</span><span class="v">${Math.round(calc.access * 100)}%</span></div>
  <div class="funnel-line"><span class="k">Пациенты на терапии</span><span class="v" id="c-treated">—</span></div>
  <div class="funnel-line"><span class="k">Упаковок в год</span><span class="v" id="c-packs">—</span></div>
  <div class="funnel-line"><span class="k">Цена за упаковку (допущение)</span><span class="v" id="c-price">—</span></div>
  <div class="funnel-line"><span class="k">Выручка (базовый)</span><span class="v" id="c-rev">—</span></div>
  <div class="funnel-line"><span class="k">Пороги из решателя</span><span class="v">выручка ≥ ${fmtInt(Number(calc.thresholds.revenue_watch))} ₽ · пациентов ≥ ${fmtInt(Number(calc.thresholds.treated_watch))}</span></div>
  <div class="funnel-line"><span class="k">Действие (было → стало при пересчёте)</span><span class="v" id="c-verdict">—</span></div>
  <div class="explain" style="margin-top:8px;font-size:12px;border:1px solid #BFE0CB;background:var(--ok-bg);color:var(--ok);padding:6px 10px;border-radius:3px" id="c-explain">—</div>
  <div class="sliders calc-sliders" style="margin-top:10px">
    <div class="slider-row"><label>Цена за упаковку, ₽</label><input id="s-price" type="range" min="10000" max="200000" step="1000" value="${calc.price}"><output id="o-price">${fmtInt(calc.price)} ₽</output></div>
    <div class="slider-row"><label>Доля назначений</label><input id="s-share" type="range" min="0.02" max="0.5" step="0.01" value="${calc.share}"><output id="o-share">${Math.round(calc.share * 100)}%</output></div>
    <div class="slider-row"><label>Доступ к терапии</label><input id="s-access" type="range" min="0.1" max="0.95" step="0.01" value="${calc.access}"><output id="o-access">${Math.round(calc.access * 100)}%</output></div>
    <div class="slider-row"><label>Упаковок на пациента в год</label><input id="s-packs" type="range" min="1" max="24" step="1" value="${calc.packs}"><output id="o-packs">${calc.packs}</output></div>
  </div>
  <p class="assumption-note">Ползунки — допущения, изменяемы; численность — с источником. Правила порогов — из решателя (факты прогона).</p>`;
}
function wireCalc(pid, calc) {
  const eSave = $("#e-save");
  if (eSave) eSave.addEventListener("click", () => {
    const v = Number($("#e-value").value), s = $("#e-source").value.trim();
    if (!v || !s) { alert("Введите численность и источник."); return; }
    store.set("radar.eligible." + pid, { value: v, source: s, as_of: new Date().toISOString().slice(0, 10) });
    routes.dossier(pid);
  });
  const price = $("#s-price");
  if (!price) return;
  const upd = () => {
    const p = Number($("#s-price").value), sh = Number($("#s-share").value),
          ac = Number($("#s-access").value), pk = Number($("#s-packs").value);
    store.set("radar.price." + pid, p); store.set("radar.share." + pid, sh);
    store.set("radar.access." + pid, ac); store.set("radar.packs." + pid, pk);
    const elRaw = store.get("radar.eligible." + pid, null);
    const eligible = elRaw ? (typeof elRaw === "object" ? Number(elRaw.value || 0) : Number(elRaw)) : 0;
    const treated = Math.round(eligible * sh * ac);
    const packs = treated * pk;
    const rev = packs * p;
    $("#o-price").textContent = fmtInt(p) + " ₽";
    $("#o-share").textContent = Math.round(sh * 100) + "%";
    $("#o-access").textContent = Math.round(ac * 100) + "%";
    $("#o-packs").textContent = String(pk);
    $("#c-treated").textContent = fmtInt(treated);
    $("#c-packs").textContent = fmtInt(packs);
    $("#c-price").textContent = fmtInt(p) + " ₽";
    $("#c-rev").textContent = fmtInt(rev) + " ₽";
    const okRev = rev >= Number(calc.thresholds.revenue_watch), okT = treated >= Number(calc.thresholds.treated_watch);
    const verdict = okRev && okT ? "LICENSE" : "WATCH";
    $("#c-verdict").innerHTML = `${badge(calc.stored_action)} → ${badge(verdict)}`;
    $("#c-explain").innerHTML = okRev && okT
      ? `Пересчёт с допущениями: выручка ${fmtInt(rev)} ₽ ≥ порога ${fmtInt(Number(calc.thresholds.revenue_watch))} ₽ и пациентов ${fmtInt(treated)} ≥ ${fmtInt(Number(calc.thresholds.treated_watch))} — действие сменилось бы на LICENSE. В артефакте прогона (численность не определена) действие — ${calc.stored_action.toUpperCase()}.`
      : `Пересчёт с допущениями: порог не пройден (выручка ${fmtInt(rev)} ₽, пациентов ${fmtInt(treated)}) — действие ${verdict}.`;
    const fig = funnelSvg(eligible, treated, packs, rev, calc);
    const slot = $("#funnel-fig");
    if (slot) slot.innerHTML = fig;
  };
  ["s-price", "s-share", "s-access", "s-packs"].forEach((id) => $("#" + id).addEventListener("input", upd));
  upd();
}
function funnelSvg(eligible, treated, packs, rev, calc) {
  const steps = [
    ["Когорта, чел.", eligible, 6000],
    ["Назначено, чел.", treated, 3000],
    ["Упаковок/год", packs, 60000],
    ["Выручка, млн ₽", Math.round(rev / 100000) / 10, 500],
  ];
  const th = calc.thresholds;
  return `<svg viewBox="0 0 640 130" style="width:100%;height:auto" role="img" aria-label="Воронка расчёта">
    ${steps.map((s, i) => {
      const w = Math.max(6, Math.min(1, Number(s[1]) / Number(s[2] || 1)) * 400);
      return `<g transform="translate(0,${i * 32})">
        <text x="0" y="14" font-size="12" fill="#6B5E7E">${esc(s[0])}</text>
        <rect x="150" y="2" width="400" height="18" fill="#F3EFF9" stroke="#D9D2E4"/>
        <rect x="150" y="2" width="${w.toFixed(0)}" height="18" fill="#E4DBF2" stroke="#4B2A63" stroke-width="0.6"/>
        <text x="${150 + Math.min(w + 6, 340)}" y="15" font-size="11" fill="#1B1F24">${esc(fmtInt(Math.round(Number(s[1]) * 10) / 10))}</text>
      </g>`;
    }).join("")}
    <text x="150" y="128" font-size="11" fill="#9A6406">порог решателя: выручка ≥ ${esc(fmtInt(Number(th.revenue_watch) / 1e6))} млн ₽, пациентов ≥ ${esc(String(th.treated_watch))}</text>
  </svg>`;
}
function evidenceBlock(d) {
  let evBlock;
  try {
    const ev = JSON.parse(d.evidence_json == null ? "null" : d.evidence_json);
    if (ev && typeof ev === "object" && !Array.isArray(ev)) {
      evBlock = kv(Object.entries(ev).map(([k, v]) => [esc(k), esc(typeof v === "string" ? v : JSON.stringify(v))]));
    } else if (Array.isArray(ev) && ev.length) {
      evBlock = `<div class="tbl-wrap" style="max-height:260px"><table class="tbl"><thead><tr>${Object.keys(ev[0]).map((h) => `<th>${esc(h)}</th>`).join("")}</tr></thead><tbody>${ev.map((r) => `<tr>${Object.keys(ev[0]).map((h) => `<td>${esc(r[h] == null ? "—" : typeof r[h] === "object" ? JSON.stringify(r[h]) : String(r[h]))}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
    } else evBlock = na("доказательства не сформированы");
  } catch (e) {
    evBlock = `<pre style="font-size:11px;white-space:pre-wrap">${esc(String(d.evidence_json || "")).slice(0, 60000)}</pre>`;
  }
  return evBlock;
}

/* ---------- доказательства: реестр заказчика ---------- */
const NOSORT = new Set(["Результат этой точки", "OS", "ORR", "PR rate", "Безопасность"]);
function renderTrialsTable(root, opts) {
  const T = window.CUSTOMER;
  let rows = T.trials;
  if (opts && opts.inn) {
    const ki = new Set();
    (T.drugs || []).filter((d) => opts.inn === "AR-класс" ? ["абиратерон", "энзалутамид", "апалутамид", "даролутамид"].includes(d[0]) : d[0] === opts.inn)
      .forEach((d) => String(d[2]).split("; ").forEach((x) => x && ki.add(x)));
    rows = rows.filter((r) => ki.has(r[0]));
  }
  const st = (v) => {
    const s = String(v || "");
    if (s.startsWith("AVAILABLE")) return `<span class="st ok"><i></i>AVAILABLE</span>`;
    if (s === "NOT_EXTRACTED") return `<span class="st unk"><i></i>NOT_EXTRACTED</span>`;
    if (s.startsWith("NO_SIGNIFICANT")) return `<span class="st warn"><i></i>NO_SIGNIFICANT…</span>`;
    return `<span class="st unk"><i></i>${esc(s || "—")}</span>`;
  };
  root.innerHTML = `
    <div class="filters">
      <label>МНН (лист «Препараты»)
        <select id="t-inn"><option value="">все</option>${(T.drugs || []).map((d) => `<option value="${esc(d[0])}">${esc(d[0])}</option>`).join("")}</select></label>
      <span class="tbl-count">показано: ${rows.length} из ${T.trials.length} · сортировка по медианам OS/PFS запрещена правилом реестра</span>
    </div>
    <div class="tbl-wrap" style="max-height:520px"><table class="tbl" id="trials-table">
      <thead><tr>${T.trials_header.map((h) => `<th class="${NOSORT.has(h) ? "nosort" : "sortable"}">${h === "Результат этой точки" ? "Результат точки прогрессирования" : h}</th>`).join("")}</tr></thead>
      <tbody>${rows.map((r) => `<tr>${r.map((c, i) => {
        const h = T.trials_header[i] || "";
        const val = c == null ? "" : String(c);
        if (h === "ID") return `<td class="sticky-col">${esc(val)}</td>`;
        if (["Статус PFS", "Статус OS", "Статус ORR", "Статус PR", "Статус безопасности"].includes(h)) return `<td>${st(val)}</td>`;
        if (h === "Первичные источники") return `<td style="max-width:220px;font-size:11px;word-break:break-all">${esc(val)}</td>`;
        if (h === "N включённых") return `<td class="num">${val ? fmtInt(Number(val)) : ""}</td>`;
        return `<td>${gloss(val)}</td>`;
      }).join("")}</tr>`).join("")}</tbody></table></div>
    <div class="caveat"><b>Правила реестра заказчика:</b><ul>
      <li>Не ранжировать строки по медианам OS/PFS между разными исследованиями — популяции и точки различаются.</li>
      <li>Порядок в ячейке результата: сначала экспериментальная группа, затем контроль.</li>
      <li><b>NOT_EXTRACTED</b> — «Не извлечено из проверенного источника; не означает отсутствие эффекта или публикации».</li>
    </ul></div>`;
  const sel = $("#t-inn", root);
  sel.addEventListener("change", () => renderTrialsTable(root, { inn: sel.value || undefined }));
}
function competitorBoardTable() {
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
    const kis = drug ? String(drug[2]).split("; ").filter(Boolean) : [];
    const phases = Array.from(new Set((T.trials || []).filter((t) => kis.includes(t[0])).map((t) => String(t[3] || "")))).join(", ");
    const props = reg ? String(reg[1]) : "";
    let stage = "регистрация РФ не подтверждена";
    if (/действует с|ЛП-№|ЛП-00|П N/.test(props)) stage = "препарат присутствует в РФ (реквизиты найдены; ГРЛС не сверен)";
    else if (/ОХЛП|ЛВ|инструкц/i.test(props)) stage = "первичная ОХЛП найдена; РУ не сверен";
    return `
      <tr><td>${esc(b.inn)}</td><td>${esc(b.class_)}</td><td>${esc(b.line)}</td>
      <td class="mono" style="max-width:200px">${esc(kis.join(", "))}</td><td>${esc(phases || "—")}</td>
      <td style="max-width:230px">${esc(props || "нет данных")}</td><td>${esc((reg && reg[3]) || "—")}</td>
      <td><span class="st ${stage.startsWith("препарат") ? "err" : "warn"}"><i></i>${esc(stage)}</span></td></tr>`;
  }).join("");
  return `<div class="tbl-wrap" style="max-height:420px"><table class="tbl">
    <thead><tr><th>МНН / режим</th><th>Класс, мишень</th><th>Линии</th><th>КИ (реестр)</th><th>Фазы в мире</th><th>РФ: препарат и реквизиты</th><th>Уровень проверки</th><th>Стадия прихода в РФ</th></tr></thead>
    <tbody>${rows}</tbody></table></div>
  <div class="caveat"><b>Как читать:</b> стадии прихода выведены механически из листа «Регистрация РФ»; статус РУ у всех записей «не сверен» — ГРЛС был недоступен при проверке. Перед решением о производстве проверять РУ и даты конкурентов по ГРЛС напрямую.</div>`;
}

/* ---------- вид: Конкуренты по кандидату ---------- */
routes.competitors = function () {
  const main = $("#view");
  const cand = curCand();
  const ce = CE(cand.pid);
  const comp = (STATE.dossiers || {})[CURPID]?.competitors || {};
  const wpTop = (STATE.competitors || {}).world_programs_count;
  const wpCand = Array.isArray(comp.world_programs) ? comp.world_programs.length : wpTop;
  const ceRows = ce && ce.competitors_list && ce.competitors_list.length ? ce.competitors_list.map((r) => `
    <tr><td>${esc(r[0])}</td><td>${esc(r[1])}</td><td>${esc(r[2])}</td><td><span class="st warn"><i></i>${esc(r[3])}</span></td></tr>`).join("") : "";
  main.innerHTML = `
    ${candBanner()}
    <div class="view-head"><h2>Конкуренты по кандидату</h2>
      <span class="sub">программ II/III фазы в мире: ${wpCand != null ? wpCand : na("")} · данные по РФ: ${(comp.rf_data_available) ? "есть" : "не загружены"}</span></div>
    <div class="panel">${kv([
      ["Кандидат", ce ? `<b>${esc(ce.short)}</b> · ` + (cand.label ? esc(cand.label) : na("метка не сопоставлена")) : (cand.label ? esc(cand.label) : na("метка не сопоставлена"))],
      ["Действие решателя", badge(cand.action)],
      ["Давление конкурентов II/III фазы", cand.competitor_count != null ? stMark("warn", cand.competitor_count + " программ") : na("")],
      ["Классовый сигнал", ce ? esc((ce.axes || {}).competitors || "").slice(0, 240) : "—"],
      ["Пробелы справочников РФ", ((comp.gaps || []).map((g) => esc(g.source)).join(", ")) || na("")]])}
      <p class="assumption-note">Смысл для решения: пока численность когорты не определена и конкуренты присутствуют в рекомендациях РФ, решатель держит действие WATCH; при появлении данных пересчёт пересмотрит действие (recalc).</p>
    </div>
    ${ceRows ? `<h3 style="margin:12px 0 6px">Конкуренты кандидата — ресёрч 04.12.2026</h3>
    <div class="tbl-wrap"><table class="tbl"><thead><tr><th>Препарат / программа</th><th>Класс</th><th>Показание</th><th>Стадия прихода в РФ</th></tr></thead><tbody>${ceRows}</tbody></table></div>` : ""}
    <h3 style="margin:12px 0 6px">Борд линии: кто и на какой стадии в РФ (материалы заказчика, «Регистрация РФ»)</h3>
    ${competitorBoardTable()}`;
  bindSref(main);
};

/* ---------- вид: Рынок РФ ---------- */
routes.market = function () {
  const main = $("#view");
  const T = window.CUSTOMER;
  const cohortOptions = ["mHSPC", "nmCRPC (нмКРРПЖ)", "mCRPC", "Биохимический рецидив", "Локализованный РПЖ", "mRCC (C64, ресёрч)", "MIBC (C67, ресёрч)"];
  const researched = [
    ["mRCC (метастатический ПКР)", "≈4 800–6 000 чел./год", "24 200 новых C64 (2022, Росстат) × 20–25% mRCC — ОЦЕНКА, сверить с КР", "2026-12-04"],
    ["MIBC (мышечно-инвазивный РМП)", "≈4 000–5 000 чел./год", "≈20 300 новых C67 (2,9% × 698 693, glavonco-2024) × 20–25% MIBC — ОЦЕНКА", "2026-12-04"],
    ["mCRPC HRR-подгруппа", "нет данных", "подгруппы в табл. 51 отсутствуют; HRR-доля mCRPC ~20–25% по литературе — не сверкана", "—"],
  ];
  main.innerHTML = `
    ${candBanner()}
    <div class="view-head"><h2>Рынок РФ</h2><span class="sub">материалы заказчика 21.11.2026 · мировое поле — из артефактов прогона · численности C64/C67 — ресёрч 04.12.2026</span></div>
    <h3 style="margin-bottom:6px">1. Эпидемиология РПЖ в РФ, 2024 (материал заказчика)</h3>
    <div class="tbl-wrap"><table class="tbl"><thead><tr>${T.rf2024_header.map((h) => `<th>${h}</th>`).join("")}</tr></thead>
      <tbody>${T.rf2024.map((r) => `<tr><td>${esc(r[0])}</td><td class="num">${typeof r[1] === "number" ? fmtInt(r[1]) : esc(r[1])}</td><td>${esc(r[2])}</td><td class="num">${esc(r[3])}</td><td><a href="${esc(r[4])}" target="_blank" rel="noopener">glavonco.ru</a></td></tr>`).join("")}</tbody></table></div>
    <div class="caveat"><b>Оговорки заказчика (дословно):</b><ul>${T.rf2024_caveats.map((c) => `<li>${esc(c)}</li>`).join("")}</ul></div>
    <div class="panel" style="margin-top:10px"><h3>Численность когорт для воронки</h3>
      <p class="tbl-count">mHSPC/nmCRPC/mCRPC в табл. 51 отсутствуют. Ниже — добавленные вручную значения и оценки с источниками; каждая строка помечена «оценка» или «введено вручную».</p>
      <table class="tbl" style="margin-bottom:10px"><thead><tr><th>Когорта</th><th>Значение</th><th>Источник / способ</th><th>Дата</th></tr></thead>
        <tbody>${researched.map((r) => `<tr><td>${esc(r[0])}</td><td class="num">${esc(r[1])}</td><td>${esc(r[2])}</td><td class="mono">${esc(r[3])}</td></tr>`).join("")}</tbody>
        <tbody id="mi-rows"></tbody></table>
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
    <h3 style="margin-top:16px">4. Закупки и продажи</h3>
    <div class="panel"><span class="st err"><i></i>Выгрузка не загружена: файлы «Курсор»/ЕИС не предоставлены. Суммарные цифры рынка из открытых источников показываются отдельно, с источником и датой; сейчас их нет.</span></div>
    <h3 style="margin-top:16px">5. Фармэкономика — учебный пример заказчика</h3>
    <div class="panel" id="phex"></div>
    <h3 style="margin-top:16px">6. Патенты и права</h3>
    <div class="panel"><span class="st unk"><i></i>справочник патентов не загружен; сроки патентов по кандидатам — см. «Досье → Конкуренты и права» (ресёрч 04.12.2026, помечено «не сверен»)</span></div>`;
  renderMarketInputs(main);
  $("#coh-sel").addEventListener("change", (e) => {
    const v = e.target.value;
    const n = window.CUSTOMER.trials.filter((r) => String(r[4] || "").toLowerCase().includes(v.toLowerCase().replace(" (нмКРРПЖ)", ""))).length;
    $("#coh-info").textContent = `Когорта: ${v} · исследований в реестре заказчика: ${n} · численность: ${marketInputs[v] ? fmtInt(marketInputs[v].value) + " (введено, источник: " + marketInputs[v].source + ")" : "нет данных"}`;
  });
  $("#coh-sel").dispatchEvent(new Event("change"));
  renderPhex($("#phex"));
  bindSref(main);
};
function renderMarketInputs(main) {
  const rows = Object.entries(marketInputs).map(([k, v]) => `
    <tr><td>${esc(k)}</td><td class="num">${fmtInt(v.value)}</td><td>${esc(v.source)}</td><td class="mono">${esc(v.as_of)}</td></tr>`).join("");
  const el = $("#mi-rows", main);
  if (el) el.innerHTML = rows || `<tr><td colspan="4" class="fv-unknown">значений ещё нет — все воронки «не определено»</td></tr>`;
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

/* ---------- вид: Источники и статус ---------- */
function SOURCES_SUMMARY() {
  const b = STATE.sources.b;
  const c = { "готово": 0, "недоступен": 0 };
  Object.values(b).forEach((s) => { c[s.status === "ok" ? "готово" : "недоступен"]++; });
  const extra = { "готово": 6, "недоступен": 3, "не сверен": 1 };
  const total = { "готово": c["готово"] + extra["готово"], "недоступен": c["недоступен"] + extra["недоступен"], "не сверен": extra["не сверен"] };
  const n = total["готово"] + total["недоступен"] + total["не сверен"];
  return { total: n, text: `готово ${total["готово"]}, недоступен ${total["недоступен"]}, не сверен ${total["не сверен"]}` };
}
routes.sources = function () {
  const main = $("#view");
  const S = STATE;
  const kindMap = { ctgov: "США · реестр", chictr: "Китай · реестр", ictrp: "ICTRP · индекс ВОЗ", jrct: "Япония · реестр", cde: "Китай · реестр", jprn: "Япония · реестр", nmpa: "Китай · регулятор", purple_book: "США · регулятор", pmda: "Япония · регулятор", fda: "США · регулятор", publications: "Публикации" };
  const extra = [
    { id: "grls", name: "ГРЛС", kind: "Россия · справочник", loaded: "2026-11-21", count: "17 позиций", status: "не сверен", reason: "портал недоступен при проверке" },
    { id: "kr", name: "Клинические рекомендации (Минздав КР 12_4, RUSSCO 2025, ESMO 2026)", kind: "Россия · рекомендации", loaded: "2026-12-01", count: "версия v2", status: "готово", reason: "OncoCore снапшот v2" },
    { id: "kaprin", name: "Онкорегистр РФ (Каприн, Старинский, Шахзадова, 2025, табл. 51)", kind: "Россия · эпидемиология", loaded: "2026-11-21", count: "13 показателей", status: "готово", reason: "материалы заказчика, verbatim" },
    { id: "cursor", name: "«Курсор» (продажи)", kind: "Россия · продажи", loaded: "—", count: "0", status: "недоступен", reason: "выгрузка не загружена" },
    { id: "eis", name: "ЕИС (закупки)", kind: "Россия · закупки", loaded: "—", count: "0", status: "недоступен", reason: "выгрузка не загружена" },
    { id: "patents", name: "Роспатент / ЕАПВ", kind: "Россия · права", loaded: "—", count: "0", status: "недоступен", reason: "не загружено" },
    { id: "pdb", name: "RCSB (структуры: 1E3G, 4DQY, 3D7H, 4ZQK, 4AGC, 9ETQ, 5JXE, 4FRW)", kind: "Структуры", loaded: "2026-12-04", count: "8 файлов", status: "готово", reason: "локальные копии, files.rcsb.org" },
    { id: "web-research", name: "Открытые источники по 5 кандидатам (ClinicalTrials.gov, jRCT, PubMed, ГРЛС-зеркала, glavonco, I-MAK)", kind: "Веб · ресёрч", loaded: "2026-12-04", count: "по кандидатам", status: "готово", reason: "вкладка «Источники» в каждом досье" },
    { id: "oncocore", name: "OncoCore снапшот v2", kind: "База знаний", loaded: "2026-12-01", count: "снапшот", status: "готово", reason: "артефакт прогона" },
    { id: "customer", name: "Материалы заказчика (реестр КИ, карточка, регистрация, критерии, ФЭ, дерево)", kind: "Россия · справочники", loaded: "2026-12-04", count: "35 КИ · 17 РУ · 20 критериев · 13 показателей", status: "готово", reason: "импорт verbatim" },
  ];
  const stCls = { ok: "ok", unavailable: "err", partial: "warn", "не сверен": "warn" };
  const srcRows = Object.entries(S.sources.b).map(([id, s]) => {
    const reason = s.how || (s.status === "ok" ? "" : "срез не собирался");
    return `<tr><td class="mono">${esc(id)}</td><td>${esc(kindMap[id] || "—")}</td><td>${esc(id in S.sources.a ? "A и B" : "только B")}</td>
      <td class="mono">${esc(S.meta.to)}</td><td class="mono">${esc(S.meta.loaded)}</td><td class="num">${s.count || 0}</td>
      <td><span class="st ${stCls[s.status] || "unk"}"><i></i>${esc(s.status)}</span></td><td>${esc(reason)}</td></tr>`;
  }).join("") + extra.map((s) => `
    <tr><td class="mono">${esc(s.id)}</td><td>${esc(s.kind)}</td><td>—</td><td class="mono">${esc(s.loaded)}</td><td class="mono">${esc(S.meta.loaded)}</td><td class="num">${esc(s.count)}</td>
    <td><span class="st ${stCls[s.status] || "unk"}"><i></i>${esc(s.status)}</span></td><td>${esc(s.reason)}</td></tr>`).join("");
  const counts = SOURCES_SUMMARY();
  main.innerHTML = `
    <div class="view-head"><h2>Источники и статус</h2>
      <span class="sub">срез B ${esc(S.meta.to)} · загружено ${esc(S.meta.loaded)} · прогон <span class="mono">${esc(S.meta.run_id)}</span></span></div>
    <div class="panel"><b>Состояние сейчас:</b> источников ${counts.total} — ${counts.text}. Недоступные видны в шапке, в выпуске и в этой таблице. Статусы обновляются при каждом прогоне (radar run).</div>
    <div class="tbl-wrap"><table class="tbl"><thead><tr><th>Источник</th><th>Страна/тип</th><th>Охват</th><th>Загружено</th><th>Последняя проверка</th><th>Записей</th><th>Статус</th><th>Как получено / причина</th></tr></thead>
      <tbody>${srcRows}</tbody></table></div>
    <h3 style="margin:14px 0 6px">История срезов</h3>
    <div class="tbl-wrap"><table class="tbl"><thead><tr><th>Срез</th><th>Записей</th><th>Разница</th><th>Модель ER</th></tr></thead>
      <tbody><tr><td class="mono">B · ${esc(S.meta.to)}</td><td class="num">${S.counts.records_b}</td><td>новых ${S.counts.diff_new} · изменено ${S.counts.diff_changed} · исчезло 0</td><td>${esc((S.meta.model || {}).status || "—")} (порог ${(S.meta.model || {}).score_threshold || "—"})</td></tr>
      <tr><td class="mono">A · ${esc(S.meta.from)}</td><td class="num">${S.counts.records_a}</td><td>—</td><td>${esc((S.meta.model || {}).status || "—")}</td></tr></tbody></table></div>
    <h3 style="margin:14px 0 6px">Неразрешённое (нужно для кейса, в источниках отсутствует)</h3>
    <div class="panel"><ul style="margin:0;padding-left:18px">
      <li>численность mHSPC / nmCRPC / mCRPC / HRR-подгрупп — добавить на «Рынке РФ» с источником (оценки C64/C67 уже внесены, помечены «оценка»);</li>
      <li>выгрузка «Курсор»/ЕИС по МНН РПЖ — для раздела закупок;</li>
      <li>сверка РУ с ГРЛС (у всех 17 позиций материалов заказчика «не сверен»);</li>
      <li>сроки патентов по акситинибу/сарупарибу/EV (Роспатент/USPTO недоступны — помечено «не сверен»);</li>
      <li>сопоставление меток записей с молекулами (очередь ревью resolve);</li>
      <li>экспертная проверка правил КР (verified_by) — до этого действие ограничено классом правил (ADR-0015).</li>
    </ul></div>
    <h3 style="margin:14px 0 6px">Журнал прогонов</h3>
    <div class="tbl-wrap"><table class="tbl"><thead><tr><th>Прогон</th><th>Срезы</th><th>Модель ER</th><th>Цепочка хэшей</th><th>Код</th></tr></thead>
      <tbody><tr><td class="mono">${esc(S.meta.run_id)}</td><td>${esc(S.meta.from)} → ${esc(S.meta.to)}</td><td>${esc((S.meta.model || {}).status || "—")} v${esc((S.meta.model || {}).version || "—")}</td><td class="mono" title="${esc(S.meta.chain_tip || "")}">${esc(String(S.meta.chain_tip || "").slice(0, 12))}…</td><td class="mono">${esc(S.meta.code)}</td></tr></tbody></table></div>`;
};

/* ---------- вид: Отчёт по кандидату (§12.1) — полный, с картинками ---------- */
routes.report = async function () {
  const main = $("#view");
  const S = STATE;
  const cand = curCand();
  const pid = cand.pid;
  const d = (S.dossiers || {})[pid];
  const ce = CE(pid);
  const dec = d ? (d.decision || {}) : {};
  const calc = calcInputs(pid);
  const elRaw = store.get("radar.eligible." + pid, null);
  const eligible = elRaw ? (typeof elRaw === "object" ? Number(elRaw.value || 0) : Number(elRaw)) : 0;
  const treated = Math.round(eligible * calc.share * calc.access);
  const packs = treated * calc.packs;
  const rev = packs * calc.price;
  main.innerHTML = `
    ${candBanner()}
    <div class="no-print" style="margin-bottom:10px"><button class="btn primary" id="r-print">Печать / PDF</button>
    <span class="tbl-count">Отчёт по кандидату — полный, с рисунками. Данные: прогон ${esc(S.meta.run_id)} + материалы заказчика + ресёрч 04.12.2026.</span></div>
    <div class="report" id="report-body"><div class="tbl-count">Готовится отчёт (рендер рисунков 3D)…</div></div>`;
  $("#r-print").addEventListener("click", () => window.print());
  const thumbs = {};
  if (ce && ce.structures) {
    for (const s of ce.structures) thumbs[s.key] = await structThumb(s.key);
  }
  const elSrc = elRaw && typeof elRaw === "object" ? elRaw : null;
  main.innerHTML = `
    <div class="no-print" style="margin-bottom:10px"><button class="btn primary" id="r-print2">Печать / PDF</button></div>
    <div class="report">
      <h1>Отчёт по кандидату: ${esc(ce ? ce.short : (cand.label || cand.pid))}</h1>
      <div class="meta">Программа <span class="mono">${esc(pid)}</span> · период: ${esc(S.meta.from)} → ${esc(S.meta.to)} · данные на: ${esc(S.meta.to)} · загружено: ${esc(S.meta.loaded)} · прогон ${esc(S.meta.run_id)} · модель ER: ${esc((S.meta.model || {}).status || "—")} (порог ${(S.meta.model || {}).score_threshold || "—"}). Дополнено: материалы заказчика 21.11.2026; ручной ресёрч открытых источников 04.12.2026 (ссылки — раздел 9). Аналитический инструмент бизнес-разведки · RUO · не клиническая рекомендация.</div>
      <h2>1. Резюме</h2>
      <p>Действие: <b>${esc(String((dec.action || cand.action || "watch")).toUpperCase())}</b>. ${ce && ce.verdict_hint ? esc(ce.verdict_hint) : ""} Основание: ${esc(dec.primary_basis || cand.basis || "—")}. Риск: ${esc(dec.primary_risk || cand.risk || "—")}. Пересмотр: ${dec.revisit_condition ? esc(dec.revisit_condition) : "не сформирован"}.</p>
      <h2>2. Карточка препарата (пункты 1–17)</h2>
      <ol class="card-list">
        <li><b>Преимущество МоД</b> — ${ce && ce.mechanism ? esc(ce.mechanism.target + " · " + ce.mechanism.modality) : (d && d.molecule ? esc(d.molecule) : na("метка записи не сопоставлена"))}.</li>
        <li><b>Преимущество эффективности</b> — ${ce && ce.evidence && ce.evidence.length ? esc(ce.evidence.map((r) => r[0]).join("; ")) : na("прямое сравнение не сформировано")}</li>
        <li><b>Конкуренты / разработчики</b> — программ II/III фазы в мире: ${cand.competitor_count != null ? cand.competitor_count : "нет данных"}; ${ce && ce.competitors_list ? "ключевые: " + esc(ce.competitors_list.slice(0, 4).map((r) => r[0]).join("; ")) : "данные по РФ: не загружены"}.</li>
        <li><b>Доступность субстанции</b> — ${ce ? esc((ce.axes.company || "не проверено").slice(0, 160)) : "не проверено"}.</li>
        <li><b>Особенности формуляции</b> — ${ce && ce.identity ? esc(ce.identity.what.slice(0, 160)) : "нет данных"}.</li>
        <li><b>Особенности производства</b> — ${ce && ce.mechanism ? esc(ce.mechanism.modality) : "нет данных"}.</li>
        <li><b>Пул пациентов (пик)</b> — ${ce && ce.market && ce.market.rf_cohort_calc ? esc(ce.market.rf_cohort_calc) : "нет данных: численность когорты в источнике не приведена"}.</li>
        <li><b>Расчётное конкурентное окружение</b> — ${eligible ? "при введённой численности: см. раздел 3" : "не определено (нет п. 7)"}.</li>
        <li><b>Доля лицензионного дженерика</b> — допущение${ce && ce.rights && ce.rights.some((r) => String(r[1]).includes("дженерик")) ? "; в РФ уже есть дженерик (ресёрч)" : ""}.</li>
        <li><b>Пациенты на пике</b> — ${eligible ? fmtInt(treated) + " (расчёт по введённой численности " + fmtInt(eligible) + " × " + Math.round(calc.share * 100) + "% × " + Math.round(calc.access * 100) + "%)" : "не определено"}.</li>
        <li><b>Упаковок на пациента в год</b> — ${calc.packs} (допущение${ce && ce.funnel && ce.funnel.packs_basis ? ": " + esc(ce.funnel.packs_basis) : ""}).</li>
        <li><b>Упаковок в год (пик)</b> — ${eligible ? fmtInt(packs) : "не определено"}.</li>
        <li><b>Справедливая цена</b> — ${fmtInt(calc.price)} ₽/уп. (допущение${ce && ce.funnel && ce.funnel.price_basis ? "; " + esc(ce.funnel.price_basis.slice(0, 160)) : "; справочник цен не загружен"}).</li>
        <li><b>Орфанный перечень / ЖНВЛП / каналы</b> — ${ce && ce.market && ce.market.rf_price ? esc(ce.market.rf_price.slice(0, 200)) : "не проверено"}.</li>
        <li><b>Диапазон пиковых продаж</b> — ${eligible ? fmtInt(rev) + " ₽/год (базовый пересчёт; артефакт прогона: " + esc(showVal(calc.rd.revenue_horizon_total || "0")) + " ₽ за горизонт)" : "не определено (нет п. 7)"}.</li>
        <li><b>Жизненный цикл</b> — допущение (параметры не подтверждены${ce && ce.rights ? "; права: " + esc(ce.rights.map((r) => r[0] + " — " + String(r[1]).slice(0, 80)).join("; ")) : ""}).</li>
        <li><b>Итоговое заключение</b> — ${esc(dec.primary_basis || cand.basis || "")} Действие: ${esc(String(dec.action || cand.action || "watch").toUpperCase())}${ce && ce.verdict_hint ? ". " + esc(ce.verdict_hint) : ""}.</li>
      </ol>
      <h2>3. Расчёт и сценарии</h2>
      ${eligible ? `
      <p>Введена численность когорты ${fmtInt(eligible)}/год (источник: ${elSrc ? esc(elSrc.source) : "введено вручную"}, от ${elSrc ? esc(elSrc.as_of || "—") : "—"}; помечено как допущение). Пересчёт: доля назначений ${Math.round(calc.share * 100)}% × доступ ${Math.round(calc.access * 100)}% → <b>${fmtInt(treated)}</b> пациентов; упаковок ${fmtInt(packs)}/год × ${fmtInt(calc.price)} ₽ → выручка <b>${fmtInt(rev)} ₽/год</b>.</p>
      ${funnelSvg(eligible, treated, packs, rev, calc)}
      <p class="assumption-note">Пороги решателя: выручка ≥ ${fmtInt(Number(calc.thresholds.revenue_watch))} ₽, пациентов ≥ ${fmtInt(Number(calc.thresholds.treated_watch))}. Пересчёт: ${rev >= Number(calc.thresholds.revenue_watch) && treated >= Number(calc.thresholds.treated_watch) ? "порог пройден — действие было бы LICENSE" : "порог не пройден — действие WATCH"}. В артефакте прогона (численность не определена) действие — ${esc(String((dec.action || "watch")).toUpperCase())}.</p>`
      : `<p>Расчёт не выполнялся: численность когорты не определена (D-UI-01). ${ce && ce.funnel ? "Ресёрч кандидата: " + esc(ce.funnel.eligible_calc || "численность не собрана") + "." : ""} Ключи допущений: ${d ? esc((d.assumption_keys || []).join(", ")) : "—"}.</p>`}
      <h2>4. Доказательства</h2>
      ${ce && ce.evidence && ce.evidence.length ? `<div class="tbl-wrap"><table class="tbl">
        <thead><tr><th>Исследование</th><th>Фаза</th><th>Популяция</th><th>Сравнение</th><th>Результат</th><th>Одобрение/статус</th></tr></thead>
        <tbody>${ce.evidence.map((r) => `<tr><td>${esc(r[0])}</td><td>${esc(r[1])}</td><td>${esc(r[2])}</td><td>${esc(r[3])}</td><td>${gloss(r[4])}</td><td>${esc(r[5] || "—")}</td></tr>`).join("")}</tbody></table></div>` : na("реестр кандидата не собран")}
      <h2>5. Механизм, структура и селективность (OncoCore + ресёрч)</h2>
      ${ce ? `<p>Мишень: ${esc(ce.mechanism.target)}; модальность: ${esc(ce.mechanism.modality)}; путь: ${esc(ce.mechanism.pathway)}; ICD-10: ${esc(ce.mechanism.icd10)}. Снапшот OncoCore: ${esc((d.mechanism || {}).status || "—")}.</p>
      ${ce.structures && ce.structures.length ? `<div class="fig-row">${ce.structures.map((s) => thumbs[s.key] ? `<figure class="fig"><img src="${thumbs[s.key]}" alt="Структура ${esc(s.pdb)}"><figcaption>${esc(s.pdb)} · ${esc(s.target)}${s.resolution_A ? " · " + s.resolution_A.toFixed(1) + " Å" : ""} · ${esc(s.cite)}</figcaption></figure>` : `<figure class="fig"><div class="ph">снимок не построен</div><figcaption>${esc(s.pdb)} · ${esc(s.target)}</figcaption></figure>`).join("")}</div>
      <p class="assumption-note">${esc(ce.folding_note || "Фолдинг не выполнялся")} Структурные данные — справочные (RUO).</p>` : `<p class="assumption-note">Структуры для кандидата не подобраны (${esc((ce.identity || {}).nature || "")}).</p>`}
      ${ce.selectivity && ce.selectivity.length ? `<table class="tbl"><thead><tr><th>Мишень / параметр</th><th>Значение</th><th>Источник</th></tr></thead><tbody>${ce.selectivity.map((r) => `<tr><td>${esc(r[0])}</td><td>${esc(r[1])}</td><td>${esc(r[2] || "—")}</td></tr>`).join("")}</tbody></table>` : ""}` : `<p>Механизм: ICD-10 ${d ? esc((d.mechanism || {}).icd10 || "—") : "—"}; статус снапшота: ${d ? esc((d.mechanism || {}).status || "—") : "—"}. Расчёт структуры (фолдинг): не выполнялся.</p>`}
      <h2>6. Российская практика</h2>
      <p>${ce ? esc((ce.axes.rf || "не проверено")) : "Регистрация РФ кандидата: статус РУ «не сверен». Закупки: выгрузка не загружена."} Рекомендации РФ (RUSSCO 2025 / Минздав КР 12_4) — через OncoCore v2, без экспертного ревью — справка.</p>
      <h2>7. Конкуренты</h2>
      ${ce && ce.competitors_list && ce.competitors_list.length ? `<div class="tbl-wrap"><table class="tbl"><thead><tr><th>Препарат / программа</th><th>Класс</th><th>Показание</th><th>Стадия прихода в РФ</th></tr></thead><tbody>${ce.competitors_list.map((r) => `<tr><td>${esc(r[0])}</td><td>${esc(r[1])}</td><td>${esc(r[2])}</td><td>${esc(r[3])}</td></tr>`).join("")}</tbody></table></div>` : "<p>Конкурентное поле неприменимо / не собрано.</p>"}
      <h2>8. Дерево клинических состояний (контекст кейса)</h2>
      <div class="tree-box">${window.CUSTOMER.pathway_svg}</div>
      <p class="assumption-note">${esc(window.CUSTOMER.pathway_note)}</p>
      <h2>9. Пробелы и источники</h2>
      <p><b>Пробелы досье:</b> ${(d.gaps || []).length ? esc((d.gaps || []).map((g) => g.what).join("; ")) : "нет"}. Недоступны в срезе: ${(S.issue.unavailable_sources || []).map(esc).join(", ")}.</p>
      ${ce && ce.sources ? `<ul class="src-list">${ce.sources.map((s) => `<li><a href="${esc(s[1])}" target="_blank" rel="noopener">${esc(s[0])}</a> — обращение 04.12.2026</li>`).join("")}</ul>` : ""}
      <h2>10. Методология</h2>
      <p>Детерминированный конвейер: ingest → diff → normalize → resolve (микросеть, модель served) → cohort → mechanism → evidence → competitors → calc → decide → issue → dossier. Каждое число — с источником и тремя датами (событие/публикация/загрузка); «нет данных» без источника не заполняется; оценки помечены «оц.» и требуют сверки.</p>
      <div class="footer-note">Аналитический инструмент бизнес-разведки · RUO · не клиническая рекомендация.</div>
    </div>`;
  $("#r-print2").addEventListener("click", () => window.print());
};

/* ---------- глоссарий, drawer, экспорт ---------- */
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
function download(name, text) {
  const blob = new Blob(["\ufeff" + text], { type: "text/csv;charset=utf-8" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob); a.download = name; a.click();
  URL.revokeObjectURL(a.href);
}
const exportEventsCsv = () => {
  const lines = ["record_id;kind;source"].concat((STATE.events_new || []).map((r) => [r.record_id, r.kind, r.source_id].join(";")));
  download("radar-events.csv", lines.join("\n"));
};
const exportTrialsCsv = () => {
  const T = window.CUSTOMER;
  const lines = [T.trials_header.join(";")].concat(T.trials.map((r) => r.map((c) => c == null ? "" : String(c).replace(/;/g, ",")).join(";")));
  download("radar-trials.csv", lines.join("\n"));
};

/* ---------- инициализация ---------- */
document.addEventListener("DOMContentLoaded", async () => {
  C = window.CUSTOMER;
  buildGlossary();
  try {
    const resp = await fetch("data/state.json");
    if (!resp.ok) throw new Error("HTTP " + resp.status);
    STATE = await resp.json();
  } catch (e) {
    $("#view").innerHTML = `<div class="panel">Нет прогона: data/state.json не загрузился (${esc(String(e))}). Запустить radar run на сервере и выполнить экспортёр артефактов.</div>`;
    return;
  }
  blog("state ok");
  $("#demo-strip").innerHTML = `Данные: реальный срез B ${esc(STATE.meta.to)} (ClinicalTrials.gov, ChiCTR, ICTRP, jRCT) · прогон <span class="mono">${esc(STATE.meta.run_id)}</span> · модель ER: ${esc((STATE.meta.model || {}).status || "—")} · справочники — материалы заказчика «Изварино Фарма» 21.11.2026 (verbatim) · кандидаты дополнены ресёрчем 04.12.2026.`;
  $("#slice-meta").innerHTML = `срез A ${esc(STATE.meta.from)} → B ${esc(STATE.meta.to)} · режим: <b>реальные данные</b>`;
  $("#data-meta").textContent = `данные на: ${esc(STATE.meta.to)} · загружено ${esc(STATE.meta.loaded)}`;
  const counts = SOURCES_SUMMARY();
  $("#src-summary").textContent = `источников ${counts.total}: ${counts.text}`;
  const sel = $("#cand-sel");
  sel.innerHTML = candList().map((p, i) => `<option value="${esc(p.pid)}">${i + 1}. ${esc((CE(p.pid) ? CE(p.pid).short : (p.label || p.pid)).slice(0, 36))} · ${esc(String(p.action).toUpperCase())}</option>`).join("");
  CURPID = store.get("radar.candid", null) || candList()[0]?.pid || null;
  if (CURPID) sel.value = CURPID;
  sel.addEventListener("change", () => { setCand(sel.value); });
  $("#nav").innerHTML = [
    ["issue", "1", "Выпуск"], ["events", "2", "События и публикации"], ["molecules", "3", "Молекулы"],
    ["bio3d", "4", "3D и фолдинг"], ["dossier", "5", "Досье"], ["competitors", "6", "Конкуренты"],
    ["market", "7", "Рынок РФ"], ["sources", "8", "Источники и статус"], ["report", "R", "Отчёт"],
  ].map(([r, n, t]) => `<button data-route="${r}"><span class="tnum">${n}</span>${t}</button>`).join("");
  $$("nav.tabs button").forEach((b) => b.addEventListener("click", () => { location.hash = "#/" + b.dataset.route; }));
  $("#btn-print").addEventListener("click", () => window.print());
  $("#check-now").textContent = "статус проверен: только что";
  setInterval(() => {
    const el = $("#check-now");
    if (el) el.textContent = "статус проверен: " + Math.max(0, Math.round((Date.now() - pageLoadedAt) / 60000)) + " мин назад";
  }, 60000);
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
  blog("init done");
  route();
});
})();
