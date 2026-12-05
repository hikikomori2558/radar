#!/bin/sh
# Контейнер работает только на чтение (docker-compose.yml: read_only, tmpfs /tmp).
#  - Firefox при старте пишет в $HOME (без этого — «Could not find profile folder»):
#    HOME уводим в tmpfs.
#  - Сборка браузера (2,5 ГБ) — в образе, в tmpfs её не копируем: camoufox запускаем
#    явным путём (CAMOUFOX_EXECUTABLE_PATH — тогда он не ищет её в кэше и не докачивает),
#    а его рабочий кэш (fontconfig) — в tmpfs через XDG_CACHE_HOME.
# Затем — обычный вход harvest (--check | collect …).
set -e
export HOME=/tmp/radar-home
export XDG_CACHE_HOME=/tmp/radar-cache
mkdir -p "$HOME" "$XDG_CACHE_HOME"
: "${CAMOUFOX_EXECUTABLE_PATH:=/opt/camoufox/current/camoufox-bin}"
export CAMOUFOX_EXECUTABLE_PATH
exec python -m harvest "$@"
