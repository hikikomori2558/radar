# PROD — боевой контур RADAR

Один сервер: сбор источников → прогон → проверки → публикация демо, по таймеру,
без рук. Публичные адреса — <https://projectc.work.gd/radar-demo/> (демо-интерфейс)
и `…/radar-api/` (экраны прогонов). Адреса серверов и ключи — вне репозитория.

## Что где лежит

| Кусок | Где | Кто меняет |
|---|---|---|
| Код, срезы, compose | `/opt/radar` — checkout репозитория, detached HEAD на коммите | `update.sh` |
| Состояние между циклами | `/var/lib/radar/` (`artifacts/`, `published.json`, `last-cycle.json`) | `cycle.sh` |
| Релизы демо | `/srv/radar-demo/releases/<время UTC>`, симлинк `current` | `deploy/demo/release.sh` |
| Конфиг | `/etc/radar/cycle.env` (0600; образец `deploy/prod/cycle.env.example`) | вручную |
| Секреты harvest | `/opt/radar/.env.harvest` (0600; образец `deploy/prod/harvest.env.example`) | вручную |
| Логи шагов | `/var/log/radar/*-<время>.log`; ход цикла — `journalctl -u radar-cycle` | — |
| Бэкапы | `/var/backups/radar/` | `backup.sh` |

Запросы: браузер → Caddy сервера-линка (`handle /radar-demo/*` и `/radar-api/*`,
`uri strip_prefix`) → nginx боевого сервера: `:8787` — статика демо из `current`,
`:8788` → контейнер `api` на `127.0.0.1:8790`. Оба порта открыты только серверу-линку
(`allow/deny` в nginx + ufw). Настройка nginx/ufw — `deploy/demo/bootstrap.sh`.

Контейнеры (`docker-compose.yml`, по профилям): `harvest` — сбор, единственный с
сетью; `pipeline` — прогон без сети (`network_mode: none`), срезы запечены в образ;
`api` — экраны прогонов на том же образе, артефакты только для чтения, порт на
loopback. `deploy/prod/docker-compose.prod.yml` — прод-надстройка: общий тег образа
для `pipeline` и `api` и каталог состояния вместо запечённого `data/artifacts`.

## Недельный цикл

Таймер `radar-cycle.timer`: понедельник 03:00 UTC (+ случайные до 30 минут),
`Persistent=true` — пропуск из-за простоя догоняется. `deploy/prod/cycle.sh` идёт под
`flock` (второй запуск одновременно невозможен):

| Шаг | Что | Гейт → иначе STOP |
|---|---|---|
| 1 | Сбор среза в harvest-контейнере, `as-of` = сегодня. Готовый срез не пересобирается | манифест записан; CT.gov `ok`; записей 50–300 % от прошлого выпуска |
| 2 | Пересборка образа pipeline: запекается новый срез, код тот же | сборка успешна |
| 3 | **Два** прогона: A = `RADAR_BASELINE_SNAPSHOT` (31.10.2026), B = новый срез | `steps/` побайтно равны; `radar verify-chain` цел; модель `served` |
| 4 | Экспорт `state.json` (`scripts/export_demo_state.py`) | экспорт успешен |
| 5 | Релиз демо: `demo-ui/` + новый `state.json` | стенд отдаёт релиз (HTTP 200, `state.json` совпал) |
| 6 | `published.json`, состояние, `api` на новом образе, бэкап, ротация | — |

STOP — ненулевой код сервиса, причина в журнале и в `last-cycle.json`, уведомление,
если задан `RADAR_NOTIFY_URL`. Релиз демо и состояние между циклами остаются прежними.
После исправления причины цикл запускают снова: готовый срез не пересобирается,
однажды опубликованный (`published.json`) не повторяется.

**Состояние между циклами** (`/var/lib/radar/artifacts/`): цепь хэшей, лог кандидатов
(выпуск считает по нему изменения приоритета относительно прошлого выпуска) и
манифесты прогонов. Оба прогона цикла получают копию этого состояния *до* цикла, а в
боевой каталог переносится результат первого — только после публикации. Кэш шагов
(`artifact-*.json`) не переносится никогда: второй прогон честно пересчитывает всё
с нуля, иначе равенство прогонов ничего бы не доказывало.

