# Поиск численности mCRPC/mHSPC/nmCRPC РФ (A5b)

Проверено 2026-12-03 в рамках дозакрытия A5b. Цель — только цитируемая
численность; без источника строка в `cohort_sizes.csv` не добавляется.

## Проверенные источники

| Источник | Запрос/действие | Результат |
|---|---|---|
| Каприн и соавт., 2024, табл. 51 (`data/external/registry_dump.txt`) | C61: 59 405 новых, 343 636 на учёте, 18.1% IV | mHSPC/nmCRPC/mCRPC отсутствуют; IV ≠ M1 — выводить запрещено |
| PubMed E-utilities | `(mCRPC OR "metastatic castration-resistant prostate cancer") AND Russia AND (prevalence OR incidence OR epidemiology)` (15 записей) | ни одной российской численности mCRPC |
| PubMed E-utilities | `(prostate cancer) AND (Russia OR Russian) AND (incidence OR prevalence OR epidemiology)` | 0 записей |
| Crossref API | `mCRPC Russia prevalence prostate` | релевантных численностей РФ нет |
| GLOBOCAN/IARC | публичного API нет; коммерческое использование ограничено | не подключалось без решения по лицензии |

## Итог

`data/reference-live/cohort_sizes.csv` остаётся без mCRPC/mHSPC/nmCRPC:
расчёт честно даёт `not_defined`. Нужен цитируемый источник (онкорегистр,
когортное исследование, публикация с n и as_of) — TODO_HUMAN #14.
Если появится CSV GLOBOCAN (легально полученный), допускается только
`prostate_cancer`-факт, но **не** mCRPC: GLOBOCAN не содержит кастрационной
резистентности.
