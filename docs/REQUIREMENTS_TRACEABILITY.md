# Матрица трассировки требований

Каждое требование трёх документов-источников привязано к фазе, файлам и проверке.
EVAL принимает фазу по этой матрице. Статусы: ⬜ не начато · 🔨 в работе · ✅ сделано и проверено.

> **Сноска (ревью EVAL Ф0):** для строк, где проверка — тесты будущей фазы, ✅
> означает «артефакт (контракт/enum/правило) готов и существует»; соответствующий
> тест отмечен в колонке «Проверка» своей фазой. Полное «сделано и проверено»
> для этих строк закрывается вердиктом той фазы.

Источники:
- **МП** — `RADAR_SWARM_MASTER_PROMPT.md` (в git; sha256 фиксируется в run manifest каждого прогона)
- **МЗ** — `manual.md` (вне git; уроки перенесены нейтральным языком в `ML_LESSONS.md`)
- **КС** — презентация кейса (вне git; требования перенесены в этот документ)

## Контракты и каркас (Фаза 0)

| # | Требование | Источник | Файлы | Проверка | Статус |
|---|---|---|---|---|---|
| C-01 | `Field[T]` со статусами KNOWN/UNKNOWN/CONFLICT/UNAVAILABLE; «не знаю» — легальный результат | МП §6.1 П3 | `contracts/base.py` | `tests/contracts/test_base.py` | ✅ |
| C-02 | KNOWN без provenance невалидно | МП §6.3 | `contracts/base.py` | `test_known_field_without_provenance_invalid` | ✅ |
| C-03 | CONFLICT хранит все значения (candidates), не выбирает одно | МП П3 | `contracts/base.py` | `test_conflict_requires_candidates_and_no_single_value` | ✅ |
| C-04 | Три даты (событие/публикация/загрузка) раздельно, не склеиваются | МП §6.1, КС проверяемость | `contracts/base.py` | `test_three_dates_stored_separately` | ✅ |
| C-05 | Совмещённые фазы сохраняются (1/2, 2/3), не схлопываются | МП §6.2, КС слайд 10 | `contracts/enums.py` | Ф2-тесты нормализации | ✅ enum готов |
| C-06 | `Assumption`: kind=FACT требует source+as_of; low≤base≤high | МП §6.2 | `contracts/calc.py` | `tests/contracts/test_calc_and_metrics.py` | ✅ |
| C-07 | Деньги — Decimal; JSON round-trip Decimal | МП П9, МЗ урок | `contracts/calc.py` | `test_decimal_survives_json_roundtrip` | ✅ |
| C-08 | Метрика без статуса и n не публикуется; в гейт только EVIDENCE; n<15 не интерпретируема | МП §11 §12, МЗ §27 | `contracts/metrics.py` | `test_metric_*` | ✅ |
| C-09 | Единый enum статусов метрик EVIDENCE/AGREEMENT/EXPLORATORY/OPERATIONAL | МП §11 + МЗ §27 (расхождение сведено) | `contracts/enums.py` | импорт-тесты | ✅ |
| C-10 | Права/патенты: known/unknown/blocked, владелец, территория, Роспатент/ЕАПВ | КС слайд 15, МП §S8 | `contracts/entities.py::RightsRecord` | контракт-тесты Ф5 | ✅ контракт готов |
| C-11 | `ChainRecord`: снимки/прогоны/решения/смена приоритета/гейты/LLM-вызовы/ручные ревью | МП §11 | `contracts/enums.py::ChainRecordType` | Ф1-тесты цепи | ✅ enum готов |
| C-12 | JSON Schema выгружается автоматически — договор для автора парсеров | МП §6.3 | `scripts/export_jsonschema.py` | `make export-schemas`; 23 схемы в git | ✅ |
| C-13 | Детерминизм: двойная генерация → одинаковые байты | МП П9 | `scripts/determinism_check.py` | CI-шаг | ✅ |
| C-14 | Кейсовые поля досье: отличия от терапии РФ, патентная защита, потенциал мир/РФ | КС слайд 12 | `contracts/dossier.py::MarketPotential` | Ф5-тесты досье | ✅ контракт готов |
| C-15 | События радара: I фаза / II фаза / Регистрация (подача, принятие, одобрение, показание, отказ, отзыв) | КС слайд 10 | `contracts/enums.py::TrialEventKind, RegEventKind` | Ф1-тесты diff | ✅ enum готов |
| C-16 | Когорта: анамнез (предшествующая терапия, ответ, прогрессирование) | КС слайд 5 | `contracts/cohort.py` | Ф3-тесты | ✅ контракт готов |
| C-17 | Канд. enricher: интерфейс белкового модуля, COMPUTED ≠ факт из реестра | МП §8 | `contracts/plugins.py` | Ф5-тесты плагинов | ✅ контракт готов |
| C-18 | Роутинг по Capability (CPU/ACCEL/IO/VERIFIER/FULL_GOLDEN) | МП §10.1 | `contracts/enums.py::Capability` | Ф6-тесты | ✅ enum готов |
| C-19 | PR ≤ ~450 строк рукописного диффа; автор не мержит свой PR | МП §17.1, §0 | `scripts/pr_size_guard.py`, ADR-0002 | CI-шаг | ✅ |
| C-20 | Ф0 блокирует остальные фазы (§0 п.2 побеждает §21) | МП §0 vs §21 | ADR-0001 | тег contracts-v1 до мержа Ф1+ | ✅ ADR |
| C-21 | Формулировки «устойчивое получение данных», без обещаний эффективности | МП П12, МЗ §34 | `docs/`, шаблоны досье | тест запрещённых формулировок (Ф5) | ✅ правило зафиксировано |
| C-22 | `manual.md` и PDF кейса вне git и вне пакета передачи | МП П12, КС слайд 14 | `.gitignore`, ADR-0003 | `make package`-тест (Ф7) | ✅ правило зафиксировано |

