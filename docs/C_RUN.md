# C-прогон: приёмка (2026-12-03)

## Входы

- Срезы: `data/snapshots/2026-10-31` (backfilled, 201 CT.gov) → `2026-12-03`
  (ctgov 244, ChiCTR 12, jRCT 2, ICTRP 36). CDE/NMPA/jprn/fda/pmda/publications —
  `unavailable` с причиной (NMPA `waf_blocked`, нужен CN-прокси).
- Справочник: `data/reference-live` (molecules из ChEMBL, cohort_sizes с
  `strict: true`; mCRPC отсутствует — `not_defined`, без выдумывания).
- Модель: `models/registry.json` — served `er-head 20261203152709`,
  threshold 0.971934, gate PASS (test 304: 0.819 vs baseline 0.740).
- Механизм: `data/artifacts/oncocore-snapshot-v2.json` (детерминированный
  emitter, schema 2.0).

## Результат (`data/run/c-mech2`)

- `model_status`: served, version 20261203152709.
- `mechanism.snapshot.status = ok`; 234 программы: 222 `no_targets` (молекулы
  вне molecules.csv), 12 `no_rules` (нет правила КР по (PRAD, ген)).
- 234 решения, все `watch` (`R-not-defined` + `R-rights-unknown`):
  mCRPC численность отсутствует, пороги не оцениваются (ADR-0018).
- 3 досье с реальными record_id/URL; `stub_steps = []`.
- Два независимых прогона: `artifacts` байт-идентичны, `recomputed = []`.
- `radar verify-chain`: цепь цела.

## Ограничения

- CDE в срезе 0 записей (WAF/термины) — исправлен честный статус `unavailable`.
- NMPA недоступна без `RADAR_PROXY_CN`; WHO XML — без кредов.
- mCRPC/mHSPC/nmCRPC РФ — внешний источник (TODO_HUMAN #14).
- `no_targets` — не ошибка join: molecules.csv покрывает только 5 INN/кодов.

## Прод (с 05.12.2026)

Боевой прогон больше не запускается руками: его выполняет недельный цикл
`deploy/prod/cycle.sh` на выделённом сервере (сбор среза → пересборка образа →
два прогона с проверкой побайтного равенства и цепи → экспорт `state.json` →
релиз демо). Устройство, гейты, откат и бэкап — `docs/PROD.md`.
