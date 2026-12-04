# radar — Радар перспективных лекарственных молекул

Заготовка (skeleton) ядра системы «после парсинга» для кейса «Изварино Фарма —
Радар перспективных лекарственных молекул»: нормализация и entity resolution,
когорты, сопоставимость доказательств, расчёт потребности и выручки РФ,
решения, выпуск и досье — на синтетических фикстурах, без сети в ядре.

Спецификация — `RADAR_SWARM_MASTER_PROMPT.md` в корне. Переносимые уроки
см. `docs/ML_LESSONS.md`; ограничения — `docs/LOCKED_DECISIONS.md`.

## Быстрый старт (с нуля, без сети)

```bash
brew install uv          # или curl -LsSf https://astral.sh/uv/install.sh | sh
make install
make verify              # ruff + mypy --strict (contracts, calc) + pytest
make demo                # сценарий защиты: выпуск → 2 досье → пересчёт
```

Данные не нужны: генератор синтетических фикстур (`data/fixtures/`) детерминирован,
пайплайн работает офлайн. Сеть в ядре и тестах запрещена (`docs/LOCKED_DECISIONS.md`).

## Что где (МП §5)

| Каталог | Слой |
|---|---|
| `contracts/` | Типы данных, инварианты, JSON Schema (заморожены после Фазы 0, тег `contracts-v1`) |
| `radar/ingest` | S0: загрузка снимков, diff, mappings |
| `radar/normalize` | S1: правила нормализации |
| `radar/resolve` | S2: entity resolution (молекулы, исследования, программы) |
| `radar/cohort` | S3/S4: извлечение когорт и алгебра (непересекающиеся листья) |
| `radar/evidence` | S5/S6: сопоставимость доказательств, карта конкурентов |
| `radar/calc` | S7: детерминированный расчёт потребности и выручки (Decimal) |
| `radar/decide` | S8: решающие правила рекомендации |
| `radar/issue` | S9/S10: выпуск радара и досье |
| `radar/orchestrator` | S12: DAG, кэш по хэшу входов, Local/Remote исполнители |
| `radar/provenance` | S13: hash-chain, run manifest, независимая верификация |
| `radar/plugins` | S15: CandidateEnricher (заглушка, интерфейс белкового модуля) |
| `radar/api` | S11: FastAPI + 3 экрана сценария защиты |
| `nets/` | Микросети (опционально, extras `nets`; сервисная ветка — rule-only до эталона) |
| `eval/` | S14: эталоны, гейты, канарейки C1–C7 |
| `data/` | Снимки, справочники, фикстуры, эталоны, артефакты (кроме фикстур/golden — вне git) |

## Боевой запуск (Docker, Debian testing)

Образ собирается на `debian:testing-slim` с uv-Python 3.12 и CPU-торчем; в него
запекаются ER-голова (`models/`), живой срез (`data/snapshots/`) и справочник
(`data/reference-live/`), поэтому пайплайн работает **без сети**.

```bash
bash scripts/prepare_hf_cache.sh   # один раз: скачать e5-small в hf-cache/ (~470 МБ)
make docker-build                  # docker compose --profile pipeline build
make docker-prod                   # офлайн-прогон C-среза; результат в data/run/docker
```

`pipeline` использует `network_mode: none`; модель проверяется по sha256 весов,
`run_result.json` содержит `model_status=served`. Тесты и lint — на хосте:
`make verify`. Распределённый запуск (координатор + HTTP-воркеры) — `docs/REMOTE.md`.

## Статус

Прототип собран по фазам МП §16: пайплайн, ER-голова, механизм (M1–M6/M8),
канарейки C1–C18, API на артефактах, Docker Debian testing. Статусы и внешние
блокеры — `docs/PLAN_STATUS.md`; матрица требований — `docs/REQUIREMENTS_TRACEABILITY.md`.
Приёмку объявляет EVAL-агент, не автор кода.
