# RADAR — ПЛАН ПРОХОДА ИСПРАВЛЕНИЙ (v2, с правками ревью)

Основание: `RADAR_FIX_PROMPT.md` (аудит, дефекты воспроизведены) + правки ревьюера.
Режим работы — FIX §0: красный тест сначала, только публичные точки входа, запреты
(SimpleNamespace/демо-литералы/скрытые дефолты/tempfile/ослабление тестов), PR ≤450 строк,
«готово» объявляют EVAL и RED-TEAM, не выдумывать данные. Правила §0.1–3 действуют для
ВСЕХ агентов без исключений.

## 0. РЕШЕНИЯ (зафиксированы)
1. **Микросети: НЕ обучаем.** Волна 6 = инфраструктура (пайплайн обучения, реестр, гейт,
   тест F10.4) без «настоящего» обучения. Прогон на синтетике помечается `PLUMBING_ONLY`:
   никаких метрик в отчёт, никаких слов «обучена». Реальное обучение — следующий проход,
   когда парсеры дадут настоящие кросс-реестровые пары (вторичные ID).
2. **ADR-0009:** EVIDENCE-разметки когорт нет; cohort остаётся rule-only. Вместо сети —
   слабая разметка по структурным полям реестров (conditions, MeSH, keywords). В досье
   пометка когорты: «разметка авторов команды, не клиническая валидация».
3. **Порядок §12 строго**, без перестановки под дедлайн.
4. **К приходу коллеги (фолдинг):** контракт + харнесс + entry-point. PyTorch-пример —
   только в `examples/` (харнесс не требует torch).
5. **Парсеры (следующий проход):** без агрессии — CT.gov официальный API, у остальных
   публичные экспорты; аккуратный сбор с rate limit и сохранением сырых ответов
   (воспроизводимость + источники с датами важнее скорости; агрессия = баны/ToS).

## 1. ПОРЯДОК ВОЛН (§12)

```
Волна 0: F0.1–F0.6 + F0.7 (контракты v2, 3 PR) + этот план в репо + issues
Волна 1: F1 pipeline (каркас + детерминизм; recalc = полный перепрогон)
Волна 2: F8.2 маппинги ПЕРВЫМ → параллельно F3 calc v2 ∥ F4 extractor ∥ F5-A/B ∥ F7 оркестратор
         F5-C decide
         ▶ КОНТРОЛЬНАЯ ТОЧКА: сквозной прогон ОДНОГО кандидата через пайплайн
Волна 3: F6 ER + алгебра↔calc (F3.8) + конкуренты из resolve (F5.9) + патенты (см. §3)
Волна 4: F2 issue builder + полная приёмка F1 (≥2 досье, разные решения)
Волна 5: F9 канарейки C1–C10 через пайплайн + мутации (копятся с Волны 1) + трассировка + eval-отчёт
Волна 6: F10 инфраструктура (PLUMBING_ONLY) + ADR-0009
Волна 7: фолдинг-prep (контракт/харнесс/entry-point)
```

**Линия отсечения (если времени не хватает), режем в первую очередь:**
1. F10 целиком (после п.0 это уже минимум — только каркас).
2. F7.3 реальный Remote по HTTP: LocalExecutor + корректный кэш хватает для защиты.
3. F6.8 и F9.2 урезать до 4–5 мутаций.
**Не резать:** F1, F3, F4, F5-C, F2, F8.1–F8.2, XLSX (F3.9), канарейки C1/C4/C7/C10.

**Контрольная точка после Волны 2:** сквозной прогон одного кандидата через пайплайн
(не узнать о развале в конце).

## 2. ВОЛНА 0 — Гигиена, гарды, контракты

- **F0.1** `find_soffice()` (shutil.which soffice|libreoffice → None); skip + маркер
  `needs_soffice`; CI-job с LibreOffice: `pytest -m needs_soffice --strict-skip`.
- **F0.2** mypy-ошибки (cli.py ×3, atomic.py — проверено: 3 в cli).
- **F0.3** `radar/paths.py`: ROOT от пакета/env RADAR_HOME; без относительных путей в модулях.
- **F0.4** tempfile → `data/run/<run_id>/`; `build_issue(out_dir=…)`; тест чистоты git status.
- **F0.5** мусор в builder.py; тест `test_no_mixed_scripts` (кириллица+латиница в токенах,
  белый список; radar/ verticals/ config/ data/fixtures/).
