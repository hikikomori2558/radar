# ADR-0012: Внешний источник знаний OncoCore — контракт снапшота v1

Статус: accepted; реализовано (v1/v2, loader/mechanism, PR5–PR11) · Дата: 2026-11-29 · Владелец: BRIDGE/oncocore

## Контекст

МП §8 запрещает интегрировать белковый/структурный модуль и оставляет только
интерфейс-заглушку `CandidateEnricher` (контракт в `contracts/plugins.py`,
загрузка через entry-points `radar.plugins`, no-op по умолчанию, упавший
плагин не валит пайплайн). Реализация «не наша» — она существует отдельно:
**OncoCore Workbench** (`oncocore/` в корне этого репозитория) — пан-онко
воркбенч: 278 драйверов GRCh38, сигнатуры COSMIC SBS (NNLS), NG86 dN/dS,
WT→Mut биофизика (Грантам, Варбург pH 7.4/6.5, неоантигены 9/15-мер),
клинико-генетический роутер КР МЗ РФ / RUSSCO / ESCAT (RUO), обогащение
UniProt / AlphaFold / PDB / CIViC.

Ограничения радара (LOCKED_DECISIONS LD-1, LD-3, LD-10): сеть в ядре
запрещена; OncoCore онлайн-система. Отсюда единственная корректная форма
интеграции — **офлайн-артефакт**: OncoCore отдельно собирает
версионированный снапшот знаний, радар читает его файлом через плагин.

## Решение

1. **Контракт снапшота** — `oncocore/schemas/oncocore-snapshot-v1.schema.json`
   (JSON Schema 2020-12, `schema_version: "1.0"`). Живёт в каталоге oncocore,
   НИ ОДИН замороженный контракт `contracts/` не изменяется.
2. **Статусы фактов** зеркалят `contracts.base.FieldStatus`
   (known / unknown / unavailable; conflict зарезервирован), инварианты те же:
   недоступное значение не несёт `value`.
3. **Провенанс** зеркалит `contracts.base.Provenance`:
   `source_id` / `record_locator` / `ingest_date` / `raw_sha256` /
   `snapshot_id` (event/publication — опциональны; хронология
   event ≤ publication ≤ ingest проверяется эмиттером и тестом).
4. **Детерминизм** (П9): `snapshot_id = sha256` канонической сериализации
   (сортировка ключей, компактные разделители) payload **без** `generated_at`
   и с пустыми `provenance.snapshot_id`; после вычисления id подставляется во
   все провенансы. Один вход → байт-в-байт один выход (тест).
5. **Таксономия ключей фактов** (фриз v1):
   `target.role`, `target.pathway`, `target.locus.grch38`,
   `target.hotspots.canonical`, `target.uniprot.accession`,
   `target.length.aa`, `target.domains`, `target.structure.alphafold`,
   `target.resistance.rules`; зарезервированы префиксы `biomarker.*` (P4,
   prevalence-справочники) и `vertical.*` (P3, лексиконы) — пока пусто.
6. **Канал резистентности**: `resistance_rules` — плоский дайджест правил
   КР МЗ РФ / RUSSCO / ESCAT уровня 1–2 из версионируемого ассета
   `backend/assets/minzdrav_ru_onco.json` (69 правил, v2026.11-onco-v1);
   каждый target получает `target.resistance.rules` с rule_id.
7. **Лицензии** фиксируются в снапшоте (UniProt CC-BY 4.0, AlphaFold CC-BY 4.0,
   RCSB PDB CC0 1.0, CIViC CC-BY 4.0, KB — curatorial RUO).
8. **Эмиттер** — `oncocore/scripts/make_snapshot.py` (офлайн, только файлы и
   локальный кэш структур); **читатель** — будущий P2: entry-point
   `radar.plugins`, читающий снапшот из `data/artifacts/`, без тяжёлых
   зависимостей (uv.lock радара не меняется).
9. Плагин, как предписано МП §8: факты `COMPUTED` показываются отдельно,
   решение рекомендации не меняют, статус UNAVAILABLE при отсутствии
   снапшота (rule-only деградация).

## Последствия

- Ядро радара остаётся офлайн-детерминированным; биология обновляется
  независимым циклом (пересборка снапшота → новый snapshot_id → инвалидация
  только enrichment-ветки DAG, семантика C7).
- Замороженные контракты не тронуты; при приёмке ADR достаточно ревью
  схемы и таксономии ключей.
- Обязанности: oncocore отвечает за состав/корректность/лицензии снапшота;
  радар — за корректное чтение и отображение; решение остаётся за rule-движком.
- Приёмка (EVAL): (а) снапшот из демо-когорты валиден по схеме;
  (б) тесты детерминизма и мутации KB зелёные
  (`oncocore/tests/test_snapshot_contract.py`, 6 тестов);
  (в) инварианты Field/Provenance соблюдены (зеркальные тесты).

## Референсы

- `oncocore/schemas/oncocore-snapshot-v1.schema.json` — контракт v1
- `oncocore/scripts/make_snapshot.py` — эмиттер
- `oncocore/tests/test_snapshot_contract.py` — приёмочные тесты
- МП §6.1, §8, §13; LOCKED_DECISIONS LD-1/LD-3/LD-10/LD-12; ADR-0005