## Вход и провенанс (Фаза 1)

| # | Требование | Источник | Файлы | Проверка | Статус |
|---|---|---|---|---|---|
| I-01 | S0 без сети: манифест, хэши, coverage | МП §7 | `radar/ingest/` | фикстуры, тесты | ✅ |
| I-02 | mappings/<source>.yml — декларативно, единственное место знания формата | МП §7 | `radar/ingest/mappings/` | тест на все источники | ✅ |
| I-03 | unavailable/partial пробрасываются, не молчат | МП §7, КС слайд 13 | `radar/ingest/` | C5 | ✅ |
| I-04 | diff снимков: new/changed/disappeared, статус-переходы, события КС слайда 10 | МП §7, КС | `radar/ingest/diff.py` | golden-diff | ✅ |
| I-05 | hash-chain append-only + genesis + tip-continuity + независимый верификатор | МП §11, МЗ §24–25 | `radar/provenance/` | `radar verify-chain` | ✅ |
| I-06 | Атомарная запись (tmp→fsync→rename) + JSON-энкодер numpy-безопасный | МЗ §20.1, урок 3.1 | `radar/provenance/atomic.py` | тесты | ✅ |
| I-07 | Run manifest: git sha, config_hash, снимки, хэши артефактов и документов, время/стоимость/ручные правки | МП §11, КС слайд 15 | `radar/provenance/manifest.py` | тест прослеживаемости | ✅ |
| I-08 | Фикстуры: все 11 случаев §7, две версии снимка A/B, seed | МП §7 | `radar/ingest/fixtures.py` | побайтная повторяемость | ✅ |
| I-09 | Point-in-time: записи с ingest_date > as_of не влияют | МП П4, МЗ урок 1.1 | `radar/ingest/` | C3 | ✅ |
| I-10 | Единый вход `run_pipeline`: снимки с диска, отсутствие снимка → ошибка; RunResult с хэшами/решениями/stub-шагами | FIX F1 | `radar/pipeline.py` | `tests/e2e/test_pipeline.py` | ✅ |
| I-11 | Шаг получает ТОЛЬКО артефакты прямых зависимостей; недоделанные шаги — явный `stage="stub"` с причиной | FIX F1.1 | `radar/pipeline_steps.py`, `radar/orchestrator/dag.py::DEPS` | `tests/e2e/test_pipeline_steps.py` | ✅ |
| I-12 | Кэш шага по прямым входам; вход шага-источника — хэш содержимого снимка; цена меняет только calc→decide | FIX F7.2, C7 | `radar/pipeline.py`, `radar/orchestrator/cache.py` | `test_price_change_invalidates_only_calc_branch`; мутации `f7-content-hash`, `c7-step-config` | ✅ |
| I-13 | Цепь покрывает прогон: SNAPSHOT×2 → DECISION → RUN с `manifest_sha256` | МП §11 | `radar/pipeline.py` | `test_pipeline_manifest_has_doc_hashes` | ✅ |
| I-14 | CLI: `run` (нет снимка → ≠0), `fixtures --out`, `recalc` = полный rerun, `dossier` из артефакта | FIX F1 | `radar/cli.py` | `tests/e2e/test_cli.py` | ✅ |
| D-01 | Таблица решений — данные в конфиге; все 5 действий достижимы | FIX F5.13 | `config/decide_rules.yml`, `radar/decide/engine.py` | `test_five_actions_reachable` | ✅ |
| D-02 | BLOCKED в приоритет-блоке; никогда не даёт DEVELOP/LICENSE/MANUFACTURE | FIX F5.14 | `radar/decide/engine.py` | `test_blocked_never_gives_high_actions`; мутация f5-blocked-rights | ✅ |
| D-03 | Тексты из структурных фактов; includes_* из полей; число года в основании | FIX F5.15 | `radar/decide/engine.py`, `contracts/decision.py` | валидатор `_year_in_basis`; `test_develop_with_strong_evidence` | ✅ |
| D-04 | break_even_price/share/launch_year решателем; подстановка = ровно порог | FIX F5.16 | `radar/decide/solver.py` | `tests/decide/test_solver.py` | ✅ |
| D-05 | comparable — enum; профиль компании FACT/ASSUMPTION с таймкодами | FIX F5.17 | `contracts/enums.py`, `config/company_profile.yml` | `test_company_profile.py` | ✅ |
| O-01 | Единый источник графа (deps/requires/input_classes) | FIX F7.1 | `radar/orchestrator/graph.py` | `test_graph_single_source.py` | ✅ |
| O-02 | Кэш по прямым входам + code_hash + config по классам; «цена → ровно 4 шага» | FIX F7.2 | `radar/pipeline.py` | `tests/e2e/test_pipeline.py::test_f72_*`; мутация f7-code-hash | ✅ |
| O-03 | uuid4-токены; проверка токена ДО изменения; выдача по run_id/job_id | FIX F7.4 | `radar/orchestrator/queue.py` | `test_stale_worker_cannot_complete_foreign_lease` | ✅ |
| O-04 | parked только с причиной, виден в БД; состояние — параметр (не cwd) | FIX F7.5/F7.6 | `radar/orchestrator/queue.py` | `test_park_requires_reason_and_visible` | ✅ |
| O-05 | Standalone-верификатор цепи (stdlib-only), согласен с основным | FIX F7.7 | `scripts/verify_chain_standalone.py` | `tests/orchestrator/test_standalone_verifier.py` | ✅ |
| O-06 | Реальный Remote по HTTP (координатор + воркер-процессы) | FIX F7.3 | `radar/orchestrator/coordinator_http.py`, `worker.py`, `remote_client.py` | `tests/e2e/test_pipeline_remote.py::test_remote_pipeline_matches_local`; `tests/orchestrator/test_remote_http.py` | ✅ |
| R-01 | Молекулы из интервенций; справочник MoleculeIndex; regex → только кандидаты со стоп-листом | FIX F6.1 | `radar/resolve/molecules.py`, `radar/resolve/stoplist.py` | `test_stoplist_codes_are_not_molecules`; мутация f6-regex-merge | ✅ |
| R-02 | Без молекулы → НЕ программа; unresolved + share_unresolved; C9 | FIX F6.2 | `radar/resolve/engine.py` | `tests/canary/test_c9_unnamed.py` | ✅ |
| R-03 | inn_map не падает (UnionFind авто-добавление) | FIX F6.3 | `radar/resolve/engine.py` | `test_unionfind_auto_adds_keys`; мутация f6-inn-union | ✅ |
| R-04 | Стабильный trial_key по якорю + alias-история | FIX F6.4 | `radar/resolve/engine.py` | `test_trial_key_stable_under_cluster_growth`; мутация f6-unstable-key | ✅ |
| R-05 | Эталон ER согласован с кодом + hard negatives | FIX F6.6 | `data/golden/er_reference.json` | `test_reference_consistent_with_resolve` | ✅ |
| R-06 | Нормализация спонсора (юридические суффиксы/алиасы — конфиг) | FIX F6.7 | `radar/normalize/engine.py`, `tables/sponsor_*.yml` | `test_sponsor_legal_suffixes_stripped` | ✅ |
| R-07 | Метрики ER P/R + B-cubed, EXPLORATORY, n → реестр | FIX F6.8 | `eval/er_metrics.py` | `test_b_cubed_known_case` | ✅ |
| A-01 | Отношения подгрупп — данные; без объявления → upper_bound, не сумма | FIX F6.5 | `radar/cohort/algebra.py`, `config/cohort_relations.yml` | `test_duplicate_subgroup_does_not_grow_eligible`; C2 | ✅ |
| A-02 | eligible из листьев; источник виден (leaves|leaves-upper|assumption) | FIX F3.8 | `radar/calc/engine.py`, `radar/pipeline_steps.py` | `test_eligible_from_leaves_overrides_assumption` | ✅ |
| P-01 | Патенты: справочник + загрузчик + вход решателя + gaps | FIX F5.10/F5.13 | `radar/evidence/rights.py`, `data/reference/patents.csv` | `test_rights_index_missing_and_known`; ADR-0013 | ✅ структура (данные — TODO_HUMAN) |