- **F0.6** **ПИШУ САМ / RED-TEAM (не free-coder — страховочная сеть прохода).**
  `tests/guards/`: no_simplenamespace, no_demo_literals (28800000/40000/1000 вне
  config/fixtures/tests), no_hidden_defaults (AST `.get(…, <число>)` в calc/decide/evidence),
  no_tempfile_in_radar, every_check_row_has_test (скелет F9.4).
- **F0.7 контракты v2 — ТРИ PR под одним тегом `contracts-v2`** (лимит 450):
  PR-1 calc: Assumption +favorable/override_log + price_basis-модель; DemandResult
  +view_note/revenue_by_year/revenue_horizon_total/horizon_start/end/launch_year.
  PR-2 cohort: BiomarkerStatus enum, биомаркеры → Field[BiomarkerStatus],
  +excluded_prior_therapy/excluded_biomarkers/ecog-множество, spans/offset/length в
  провенанс кандидатов. PR-3 trial+decision: Trial +interventions/allocation/masking/
  arms_count/endpoints[]/median_followup_months/start_date/primary_completion_date;
  Decision +facts: DecisionFacts (launch_year, revenue_pess/base/opt, thresholds,
  break_even_*); ComparabilityFlag/Grade; SnapshotManifest +backfilled; enums
  SectionKind/ComparabilityFlagKind; migrate_v1_to_v2; перегенерация схем.

## 3. ВОЛНА 1 — Pipeline каркас (F1)

- `radar/pipeline.py::run_pipeline(snapshot_from, snapshot_to, *, assumptions_path,
  reference_dir, executor, out_dir, chain) -> RunResult` (issue, dossiers, decisions,
  artifacts, run_manifest_path, chain_tip).
- `radar/pipeline_steps.py`: ingest→normalize→resolve→cohort→evidence→competitors→calc→
  decide→issue→dossier; канонический JSON (Decimal строками); шаг читает только артефакты
  прямых зависимостей + свой конфиг.
- CLI: `run --from/--to` (реальные снимки; нет снимка → ≠0), `fixtures build --out`,
  `dossier <program_key>` из артефакта прогона, `recalc` = **полный перепрогон**
  (ветка поверх кэша — приёмка в F7.2), `demo`.
- Удалить подделки: `_demand`, `_dossier_stub`, SimpleNamespace, monkeypatch model_dump_json.
- API на RunResult; без fallback-литералов.
- Цепь: SNAPSHOT/RUN/DECISION/PRIORITY_CHANGE/GATE_VERDICT/MANUAL_REVIEW; manifest → tip.
- **Приёмка F1 (каркас):** e2e без подделок; два прогона → побайтно равные артефакты;
  несуществующий `--to` → ≠0; guards зелёные; raw_sha256 в досье = хэш записи снимка.
- **Приёмка «≥2 досье с разными решениями и demand» — после Волны 4.**
- **Мутационный скрипт стартует здесь** (F9.2-скелет): мутации добавляются по мере
  функциональности; после Волны 2 ≥4–5 штук; CI-job `slow`.

## 4. ВОЛНА 2 — Сначала маппинги, затем параллельно

**F8.2 ПЕРВЫМ** (от него зависят F5-A и F4): mappings + interventions/allocation/masking/
arms_count/primary+secondary_endpoints/start_date/primary_completion_date/completion_date/
results_posted_date/eligibility/secondary_ids/collaborators/locations_countries;
`data/fixtures/payload_samples/` в формате CT.gov API v2; пути verified:false до образцов.
**F8.1** словари {raw → normalized, verified, source_ref}; CT.gov v2 enum'ы; правило списка
фаз → совмещённый код; unknown_vocabulary.jsonl; реестровый unknown → Field UNKNOWN.
**F8.3** TRACKED_FIELDS + eligibility/dates/endpoints/interventions; ELIGIBILITY_AMENDED.
**F8.4** point-in-time ADR: event ≤ as_of И publication ≤ as_of И (ingest ≤ as_of ИЛИ
backfilled=true); тесты (a)(b)(c) через полный пайплайн (C3: хэши идентичны).
**F8.5** NFKC; Field-статусы вместо строк unknown_fields.

