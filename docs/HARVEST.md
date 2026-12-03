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

## Запуск (контейнер)

```bash
cp .env.harvest.example .env.harvest   # RADAR_PROXY_JP/CN/RU, CAPSOLVER_API_KEY
docker compose --profile harvest run --rm harvest --check
```

## Правила

- Приоритет официальных API/экспортов; HTML-парсинг — только где это разрешено ToS/robots.
- Капчи решаются лишь при разрешённом доступе и с ключами пользователя; журнал — в отчёте.
- Прокси/ключи — только env; в git и снапшоты не попадают.
- Сырьё и скриншоты — `data/external/raw/` (gitignored); повторный разбор идёт из кэша.
- Источник недоступен → `unavailable` в манифесте с причиной; никакой подделки.