## Нормализация и ER (Фаза 2)

| # | Требование | Источник | Файлы | Проверка | Статус |
|---|---|---|---|---|---|
| E-01 | Таблицы нормализации по реестрам; журнал (rule_id, input, output); идемпотентность | МП §S1 | `radar/normalize/` | property-тесты | ✅ |
| E-02 | Must-link: вторичные ID, INN, UNII/CAS/ChEMBL, NCT в записи | МП §S2 | `radar/resolve/` | precision = 1.0 по построению | ✅ |
| E-03 | Veto: нельзя сливать через cannot-link; union-find | МП §S2 | `radar/resolve/` | hard negatives | ✅ |
| E-04 | Серая зона → review_queue.jsonl, по умолчанию НЕ сливать | МП §S2 | `radar/resolve/` | тест | ✅ |
| E-05 | Phase 1 и Phase 2 одной программы — разные исследования, одна программа | МП §S2 | `radar/resolve/` | hard negative тест | ✅ |
| E-06 | program_key = (спонсор, молекула); конкуренция по программам | МП П6 §S2 | `radar/resolve/` | тест дублей | ✅ |
| E-07 | Метрики ER: попарные P/R + B-cubed; групповой сплит; очистка эвала (ID + косинус ≥0.95) | МП §S2 П8 | `eval/` | метрики в реестре со статусом и n | 🔨 |
| E-08 | Микросеть: лимиты ≤50M/≤1M, safetensors, p99 max_length, пик <50% памяти, INT8 на целевой машине | МП §S2 §14, МЗ §19 | `nets/` | registry + train_encoder (seed/версии/p99, F10.4) | ✅ каркас (PLUMBING_ONLY; реальные замеры — при обучении) |
| E-09 | Микросеть деплоится только через гейт; иначе rule-only и честная пометка | МП §12 §S2 | `nets/gate.py` | GateVerdict.NOT_EVALUABLE | ✅ |