**F3 calc v2 (ADR-0008)** — я: favorable (up/down/neutral) → сценарии по ИСХОДУ
pessimistic/base/optimistic (hypothesis: по последствию монотонность); override заменяет
low=base=high; временная ось horizon + launch_year + uptake ramp (ASSUMPTION);
revenue_by_year + revenue_horizon_total + revenue_year_N; survival fixed|exponential|table
(fixed: CALENDAR==COHORT тест); price_basis; CalcConfig pydantic (нет get-default);
override_log; missing-check до доступа; XLSX = месячная модель + годовая таблица формулами.
**Золотой 28 800 000 ₽ сохраняется.** НДС/цены — TODO_HUMAN «не раскрыто на открытии».

**F4 cohort extractor** — mid-coder по ТЗ + я (секции/негации):
sectionize (inclusion/exclusion/other; нет заголовков → other + sections_unknown);
границы слов; subsumes-таблица; все совпадения → кандидаты (CONFLICT со спанами);
негации (окно 40 симв., negation_maps); BiomarkerStatus; ECOG; tumor из lexicon.meta;
span-провенанс (offset/length/rule_id). **F4.10 саморазметка:** мы составляем ≥40 строк
EN/RU (EXPLORATORY; без онколога — решение пользователя; «как размечали» — в доки).

**F5-A comparator** — mid-coder: флаги ComparabilityFlag(kind,severity,detail) + правило
итога из config/evidence_rules.yml (**F5.5**: пороги — Assumption-записи конфига; allowlist
гарда F0.6 очищается здесь); grade_trial по ОДНОМУ исследованию (masking;
неизвестно → не выше B); median_followup; DATE_PARSE_ERROR; endpoints[]; все 4 исхода
достижимы; property симметрии.

**F5-B competitors** — free-coder: фильтр по cohort_tags (нет тегов → UNKNOWN);
конкуренты из resolve без кандидата; gaps ok/missing/stale; цена по МНН; as_of параметром.

**F5-C decide** — я: таблица решений в config (rights_status/rights_owner_available/
modality/company_profile/evidence_grade/comparable/competitor_pressure/пороги/
negative_event); ВСЕ 5 действий достижимы; BLOCKED в приоритет-блоке; тексты из
структурных фактов; includes_* из полей + валидатор числа года в basis;
break_even_price/share/launch_year решателем (тест: подстановка = ровно порог);
evidence_comparable — enum. **company_profile из NOTES: FACT только при явной
формулировке в записи, иначе ASSUMPTION — с source и таймкодом.**

**F3.8 и F5.9 — НЕ здесь** (зависят от F6) → Волна 3.

**▶ КОНТРОЛЬНАЯ ТОЧКА:** сквозной прогон одного кандидата.

**METHODOLOGY.md — DoD каждой волны:** раздел шага обновляется в PR волны (модель v2,
секции/негации, флаги, решатель break-even), а не «в конце».

## 5. ВОЛНА 3 — ER, алгебра↔calc, патенты

- F6.1 molecules.csv MoleculeIndex по интервенциям; regex → только кандидаты в
  review_queue со стоп-листом (PSA-\d+, ASCO-\d+, HER-2, годы, шкалы); автослияние запрещено.
- F6.2 mol_id=None → не программы/не конкуренты; unresolved + share_unresolved.
- F6.3 UnionFind авто-добавление (inn_map не падает).
- F6.4 стабильный trial_key по якорю (приоритет реестров + лексикография) + alias-история.
- F6.5 алгебра↔calc: cohort_sizes.csv (source/as_of); subset_of/mutually_exclusive_with/
  overlap_known; без отношения → UNKNOWN; upper_bound вместо min(); eligible = объединение
  листьев целевой когорты; hypothesis-инвариант.
- F3.8 (сюда) + F5.9 (сюда): конкуренты из resolve, фильтр по когорте, без кандидата.
- F6.6 эталон ER согласован с кодом + hard negatives (молекула-показания; спонсор-исследования;
  Phase1/2 одной программы).
- F6.7 нормализация спонсора (юридические суффиксы в конфиге).
- F6.8 ER-метрики P/R + B-cubed, EXPLORATORY, n → отчёт эвала.
- **Патенты и права (пропущено):** `reference/patents.csv` (source, as_of, expiry,
  known/unknown/blocked) + загрузчик + вход в decide + gaps в CompetitorMap;
  данные — TODO_HUMAN.