A фиксирован, чтобы демо каждый раз показывало историю кейса «с 31.10.2026»; скользящее
окно — одна переменная `RADAR_BASELINE_SNAPSHOT`.

Результаты: `data/run/run-<A>-<B>/` — публикуемый прогон (его читают API и экспортёр),
`data/run/.verify/…` — двойник; `published.json` — что и из чего выпущено (коммит, образ,
`chain_tip`); `last-cycle.json` — итог последнего цикла.

## Установка на новый сервер

1. `deploy/demo/bootstrap.sh` — nginx (`:8787`, `:8788`), ufw (см. `docs/DEMO_UI.md`).
2. Docker (ce, compose и buildx плагины), `git`, `fail2ban` (sshd); swap ≥ 4 ГБ — прогон
   с torch идёт на 4 ГБ ОЗУ.
3. `git clone <репозиторий> /opt/radar`. `hf-cache/` (~470 МБ, в git нет) — скопировать
   с машины, где он есть, или `scripts/prepare_hf_cache.sh`.
4. `/opt/radar/.env.harvest` и `/etc/radar/cycle.env` — по образцам.
5. `docker compose --profile pipeline build` (без `hf-cache/` не соберётся) и
   `--profile harvest build`; проверка `--profile harvest run --rm harvest --check`.
6. `deploy/prod/install.sh` — юниты и таймеры systemd, каталог состояния.

## Ручной запуск, повтор, откат

```bash
systemctl start radar-cycle.service           # цикл сейчас (ход: journalctl -u radar-cycle -f)
RADAR_AS_OF=2026-12-08 deploy/prod/cycle.sh    # по уже собранному срезу, если цикл шёл не сегодня
RADAR_FORCE=1 deploy/prod/cycle.sh             # перевыпустить уже опубликованный срез
scripts/deploy_demo.sh --rollback              # демо на прошлый релиз (с машины разработчика)
ssh <сервер> /opt/radar/deploy/demo/release.sh rollback   # то же на сервере
deploy/prod/update.sh <коммит|тег>             # откат кода: пересборка образов, перезапуск api
```

## Обновление кода

Цикл код не тянет: прогон и релиз всегда из одного коммита. `deploy/prod/update.sh [<ref>]`
(по умолчанию `origin/main`): fetch → detached HEAD на коммите → пересборка образов под
тегом `radar-pipeline:<коммит>` (тег записывается в `cycle.env`) → `--check` harvest →
перезапуск `api`. Следующий цикл собирает срез уже новым кодом.

## Бэкап и восстановление

`radar-backup.timer` (ежедневно) и конец каждого цикла: `deploy/prod/backup.sh` →
`/var/backups/radar/radar-<время>.tar.zst` — срезы, прогоны, `artifacts/` (цепь, лог
кандидатов, манифесты), `published.json`, конфиг и `.env.harvest`. Хранятся 14
суточных и 8 воскресных копий.

Восстановление на новом сервере: установка по списку выше → распаковать архив в `/`
(`tar -C / -xpf <архив>`) → `install.sh` → `update.sh <коммит из published.json>`.

## Ограничения и решения

- API публичный, без авторизации (решение заказчика); при необходимости — basic auth
  в nginx-сайте `radar-api`.
- Вход по SSH-паролю сохранён (решение заказчика); от перебора — fail2ban.
- Прокси и ключи источников — только в `.env.harvest`; без них источник честно
  `unavailable`, подмены нет.
- Цепь хэшей растёт (~250 записей на прогон). Начать новую: `chain.jsonl` убрать в архив,
  на его место — пустой файл; старая цепь остаётся проверяемой в бэкапах.
- Удалённый исполнитель (воркеры на других узлах) — `docs/REMOTE.md`; по умолчанию
  `executor=local` на том же узле.