## Когорты и доказательства (Фаза 3)

| # | Требование | Источник | Файлы | Проверка | Статус |
|---|---|---|---|---|---|
| K-01 | Rule-LF с offset-провенансом; лексиконы вертикали; микросеть только где правила молчат | МП §S3, МЗ §11 | `radar/cohort/`, `verticals/prostate/` | C6-плацебо | ✅ |
| K-02 | Валидаторы взаимоисключений → CONFLICT | МП §S3 | `radar/cohort/` | тест mHSPC+после ARPI | ✅ |
| K-03 | Алгебра когорт: непересекающиеся листья; сумма листьев ≤ родитель | МП §S4, КС слайд 13 | `radar/cohort/` | hypothesis-property | ✅ |
| K-04 | Нет численности → UNKNOWN и «не определено», не 0 | МП §S4 | `radar/calc/` | тест | ✅ |
| K-05 | Comparator: популяция/дизайн/точка/срок/безопасность → yes/partial/no/unknown | МП §S5, КС слайд 8 | `radar/evidence/` | тесты | ✅ |
| K-06 | Запрет «однорукавное vs рандомизированное» | МП §S5 | `radar/evidence/` | тест-блокировка | ✅ |
| K-07 | Конкуренты: ГРЛС, стоимость курса, финансирование, мировые программы по линиям | КС слайд 8 п.03, МП §S6 | `radar/evidence/` | тест на справочниках-заглушках | ✅ |
| K-08 | «Нет данных по РФ» ≠ «альтернатив нет» | МП §S6 | `radar/evidence/` | тест | ✅ |
| K-09 | Справочники РФ — заглушки с .meta.yml (grls, guidelines, procurement_prices кодом; incidence/patents/instructions — TODO_HUMAN) | МП §20 п.3, МЗ | `radar/evidence/competitors.py::write_stub_references` | tests/evidence (test_stub_references_and_meta) | ✅ (3/6 заглушек; остальные — TODO_HUMAN №3) |
| K-10 | Числа заболеваемости — только с источником и as_of (FACT) | КС материалы (Каприн 2025 табл. 51/94) | справочники | C-06 инвариант | ✅ |

