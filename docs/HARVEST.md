# Harvest-слой: живой сбор (US/JP/CN) и численности

Сеть допускается ТОЛЬКО здесь; ядро `radar/` и CI работают офлайн.

## Компоненты

| Модуль | Роль |
|---|---|
| `harvest/fetch.py` | HTTP-клиент: rate-limit, retry+backoff, circuit breaker, conditional GET (304 из кэша), смена прокси |
| `harvest/proxy.py` | sticky-пул по хостам, гео-маршруты (jRCT→JP, CDE/NMPA→CN, ГРЛС→RU), cooldown при бане |
| `harvest/captcha.py` | детект челленджей; решатели: manual / ddddocr (image) / capsolver (iframe) |
| `harvest/browser.py` | Camoufox-раннер JS-страниц, локаль/таймзона под гео, скриншоты при сбое |
| `harvest/store.py` | content-addressed сырьё + SQLite-состояние (резюмируемый обход) |
| `harvest/report.py` | `harvest-report.json`: ok/partial/unavailable, страницы/записи/ошибки/капчи |

## Источники и режимы

| Источник | Как | Статус/ограничение |
|---|---|---|
| ctgov | API v2, пагинация | живой |
| chictr | Camoufox, JS-WAF, XML карточки; свои термины (`--chictr-terms`) | живой (WAF-settle; 0 карточек → unavailable) |
| cde | Camoufox, server-rendered HTML, th/td | живой; свои термины (`--cde-terms`, напр. PD-1) |
| nmpa | Camoufox + pajax signed API | без CN-IP прокси → unavailable(waf_blocked) |
| jrct | discovery через ICTRP (`--jrct-terms` → JPRN-jRCT) + Camoufox detail | живой; ToS: исчерпывающий сбор — с разрешения; прямого scraping поиска нет |
| ictrp | FetchClient GET SearchTerm → Trial2 | живой; XML WHO — с кредами; атрибуция; индекс для CN/JP |

```bash
# полный живой срез (все источники, малые лимиты)
uv run python scripts/harvest_snapshot.py --as-of 2026-12-03 --terms prostate \
  --jrct-terms "jRCT* prostate" --cde --cde-terms PD-1 --cde-max 10 \
  --nmpa --nmpa-terms 阿司匹林 --ictrp --ictrp-max 50
```

## Запуск (контейнер)

```bash
cp deploy/prod/harvest.env.example .env.harvest   # RADAR_PROXY_JP/CN/RU, CAPSOLVER_API_KEY (ключи — на сервере)
docker compose --profile harvest run --rm harvest --check   # реальный запуск браузера, не только импорт
```

## Правила

- Приоритет официальных API/экспортов; HTML-парсинг — только где это разрешено ToS/robots.
- Капчи решаются лишь при разрешённом доступе и с ключами пользователя; журнал — в отчёте.
- Прокси/ключи — только env; в git и снапшоты не попадают.
- Сырьё и скриншоты — `data/external/raw/` (gitignored); повторный разбор идёт из кэша.
- Источник недоступен → `unavailable` в манифесте с причиной; никакой подделки.

## Когорты РФ (A5b)

`scripts/harvest_cohorts.py` разбирает таблицу 51 Каприн и соавт. (2024) из
`data/external/registry_dump.txt` и пишет `data/reference-live/cohort_sizes.csv`
(+ meta с источником, страницей и ограничениями).

Численности mHSPC/nmCRPC/mCRPC в таблице НЕТ: IV стадия ≠ M1, долю IV нельзя
переносить на накопленный контингент. Поэтому `cohort_sizes.csv` остаётся без
строк для этих признаков — расчёт честно даёт `not_defined`, а не выдуманное
число. `cohort_sizes.csv.meta.yml` имеет `strict: true`: `known`/`derived` без
`source` (а `derived` без `formula`) отвергаются при загрузке.

## Пары ER без WHO-кредов (B2b)

`scripts/mine_pairs.py` добывает объективные must-link пары через ICTRP:

- crawl-страницы ICTRP (`--crawl-ranges`), фильтр по реестру на стороне скрипта;
- EUCTR-записи часто содержат NCT во вторичных ID (22.5% в калибровке) → пара
  EUCTR↔CT.gov; JPRN даёт внутренние UMIN/jRCT-связи;
- CT.gov studies добираются батчами по API; RawStore+SQLite дают resume;
- split — cluster-aware 60/20/20 (union-find по must-link): одно исследование
  не попадает в train и test одновременно;
- негативы — ДРУГОЕ исследование: компоненты must-link (включая страны одного
  EUCTR-номера) исключаются; приоритет — та же молекула/болезнь, выбор
  детерминированно-разнообразный (без «одного и того же негатива»);
- стоп-гейт: `test ≥ 150` пар, иначе обучение не запускается.

Калибровка (2026-12-03): JPRN даёт ~11% записей со secondary ID (в основном
UMIN/jRCT), ISRCTN/ACTRN ~3%, CT.gov cancer studies ~0.4%; EUCTR — 22.5% NCT.
Полный прогон crawl15: 11000 Trial2 → 10911 записей, 500 NCT, 494 кластера;
после JPRN-добора (800 карточек) — **1765 пар**, split 1092/**369**/**304** →
gate PASS (target 1500 и test 300 достигнуты). Живой ICTRP↔ICTRP (jRCT↔UMIN)
на выборке 800 дал 1 связь; путь закрыт fixture-тестом, полный JPRN-краул —
отдельная длинная операция.

```bash
uv run python scripts/mine_pairs.py --crawl-ranges 15 --max-trials 9000 \
  --concurrency 10 --rate 12 --out data/artifacts/pairs
```

## CLI, XML и живая канарейка

```bash
python -m harvest --check
python -m harvest collect --as-of 2026-12-03 --terms prostate --out data/snapshots
python scripts/live_canary.py --as-of 2026-12-03 --jrct-id jRCT2031210109
```

ICTRP XML включается только с `ICTRP_XML_URL` + `ICTRP_USERNAME/PASSWORD`; без
кредов источник честно `unavailable`. Live canary не входит в CI (сеть только
в harvest-слое); NMPA без `RADAR_PROXY_CN` остаётся `unavailable(waf_blocked)`.
