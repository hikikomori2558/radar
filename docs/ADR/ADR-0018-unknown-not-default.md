# ADR-0018: Недостаток данных = UNKNOWN/not_defined, не дефолт

Статус: принято · Дата: 2026-11-29 · Владелец: ARCHITECT · Основание: Волна W0 (MECHANISM_PLAN §W0-a), D-01

## Контекст

D-01 (верифицирован): при `eligible_source=missing` (алгебра когорт не нашла
численности) `step_calc` передавал `eligible=None`, `compute` молча
подставлял учебное `eligible.base=1000` из `config/calc_defaults.yml` →
9 из 10 программ демо показывали «1000 пациентов / 28 800 000 ₽», а решатель
проходил пороги (`R-revenue-watch-floor`, `R-treated-watch-floor`) на
выдуманном числе. No-op assert в тесте шагов маскировал дефект.

МП §S4: «не определено» — легальный результат; LOCKED_DECISIONS п.8/п.3
запрещают выдавать учебные значения за расчёт.

## Решение

1. Любая величина, определяющая решение или расчёт, без источника —
   `UNKNOWN`/`not_defined`; дефолт не подставляется.
2. Численность когорты: алгебра вернула `missing` → `DemandResult.not_defined=True`,
   `missing_inputs=["eligible"]` (`compute(cohort_size_missing=True)`); решатель:
   floors=`not_defined` → `R-not-defined` → WATCH; в досье раздел 4 — «не определено».
3. Учебные значения живут только в `config/calc_defaults.yml` (помечены
   synthetic) и применяются ТОЛЬКО в осознанном synthetic-режиме, когда
   вызывающий явно оставляет `eligible_source="assumption"`; в боевом
   режиме шаг calc обязан подавать `not_defined`.
4. Красный тест: `tests/e2e/test_mechanism_honesty.py::test_missing_cohort_is_not_defined`
   (через `run_pipeline`); регрессия no-op assert —
   `tests/e2e/test_pipeline_steps.py::test_calc_three_scenarios_distinct`.

## Последствия

- Демо честно: программы без численности показывают «не определено» (не
  выдумку); пороги решателя не проходят на мусорных числах.
- Правило распространяется на все будущие входы (MECHANISM_PLAN §W3, ADR-0015):
  prevalence, ГРЛС, verified_by — отсутствие данных = UNKNOWN.