## Расчёт (Фаза 4)

| # | Требование | Источник | Файлы | Проверка | Статус |
|---|---|---|---|---|---|
| R-01 | Золотой тест: 1000×60%×20%=120; 120×6×1=720; 720×40 000=28 800 000 ₽ | МП §S7, КС слайд 8 | `radar/calc/` | точное совпадение | ✅ |
| R-02 | Месячная модель: new_m, active_m=Σ new_k×S(m−k), упаковки из дозировки | МП §S7, МЗ §16 | `radar/calc/` | property-тесты | ✅ |
| R-03 | Когортное vs календарное представление — раздельно, тест согласованности | МП §S7 | `radar/calc/` | тест + docs | ✅ |
| R-04 | Достижимая выручка: НДС, наценки/скидки, доля компании — ASSUMPTION «проверить по ЖНВЛП/закупок» | МП §S7 | `radar/calc/` | AST-тест на литералы | ✅ |
| R-05 | Сценарии low/base/high + tornado CLI + recalc(overrides) с diff и пересечённым правилом | МП §S7, КС слайд 13 | `radar/calc/` | C7-подготовка | ✅ |
| R-06 | XLSX с живыми формулами ≡ Python (LibreOffice headless) | МП §S7, КС слайд 14 | `radar/calc/xlsx.py` | интеграционный тест | ✅ |
| R-07 | Property: монотонность, low≤base≤high, нулевая доля→0, дубль когорты не меняет итог | МП §S7 | `radar/calc/` | hypothesis | ✅ |
| R-08 | Пациенто-циклы (100+80+60=240 упаковок при 1 уп/цикл) | КС материалы п.4 | `radar/calc/` | тест | ✅ |
| R-09 | LTV как выручка компании за курс; CER/ICER — отдельные калькуляторы с допущениями порога | КС материалы | `radar/calc/` | тесты на учебных числах кейса | ✅ |
| R-10 | C1/C2 на уровне выручки (дубль не меняет, вложенная когорта не растёт) | МП §12 | `radar/calc/` | канарейки | ✅ |

