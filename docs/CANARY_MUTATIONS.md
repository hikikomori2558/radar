# Мутационная проверка канареек C1–C10 (issues #10–#16, #59)

Протокол (RED-TEAM): каждая канарейка проверена реальной мутацией — в машину
вносится точечная поломка, канарейка обязана покраснеть; после отката —
позеленеть.

С **Волны 5** мутации живут в РЕЕСТРЕ `scripts/mutate.py` (накапливаются
с Волны 1) и гоняются автоматически:

```bash
uv run python scripts/mutate.py --list            # реестр
uv run python scripts/mutate.py --all --max-wave 7   # все (CI-job slow, issue #59)
uv run python scripts/mutate.py c1-merge          # одна
```

CI: job `mutations-and-traceability` (`.github/workflows/slow.yml`) — по
расписанию (пн 04:00 UTC) и вручную; красный job = «мутация не ловится
тестом» или битая трассировка матрицы.

## Канареечные мутации реестра (волна 5, FIX F9.1/F9.2)

| Канарейка | mutation_id | Что ломается | Тест (tests/canary/) |
|---|---|---|---|
| C1 дубль | `c1-merge` | must-link по вторичному ID игнорируется (условие инвертировано) | `test_c1_duplicate_does_not_inflate` |
| C2 пересечение | `c2-duplicate-cohort` | дубль подгруппы — не ошибка (raise снят) | `test_c2_nested_cohort_no_growth` |
| C3 будущее | `c3-future-filter` | point-in-time фильтр отключён | `test_c3_future_ingest_does_not_change_hashes` |
| C4 негатив | `c4-negative` | правило негативного исхода отключено (`if False and …`) | `test_c4_negative_outcome_deprioritizes` |
| C5 недоступный | `c5-unavailable` | недоступные источники теряются при diff | `test_c5_unavailable_source_visible` |
| C6 плацебо | (см. ниже, ручная) | скремблирование словами (исторический дефект процедуры) | `test_c6_placebo_noise_yields_no_known` |
| C7 цена | `c7-price-branch` | assumptions вне ключа кэша (пересчёт лишних шагов) | `test_c7_price_change_recomputes_exactly_calc_branch` |
| C8 I-фаза | `f2-classifier` (волна 4) | совмещённый классификатор всегда «II фаза» | `test_c8_new_phase1_lands_in_section` |
| C9 безымянные | `c9-unresolved` | безымянные теряются молча (unresolved пуст) | `test_c9_unnamed_records_do_not_inflate_programs` |
| C10 год | `c10-launch-year` | launch_year не влияет на горизонт | `test_c10_launch_year_changes_horizon_and_action` |

## История (Волны 1–4, ручные прогоны до реестра)

2026-11-28, ветка `chore/eval-verdict-followups` (main = e0ea6c0): 7/7 канареек
C1–C7 ловили поломку и зеленели после отката (issues #10–#16). Детали таблицы
первой ревизии — в истории этого файла.
