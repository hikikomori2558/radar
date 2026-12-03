# Реестр метрик (МП §11)

Метрика без статуса (EVIDENCE / AGREEMENT / EXPLORATORY / OPERATIONAL) и без n
в отчёты не попадает. В деплой-гейт идёт только EVIDENCE (МЗ: AGREEMENT — нет).
Машиночитаемый слой — `contracts.metrics.MetricRecord`.

| metric_id | name | status | n | value | CI | phase | measured_at | note |
|---|---|---|---|---|---|---|---|---|
| er.pair_precision | ER pair precision (rule-only, must-link по вторичным ID) | EXPLORATORY | 9 | 1.0 | — | Ф2 | 2026-11-28 | n=9 < 15: метрика не интерпретируема (МП §12); precision = 1.0 по построению правил |
| er.pair_recall | ER pair recall (rule-only, по ID-позитивам) | EXPLORATORY | 9 | 1.0 | — | Ф2 | 2026-11-28 | текстовая пара T2a/T2b ушла в review_queue (честная потеря покрытия, не подгонка) |
| er.hard_negative_violations | Нарушения hard negatives (Phase 1/2 одной программы и др.) | EXPLORATORY | 9 | 0.0 | — | Ф2 | 2026-11-28 | 0 нарушений: слияние через cannot-link запрещено |
| er.head.test_accuracy | ER-голова: accuracy на cluster-split test (triplet, text-only) | EVIDENCE | 304 | 0.819 | — | B4 | 2026-12-03 | baseline frozen e5 = 0.740; Δ=0.078, P(Δ>0)=1.000; bootstrap по margins Δ=0.0068; обучение на 1092 парах, 131 456 параметров |
| er.baseline.frozen_cosine_accuracy | Baseline: замороженный e5, cosine без ID | EVIDENCE | 304 | 0.740 | — | B4 | 2026-12-03 | rule-only baseline (same-set, cluster-split; test 304) |
| gate.P5.er_head | Вердикт деплой-гейта ER-головы | EVIDENCE | 304 | 0.078 | — | B4 | 2026-12-03 | PASS; promoted er-head 20261203152709 (threshold 0.971934; веса и registry в git; старый served demoted) |
| gate.P5.not_evaluable | Вердикт деплой-гейта микросетей | NOT_EVALUABLE | — | — | — | Ф2 | 2026-11-28 | нет EVIDENCE-эталона n≥150 → rule-only сервисная ветка (зафиксировано, не «провал») |
| company_profile.status | Источник профиля компании для решателя | EXPLORATORY | — | — | — | Ф4 | 2026-11-29 | профиль из устного выступления на открытии (FACT 00:35:11–00:36:24 с цитатой; остальное ASSUMPTION 00:07:39–00:14:34); официального подтверждения нет — TODO_HUMAN |

Замечания EVAL-агента приёмки Ф2 заносятся в issue #3.