## Решения, выпуск, досье (Фаза 5)

| # | Требование | Источник | Файлы | Проверка | Статус |
|---|---|---|---|---|---|
| D-01 | 4 обязательных поля решения + triggered_rule_ids | МП §S8, КС слайд 9 | `radar/decide/` | контракт + тесты | ✅ |
| D-02 | WATCH/DEPRIORITIZE достижимы; отрицательный результат строго понижает с записью причины | МП §S8, КС слайд 10 | `radar/decide/` | C4 | ✅ |
| D-03 | Права unknown → LICENSE/MANUFACTURE не выше WATCH; профиль компании TODO_HUMAN | МП §S8 | `radar/decide/` | тест | ✅ |
| D-04 | Обоснование по стратегии: разработка / лицензирование / производство | КС слайд 9 | `radar/decide/::ActionJustification` | контракт | ✅ контракт |
| D-05 | Выпуск: разделы I/II/Регистрация, diff «было→стало», 3–5 кандидатов без добивания шумом | КС слайд 10, МП §S9 | `radar/issue/` | tests/issue + e2e (F2.1–F2.7), C8 | ✅ |
| D-06 | Один сигнал = одна программа (повтор реестра не раздувает) | КС слайд 12, МП П6 | `radar/issue/` | C1 | ✅ |
| D-07 | radar_candidates_log: ВСЕ кандидаты с признаками на T | МП П4 §S9 | `radar/issue/` | тест | ✅ |
| D-08 | Досье: 5 разделов + пробелы/противоречия/недоступное; JSON/MD/XLSX; дисклеймер | МП §S10, КС слайд 12 | `radar/issue/dossier.py` | приёмка F1 e2e + тест формулировок | ✅ (HTML — follow-up) |
| D-09 | Number-grounding: каждое число текста существует в фактах | МП П7 | `radar/issue/grounding.py` | валидатор + тест + мутация f2-grounding | ✅ |
| D-10 | Плагины: entry-points, no-op, падение → UNAVAILABLE, COMPUTED отдельно, нет доступа к решению | МП §8 | `radar/plugins/` | тесты | ✅ |
| D-11 | Результаты III фазы и совмещённые фазы — в досье как контекст | КС слайд 10, МП §S9 | `radar/issue/events.py` | classify: совмещённые → оба раздела, C8 | ✅ |
| D-12 | Шаг enrich: плагин не меняет решение (тест хэша decide), COMPUTED отдельно в MD с оговоркой, изоляция падений, кэш по снапшоту/плагинам | МП §8, ADR-0014 | `radar/plugins/`, `radar/pipeline_steps.py` | tests/plugins (харнесс + e2e с настоящим снапшотом), мутации волны 7 | ✅ |

## Оркестратор (Фаза 6)

