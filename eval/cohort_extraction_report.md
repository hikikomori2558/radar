# Эвал извлечения когорты (rule-LF, self-labeled)

Источник: `data/golden/cohort_extraction.jsonl` (51 текстов EN/RU, разметка
авторов команды; онколог не выделен — см. `docs/GOLDEN_LABELING.md`).
Статус всех метрик — **EXPLORATORY**: проверка правил, не клиническая валидация.

| metric | n | value | note |
|---|---|---|---|
| cohort_extraction.biomarker:brca1_2.accuracy | 3 | None | n=3 < 15: не интерпретируема (МП §12); набл. 3/3 |
| cohort_extraction.biomarker:hrr.accuracy | 1 | None | n=1 < 15: не интерпретируема (МП §12); набл. 1/1 |
| cohort_extraction.biomarker:msi_h.accuracy | 2 | None | n=2 < 15: не интерпретируема (МП §12); набл. 2/2 |
| cohort_extraction.biomarker:psma.accuracy | 2 | None | n=2 < 15: не интерпретируема (МП §12); набл. 2/2 |
| cohort_extraction.disease_state.accuracy | 47 | 1.0 | разметка авторов команды, не клиническая валидация; в гейт не идёт |
| cohort_extraction.ecog.accuracy | 6 | None | n=6 < 15: не интерпретируема (МП §12); набл. 6/6 |
| cohort_extraction.excluded_biomarkers.accuracy | 2 | None | n=2 < 15: не интерпретируема (МП §12); набл. 2/2 |
| cohort_extraction.excluded_prior_therapy.accuracy | 5 | None | n=5 < 15: не интерпретируема (МП §12); набл. 5/5 |
| cohort_extraction.hormone_sensitivity.accuracy | 5 | None | n=5 < 15: не интерпретируема (МП §12); набл. 5/5 |
| cohort_extraction.line_of_therapy.accuracy | 8 | None | n=8 < 15: не интерпретируема (МП §12); набл. 8/8 |
| cohort_extraction.metastasis.accuracy | 2 | None | n=2 < 15: не интерпретируема (МП §12); набл. 2/2 |
| cohort_extraction.prior_therapy.accuracy | 9 | None | n=9 < 15: не интерпретируема (МП §12); набл. 9/9 |
| cohort_extraction.progression_event.accuracy | 4 | None | n=4 < 15: не интерпретируема (МП §12); набл. 4/4 |

Средняя точность по полям: **0.077** (n полей = 13).
