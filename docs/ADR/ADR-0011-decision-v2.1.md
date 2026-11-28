# ADR-0011: решение v2.1 — Comparable-enum, Optional launch_year, валидатор года

Статус: принято · Дата: 2026-11-29 · Владелец: ARCHITECT · Основание: FIX F5.15/F5.17

## Контекст

`evidence_comparable` гулял свободной строкой по decide/comparator/facts; год запуска
в `DecisionFacts` имел 0-сентинел (0 = неизвестно), из-за чего `includes_launch_year`
нельзя было вычислить из полей (`facts.launch_year is not None`); флаг года мог быть
True без числа года в основании (дефект 5 аудита F5-C).

## Решение

1. `contracts/enums.py::Comparable = yes|partial|no|unknown` — единый тип
   сопоставимости для `ComparisonResult`, `DecisionInput.evidence_comparable`,
   `DecisionFacts.comparable`.
2. `DecisionFacts.launch_year: int | None` — None означает «неизвестен»
   (вместо 0-сентинела).
3. Валидатор `Decision._year_in_basis`: `includes_launch_year=True` разрешён ТОЛЬКО
   при `facts.launch_year is not None` И ЧИСЛЕ года в `primary_basis`
   (`str(year) in basis`) — флаг = проверяемое утверждение, не украшение.

## Последствия

- Правило движка: если год известен, число года попадает в основание всегда
  (ветки порогов и прав unknown) — иначе валидатор не даст построить решение.
- Схемы `contracts/jsonschema/` перегенерируются (`make export-schemas`).
- Изменение контрактов после тега `contracts-v2` — по ADR-0007 допускается только
  новым ADR (этот — такой).