| # | Требование | Источник | Файлы | Проверка | Статус |
|---|---|---|---|---|---|
| O-01 | Кэш sha256(step+code_version+config_hash+inputs); content-addressed; append-only | МП §10.1 | `radar/orchestrator/` | тесты | ✅ |
| O-02 | Локальный/удалённый исполнители за одним интерфейсом, одинаковые хэши | МП §10.1 | `radar/orchestrator/`, `radar/pipeline.py` | `tests/e2e/test_pipeline_remote.py::test_remote_pipeline_matches_local` | ✅ |
| O-03 | Частичная инвалидация: смена цены пересчитывает только calc→decide→issue | МП §10.1, КС слайд 13 | `radar/orchestrator/` | C7 | ✅ |
| O-04 | Lease TTL+heartbeat, переиздание, parked вместо тихого retry | МП §10.1, МЗ | `radar/orchestrator/` | тест убитого воркера | ✅ |
| O-05 | Очередь SQLite WAL только на координаторе; PID/lock вместо pgrep -f | МП §10.1, МЗ урок 3.2 | `radar/orchestrator/` | тест двух координаторов | ✅ |
| O-06 | Бэкап: SQLite .backup → gzip → ротация → integrity_check; приёмник VERIFIER | МЗ §42.2 | `radar/orchestrator/backup.py` | тест восстановления | ✅ |

## Интерфейс, эвал, передача (Фаза 7)

| # | Требование | Источник | Файлы | Проверка | Статус |
|---|---|---|---|---|---|
| U-01 | Экран «Запуск»: период → выпуск + события, изменившие приоритет + индикаторы источников | КС слайд 13, МП §13 | `radar/api/` | tests/api/test_screens.py | ✅ |
| U-02 | Экран «Досье»: у каждого числа источник + три даты | КС слайд 13 | `radar/api/` | tests/api/test_screens.py (дисклеймер+источник) | ✅ |
| U-03 | Экран «Пересчёт»: ползунки → diff-объяснение детерминированное, не LLM | МП §13, КС слайд 13 | `radar/api/` | тест равенства двух вызовов + «без LLM» | ✅ |
| V-01 | Гейты П5: paired bootstrap 2000, Δ≥0.05, P≥0.95, n≥150, worst-class ≥0.25 | МП §12 | `nets/gate.py` (eval-отчёт — `eval/report.py`) | tests/nets/test_gate_and_registry.py | ✅ (на синтетике; реальные метрики — TODO_HUMAN) |
| V-02 | cleanlab после кворума; кривая покрытие–риск в обе стороны; κ | МП §12, МЗ §12.4 | `eval/` | тесты | 🔨 |
| V-03 | Канарейки C1–C7, каждая проверена мутацией | МП §12 | `tests/canary/`, `docs/CANARY_MUTATIONS.md`, `scripts/mutate.py` | Волна 5: C1–C10 через run_pipeline, реестр мутаций, CI-job slow | ✅ |
| V-04 | Метрики сравнения команд (охват трёх стран, пропуски, ложные сигналы, повторы) + время/стоимость/ручные правки | КС слайд 15 | `eval/report.py` | автоотчёт | 🔨 |
| P-04 | make package: прототип, код, инструкция, 2 среза, выпуск, 2–3 досье, XLSX, отчёт, шаги | КС слайд 14 | `scripts/make_package.py` | тест состава пакета | ✅ |
| P-02 | demo.sh: 3 шага защиты одной командой на синтетике без сети | КС слайд 13, МП §16 | `scripts/demo.sh` | прогон | ✅ |
| P-03 | METHODOLOGY.md — детерминированная пошаговая методология всей цепочки | КС слайд 13, МП §17 | `docs/METHODOLOGY.md` | ревью Docs | 🔨 |

## Что человек должен дать (TODO_HUMAN, МП §20 + КС материалы)

См. `docs/TODO_HUMAN.md`. Главные: разметка когорт экспертом (≥150–200 текстов),
профиль компании, реальные справочники РФ с датами и источниками, решение по
лицензиям источников, парсеры, белковый модуль через `CandidateEnricher`.
