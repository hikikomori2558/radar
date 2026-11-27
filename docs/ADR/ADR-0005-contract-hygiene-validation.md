# ADR-0005: гигиена контрактов (находки RED-TEAM Ф0)

Статус: принято · Дата: 2026-11-28 · Владелец: ARCHITECT

## Контекст

Адверсариальный разбор Ф0 (RED-TEAM, 25 атак) нашёл: P1 — `snapshot_id` не связан
с `as_of_date` (адресация «датированных срезов» и hash-chain опирается на это
равенство); P2 — пустые строки проходят как значения, хронология дат Provenance
не проверяется, `n` метрик может быть отрицательным, CI-краш на бинарных файлах
в pr_size_guard, hash-поля оркестратора без проверки формы.

## Решение (в контракты, до тега contracts-v1)

1. `SnapshotManifest`: `snapshot_id == as_of_date.isoformat()`; `created_at` —
   `datetime` (ISO, с таймзоной); `SnapshotSource.file_sha256` — lowercase hex64;
   `record_count >= 0`.
2. `Provenance` хронология: `event_date <= publication_date <= ingest_date`
   (где поля присутствуют). Будущий `ingest_date` относительно астрономического
   «сейчас» в контракте НЕ проверяется (недетерминизм запрещён П9); утечку ловит
   point-in-time фильтр и канарейка C3.
3. `Field.KNOWN`: строковое значение обязано быть непустым (после strip).
4. `Assumption` kind=FACT: `source` — непустая строка.
5. `MetricRecord`: `n >= 0` при наличии; `ci_low <= ci_high` при наличии обоих.
6. `orchestrator`: `ArtifactRef.hash`, `Job.inputs_hash`, `StepSpec.config_hash` —
   lowercase hex64.
7. `scripts/pr_size_guard.py`: бинарные строки numstat (`-`) пропускаются.
8. Conftest: авто-маркер `canary`/`redteam` по каталогу теста.

## Не делаем (зафиксировано, чтобы не считалось дырой)

- Проверка «правдоподобия» чисел `Assumption` (magnitude, отрицательность) —
  зона per-key bounds в конфигах вертикали и сценарного ревью (Ф3+), не контракта.
- Связь `ingest_date` с астрономическим временем в контракте — недетерминизм.