## 6. ВОЛНА 4 — Issue builder (F2) + полная приёмка F1

F2.1 classify_event (SectionKind; совмещённые в обоих разделах с меткой); F2.2 события по
TrialEventKind/RegEventKind (слайд 10); F2.3 события с содержанием (molecule label+mol_id,
program_key, indication, region, phase, was→now, source_ids, три даты); F2.4 build_issue
принимает ResolutionResult; unresolved_signals вне candidates_count; F2.5 was из артефактов
снимка A (нет → null + «первый срез»), now из decide; F2.6 лог ВСЕХ кандидатов (in_issue
реальный, rank); F2.7 **выпуск 3–5 кандидатов, досье 2–3** (кейс; отбор по конфигу:
«метрики успешности» + чарт [00:38:02]); F2.8 изменение статуса reg-события = событие.
**Полная приёмка F1 здесь:** ≥2 досье с разными молекулами/решениями/demand.

**Number-grounding досье (S10):** assert_grounded покрывает ПОЛНЫЙ MD-рендер (не только
блок потребности) — числа текста ⊆ структурные факты; тест на подмену числа → отклонение.

## 7. ВОЛНА 5 — Канарейки, эвал, трассировка (F9)

F9.1 C1–C10 через run_pipeline (C8 новая I-фаза; C9 безымянные; C10 год запуска).
F9.2 мутации копились с Волны 1; полный набор ≥8; CI-job slow: мутация валит ≥1 тест, иначе красный.
F9.3 deploy_gate: worst_class_f1 проверяется; bootstrap по macro-F1 на ресэмплах;
<15 на класс → не публикуем; тесты PASS/FAIL/NOT_EVALUABLE.
F9.4 scripts/check_traceability.py: ✅ → существующий тест из pytest --collect-only;
e2e-маркер; строки с самодельными входами → 🔨.
F9.5 отчёт эвала: ER, extractor per-field, calc золотые, canary-таблица; статусы/n/CI/fail-path.

## 8. ВОЛНА 6 — Микросети: инфраструктура, PLUMBING_ONLY

Пайплайн обучения (скрипты), реестр, гейт — рабочие; тест F10.4 (с nets и без nets —
артефакты идентичны, если модель не прошла гейт). Прогон на синтетике помечен
`PLUMBING_ONLY`: в отчёте НИКАКИХ метрик и слова «обучена». Реальное обучение — следующий
проход (нужны настоящие кросс-реестровые пары от парсеров).
**ADR-0009:** EVIDENCE-разметки нет; cohort rule-only; слабая разметка по структурным
полям (conditions, MeSH, keywords); досье: «разметка авторов команды, не клиническая
валидация».

## 9. ВОЛНА 7 — Фолдинг-prep

- `docs/ENRICHER_CONTRACT.md`: Protocol CandidateEnricher, правила (entry-points
  radar.plugins, no-op, COMPUTED≠EXTERNAL, падение → UNAVAILABLE, решение не трогается),
  сценарий интеграции.
- Харнесс: tests/plugins/test_harness.py — «плагин: падение изолировано, факты →
  ComputedFactsBlock, решение не тронуто»; entry-point в pyproject.
- PyTorch-пример — только `examples/` (харнесс НЕ требует torch); в `radar/plugins/` не кладём.
- **Что досье показывает от плагина:** отдельный блок «COMPUTED» в разделе
  «Возможности компании / технологическая осуществимость», нулевое влияние на действие
  (уже в контракте Dossier.computed_facts — зафиксировать тестом видимости в MD/HTML).

## 10. СЛЕДУЮЩИЙ ПРОХОД (не сейчас)
Парсеры и сбор: CT.gov официальный API, у остальных публичные экспорты; rate limit;
сохранение сырых ответов; без агрессии (баны/ToS; кейс оценивает воспроизводимость и
источники с датами). Обсуждение подхода — отдельно, не в этом проходе.

## 11. Приёмка прохода (FIX §13)
По чек-листу FIX §13 + правки: методология обновлена каждой волной; number-grounding на
всём досье; патенты в decide с gaps; контрольная точка после Волны 2 пройдена; мутационный
скрипт непустой с Волны 1; company_profile с корректными FACT/ASSUMPTION + таймкодами.
