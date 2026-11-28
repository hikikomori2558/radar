# ADR-0007: контракты v2 (schema_version 2.0, тег contracts-v2)

Статус: принято · Дата: 2026-11-28 · Владелец: ARCHITECT · Основание: FIX F0.7 (раздел 11)

## Контекст

Аудит (`RADAR_FIX_PROMPT.md`) показал, что контракты v1 не поддерживают
исправления F3–F6: нет направления благоприятности допущений (сценарии
непроверяемы по исходу), нет временной оси и годовой таблицы выручки (год
запуска не влияет на вывод), биомаркеры — «значение-ключ лексикона» вместо
статуса, исключающие признаки смешаны с признаками когорты, извлечение из
текста без span-провенанса, грейд/флаги сопоставимости не контракты, решение
не несёт структурных чисел, нет признака исторического снимка (point-in-time).

## Решение (выполнено тремя PR под тегом `contracts-v2`)

**PR-1 calc (merged):**
- `Assumption.favorable: up|down|neutral` — обязательно; сценарии по ИСХОДУ
  (`pessimistic|base|optimistic` вместо low/base/high);
- `Assumption.override_log: list[str]` вместо мутации `note`;
- `PriceAssumption.price_basis: incl_vat|excl_vat`;
- `DemandResult`: `launch_year`, `horizon_start/end`, `revenue_by_year`,
  `revenue_horizon_total` (инвариант: total = Σ by_year и покрытие горизонта), `view_note`.

**PR-2 cohort (merged):**
- `BiomarkerStatus` enum; `Cohort.biomarkers: dict[str, Field[BiomarkerStatus]]`;
- `Cohort.excluded_prior_therapy`, `excluded_biomarkers`, `eligibility_flags`;
- `Cohort.ecog: Field[set[str]]` (множество допустимых значений);
- `Candidate.text_offset/text_length/rule_id` — span-провенанс обязателен;
- enums `SectionKind`, `ComparabilityFlagKind`.

**PR-3 trial+decision (этот PR):**
- `Intervention` (name/type/role) + `Trial.interventions` — молекулы из интервенций (F6.1);
- `Trial.allocation`, `masking`, `arms_count`, `median_followup_months` (F5.2/F5.3/F8.2);
- `Endpoint.primary: bool` — сравнение первичных по kind (F5.6);
- `DecisionFacts` (launch_year, три выручки, horizon_total, thresholds, break_even_*) —
  `includes_*` вычисляются из полей, а не подстрок (F5.15/F5.16); `Decision.facts` обязателен;
- `contracts/evidence_contracts.py`: `ComparabilityFlag(kind, severity, detail)`, `Grade(value, basis, inputs)`;
- `SnapshotManifest.backfilled: bool` (F8.4).

## Миграция

- `schema_version` → `"2.0"`; `contracts/jsonschema/` перегенерирована (23 схемы);
- вызывающий код и тесты мигрированы: `radar/calc/{engine,inputs,scenarios}`, `radar/cli.py`,
  `radar/api/main.py`, `radar/cohort/extractor.py`, `radar/decide/engine.py`, тесты
  (calc/cohort/decide/issue/api/canary + контрактные v2-тесты);
- `migrate_v1_to_v2` для данных golden/фикстур: правило «favorable=neutral, если не задан» —
  только при загрузке конфигов; в контракте поле обязательное (без дефолта).

## Последствия

- Тег `contracts-v2`; дальнейшие изменения контрактов — только новым ADR.
- Волны 1–7 (F1–F9) опираются на v2-поля; поля `facts`, `favorable`, `backfilled`,
  span-провенанс — не «опциональные украшения», а входы гейтов.
- Пороги `revenue_watch/treated_watch` продолжают считаться по «текущей» выручке;
  переход порогов/решения на `revenue_horizon_total` — часть F5-C facts (Волна 2),
  зафиксировать в METHODOLOGY при выполнении.
