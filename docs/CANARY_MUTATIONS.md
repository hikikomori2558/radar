# Мутационная проверка канареек C1–C7 (issues #10–#16)

Протокол (RED-TEAM): каждая канарейка проверена реальной мутацией — в машину
вносится точечная поломка, канарейка обязана покраснеть; после отката —
позеленеть. Дата: 2026-11-28. Все мутации выполнены на ветке
`chore/eval-verdict-followups` (main = e0ea6c0), лог в истории коммитов.

| Канарейка | Мутация (что ломалось) | Результат с мутацией | После отката | Issue |
|---|---|---|---|---|
| C1 дубль | Сигналы группируются по record_id вместо program_key | RED: `test_c1_duplicate_does_not_inflate_signals FAILED` | GREEN | #10 |
| C2 пересечение | Убрана проверка дублей подгрупп (raise) | RED: `test_c2_nested_cohort_no_growth FAILED` | GREEN | #11 |
| C3 будущее | Фильтр point-in-time инвертирован (`or True`) | RED: `test_c3_future_ingest_filtered FAILED` | GREEN | #12 |
| C4 негатив | Правило негативного исхода отключено (`if False and …`) | RED: `test_c4_negative_outcome_lowers_priority FAILED` | GREEN | #13 |
| C5 недоступный | `rf_data_available` всегда True («нет данных по РФ» исчезает) | RED: `test_c5_unavailable_source_visible FAILED` | GREEN | #14 |
| C6 плацебо | Скремблирование словами вместо символов (исторический дефект процедуры — был найден самой канарейкой в Ф3) | RED: `test_c6_placebo_noise_yields_no_known FAILED` | GREEN | #15 |
| C7 смена цены | `invalidation_set` возвращает весь DAG для любых входов | RED: `test_c7_price_change_invalidates_only_calc_branch FAILED` | GREEN | #16 |

Итог: 7/7 канареек ловят соответствующую поломку; после отката полный прогон
`pytest tests/canary -m canary` — 7 passed. Матрица V-03 закрывается.
