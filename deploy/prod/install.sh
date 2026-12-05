#!/usr/bin/env bash
# Установка боевого контура RADAR на сервере — от root, из checkout, идемпотентно:
#
#   cd /opt/radar && bash deploy/prod/install.sh
#
# Юниты и таймеры systemd (radar-cycle, radar-backup), каталоги состояния и логов,
# /etc/radar/cycle.env по образцу (если его нет), снапшот механизма в состояние,
# контейнер api. Код и образы готовят заранее — docs/PROD.md, «Установка».
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
CONF="${RADAR_CYCLE_CONF:-/etc/radar/cycle.env}"
if [[ ! -f "$CONF" ]]; then
    install -d -m 0755 "$(dirname "$CONF")"
    install -m 0600 "$HERE/cycle.env.example" "$CONF"
    echo "install: создан $CONF по образцу — проверьте значения"
fi
# shellcheck disable=SC1090
. "$CONF"
: "${RADAR_HOME:=/opt/radar}"
: "${RADAR_STATE_DIR:=/var/lib/radar}"
: "${RADAR_LOG_DIR:=/var/log/radar}"

install -d -m 0755 "$RADAR_STATE_DIR/artifacts" "$RADAR_LOG_DIR" "$RADAR_HOME/data/run"
install -m 0644 "$RADAR_HOME/data/artifacts/oncocore-snapshot-v2.json" \
    "$RADAR_STATE_DIR/artifacts/oncocore-snapshot-v2.json"
install -m 0644 "$HERE"/systemd/radar-*.service "$HERE"/systemd/radar-*.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now radar-cycle.timer radar-backup.timer > /dev/null 2>&1
if (cd "$RADAR_HOME" && docker compose -f docker-compose.yml -f deploy/prod/docker-compose.prod.yml \
        --profile api up -d --no-build) > /dev/null 2>&1; then
    echo "install: контейнер api — HTTP $(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8790/) на 127.0.0.1:8790"
else
    echo "install: контейнер api не запущен — сначала соберите образы: deploy/prod/update.sh" >&2
fi
systemctl list-timers 'radar-*' --no-pager | sed -n '1,3p'
echo "install: готово — цикл вручную: systemctl start radar-cycle.service"
