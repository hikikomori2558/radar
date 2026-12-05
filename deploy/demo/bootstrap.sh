#!/usr/bin/env bash
# Первичная настройка боевого сервера RADAR (Ubuntu/Debian, от root, идемпотентно):
#
#   ssh -i ~/.ssh/id_ed25519 root@<сервер> 'EDGE_IP=<сервер-линк> bash -s' < deploy/demo/bootstrap.sh
#
# Адреса — вне репозитория (deploy/demo/deploy.env.example).
#
# Что делает: nginx на :8787 (демо: статика из /srv/radar-demo/current) и на
# :8788 (API экранов прогонов -> контейнер на 127.0.0.1:8790). Клиент у обоих
# портов один — публичный край, Caddy сервера-линка с маршрутами
# https://projectc.work.gd/radar-demo/* и /radar-api/*; остальных не пускают
# nginx и ufw (SSH остаётся открытым как был). Сам сайт заливается отдельно:
# scripts/deploy_demo.sh; контейнер API и недельный цикл — deploy/prod (docs/PROD.md).
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive

: "${EDGE_IP:?задайте EDGE_IP=<IP сервера-линка с Caddy>: только ему открыты порты сервера}"
PORT="${PORT:-8787}"
API_PORT="${API_PORT:-8788}"

command -v nginx >/dev/null || { apt-get update -q </dev/null; apt-get install -y -q nginx </dev/null; }
install -d -m 0755 /srv/radar-demo/releases

cat > /etc/nginx/sites-available/radar-demo <<NGX
# RADAR demo stand — источник истины: deploy/demo/bootstrap.sh в репозитории RADAR.
# Публичный адрес один: https://projectc.work.gd/radar-demo/* — Caddy на сервере-линке
# делает uri strip_prefix /radar-demo и проксирует сюда, путь приходит без префикса.
server {
    listen $PORT default_server;
    server_name _;

    root /srv/radar-demo/current;
    index index.html;

    # клиент — только публичный край; 127.0.0.1 — локальная проверка после деплоя
    allow $EDGE_IP;
    allow 127.0.0.1;
    deny all;

    server_tokens off;
    charset utf-8;

    # ссылки на ассеты не хэшированы (?v=N в index.html): кэшировать только со сверкой ETag
    add_header Cache-Control "no-cache" always;
    add_header X-Content-Type-Options nosniff always;
    add_header Referrer-Policy strict-origin-when-cross-origin always;

    gzip on;
    gzip_vary on;
    gzip_comp_level 5;
    gzip_min_length 1024;
    gzip_types text/plain text/css text/javascript application/javascript application/json image/svg+xml;

    location / {
        try_files \$uri \$uri/ =404;
    }
}
NGX

ln -sfn /etc/nginx/sites-available/radar-demo /etc/nginx/sites-enabled/radar-demo

# API экранов прогонов (radar/api) — контейнер на loopback; префикс /radar-api обрезает Caddy края.
cat > /etc/nginx/sites-available/radar-api <<NGX
# RADAR API — источник истины: deploy/demo/bootstrap.sh в репозитории RADAR.
# Публичный адрес: https://projectc.work.gd/radar-api/* — Caddy сервера-линка делает
# uri strip_prefix /radar-api и проксирует сюда; приложение получает пути без префикса.
server {
    listen $API_PORT;
    server_name _;

    allow $EDGE_IP;
    allow 127.0.0.1;
    deny all;

    server_tokens off;

    # экраны пересчитываются по артефактам прогона: кэшировать только со сверкой ETag
    proxy_hide_header Cache-Control;
    add_header Cache-Control "no-cache" always;
    add_header X-Content-Type-Options nosniff always;
    add_header Referrer-Policy strict-origin-when-cross-origin always;

    location / {
        proxy_pass http://127.0.0.1:8790;
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto https;
        proxy_read_timeout 30s;
    }
}
NGX
ln -sfn /etc/nginx/sites-available/radar-api /etc/nginx/sites-enabled/radar-api

rm -f /etc/nginx/sites-enabled/default      # приветственная страница на :80 не нужна
nginx -t
systemctl enable --now nginx
systemctl reload nginx

if command -v ufw >/dev/null; then
    # без раннего exit в awk: под pipefail он ронял скрипт по SIGPIPE (sshd -T дописывал в закрытый пайп)
    SSH_PORT="$(sshd -T 2>/dev/null | awk '/^port /{ if (!p) p = $2 } END { print p }')"
    ufw default deny incoming
    ufw default allow outgoing
    ufw allow "${SSH_PORT:-22}"/tcp comment 'ssh'
    ufw allow from "$EDGE_IP" to any port "$PORT" proto tcp comment 'radar-demo: публичный край'
    ufw allow from "$EDGE_IP" to any port "$API_PORT" proto tcp comment 'radar-api: публичный край'
    ufw --force enable
    ufw status verbose | sed -n '1,14p'
else
    echo "ufw нет: порты $PORT/$API_PORT закрыты только allow/deny в nginx" >&2
fi

api_code="$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$API_PORT/" || true)"
echo "=== сервер готов: nginx на :$PORT (демо) и :$API_PORT (API, сейчас HTTP $api_code) ==="
