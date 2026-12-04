# PLAN_STATUS — реестр закрытия планов

Обновлено: 2026-12-04. Источник истины — код + тесты + артефакты; статус без
проверяемого доказательства не ставится.

## Закрыто (код и тесты в main)

| Блок | Что | Доказательство |
|---|---|---|
| B2b/B3/B4 | ER-пары 1765/test 304, голова 81.9% vs 74.0%, provenance энкодера, gate P5, registry | `docs/metrics_registry.md`, `tests/nets/*`, `models/registry.json` |
| A5b | mCRPC РФ — честный `not_defined` (цитируемого числа нет) | `docs/COHORT_SOURCES.md`, `tests/e2e/test_mechanism_honesty.py` |
| C/W2 | OncoCore v2, mechanism step, профиль/практика/резистентность/crowding | `tests/mechanism/*`, `data/artifacts/oncocore-snapshot-v2.json` |
| M2 | biomarker_vocab в extractor, D-12 `BRCA wild-type`, C13/C15 | `tests/canary/test_canaries_mechanism.py`, `tests/guards/test_biomarker_regex_guard.py` |
| M4/D-03 | crowding по мишени + давление конкурентов по программам | `tests/mechanism/test_crowding.py`, `tests/e2e/test_pipeline.py` |
| M6/M8 | предикаты decide, C11/C12, tri-state резистентности, положительный e2e | `tests/decide/test_engine.py`, `tests/e2e/test_mechanism_positive.py` |
| P6 | SOAP ICTRP XML, POST без кредов в URL, harvest-образ, PII, полный CT.gov sample | `tests/harvest/test_ictrp_xml.py`, `tests/ingest/test_mappings_v2.py` |
| C11–C18 | канарейки механизма + мутации волны 8 | `tests/canary/test_canaries_mechanism.py`, `scripts/mutate.py` |
| API/UI | артефактные экраны, 4 ползунка, карточки механизма/модели | `tests/api/test_screens.py`, `docs/DEFENSE_SCRIPT.md` |
| Packaging | снимки/reference-live/models/OncoCore v2/выбранный run; без hf-cache | `tests/api/test_package.py`, `scripts/make_package.py` |
| M7 | новизна в выпуске: новая мишень + класс вне РФ-практики | `tests/issue/test_novelty.py`, `tests/canary/test_canaries_mechanism.py::test_c19_novelty_flags_new_target_and_class` |

## Закрыто: CN/JP discovery

- jRCT: ICTRP-индекс `JPRN-jRCT...` → native detail; прямого поиска jRCT нет (ToS).
- ChiCTR/CDE/NMPA: свои термины доходят до коллекторов; 0 записей и частичные сбои — явный статус.
- JPRN native detail не добавляется без подтверждённого endpoint/ToS; JPRN-UMIN доступен через ICTRP.
- Прокси-маршруты: `datasearch.nmpa.gov.cn`, `www.chictr.org.cn`; конфиг грузится из `config/harvest/proxies.yml`, если задан.

## Отложено осознанно (MECHANISM_PLAN §5)

- Real HTTP Remote executor — только Local; Remote остаётся интерфейсом.

## W6: code-complete, external data gated

- Alteration frequency: схема/загрузчик/досье готовы; live TCGA/cBioPortal не подключён без лицензии, поэтому фактов нет.
- AR-варианты и мультилейбл-когорты: нужны цитируемый источник, эксперт и метки — остаются `TODO_HUMAN`/`PLUMBING_ONLY`, не выдумываются.

## Внешние блокеры (не код)

- Численность mCRPC/mHSPC/nmCRPC РФ с цитируемым источником (TODO_HUMAN #14).
- Экспертное `verified_by` правил КР РПЖ (TODO_HUMAN; до него WATCH по C12).
- Prevalence HRR/BRCA с citation (C13; сейчас пусто).
- Креды WHO ICTRP XML; CN-прокси для NMPA; ГРЛС/КР/цены/патенты/regimen.
- Лицензии GLOBOCAN/COSMIC; эталонные метки cleanlab/эксперта.

## Как проверить

```bash
make verify
uv run --no-sync python scripts/check_traceability.py
uv run --no-sync python scripts/mutate.py --all --max-wave 8   # slow
```

## Боевой прогон 2026-12-04 (Debian testing, offline)

- Образ: `radar-prod:20261204b` (Debian testing, uv Python 3.12, CPU torch, `[nets,enrich]`,
  OncoCore v2, e5-small cache; `network_mode: none`).
- Изолированный каталог сервера: `/opt/radar-prod-20261204b`; существующие контейнеры
  (`compass_*`, `zc-*`) не перезапускались.
- Два прогона `radar run --from 2026-10-31 --to 2026-12-03`:
  `diff -rq run1/docker/steps run2/docker/steps` → пусто (побайтное равенство).
- `model_status=served` (20261203152709), `stub_steps=[]`, 234 решения.
- `enrich`: `ok=9`, `no_targets=222`, `not_applicable=3` — плагин читает v2.
- `mechanism`: `no_rules`/`no_targets` (мишени есть у 12 программ; правил КР для них нет).
- 3 досье × (json/md/xlsx); `verify-chain`: 237 записей, chain ЦЕЛА.
- Мутации: `scripts/mutate.py --all --max-wave 8` → 27/27 PASS (RED→GREEN).
