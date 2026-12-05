#!/usr/bin/env bash
# Обновление кода боевого контура RADAR — на сервере, от root, вне цикла:
#
#   deploy/prod/update.sh                     # origin/main
#   deploy/prod/update.sh <коммит|тег|ветка>  # в том числе откат на прошлый код
#
# git fetch → detached HEAD на коммите → пересборка образов под тегами
# radar-api:<коммит>, radar-pipeline:<коммит> (записываются в cycle.env) →
# radar status в образе → harvest --check → контейнер api на новом образе.
# Срезы, прогоны, состояние и секреты не трогает; следующий цикл соберёт срез
# уже новым кодом. Если пайплайн закреплён (RADAR_PIPELINE_REF ≠ HEAD), его образ
# собирается из worktree RADAR_PIPELINE_DIR на этом коммите, остальное — из checkout.
set -euo pipefail
export BUILDKIT_PROGRESS=plain
REF="${1:-origin/main}"
CONF="${RADAR_CYCLE_CONF:-/etc/radar/cycle.env}"
[[ -f "$CONF" ]] || { echo "[update] нет $CONF" >&2; exit 2; }
# shellcheck disable=SC1090
. "$CONF"
: "${RADAR_HOME:=/opt/radar}"
: "${RADAR_STATE_DIR:=/var/lib/radar}"
: "${RADAR_LOG_DIR:=/var/log/radar}"
: "${RADAR_PIPELINE_REF:=HEAD}"

install -d -m 0755 "$RADAR_STATE_DIR" "$RADAR_LOG_DIR" "$RADAR_HOME/data/run"
exec 9>"$RADAR_STATE_DIR/cycle.lock"
flock -n 9 || { echo "[update] идёт цикл — повторите после его завершения" >&2; exit 1; }
cd "$RADAR_HOME"
# checkout должен быть чистым (кроме игнорируемого: срезы, прогоны, секреты) — иначе правки
# останутся поверх нового кода или не дадут его раскатить
[[ -z "$(git status --porcelain)" ]] || { echo "[update] в $RADAR_HOME есть незакоммиченные файлы — разберитесь вручную:" >&2; git status --short >&2; exit 1; }
git fetch -q origin
git checkout -q --detach "$REF" || git checkout -q --detach "origin/$REF"
sha="$(git rev-parse --short HEAD)"
export RADAR_API_IMAGE="radar-api:$sha"
echo "[update] код: $(git log -1 --format='%h %s' | cut -c1-100)"
bash -n deploy/prod/*.sh deploy/demo/*.sh

COMPOSE=(docker compose -f docker-compose.yml -f deploy/prod/docker-compose.prod.yml)
log="$RADAR_LOG_DIR/update-$(date -u +%Y%m%dT%H%M%SZ).log"
run_logged() {   # <что> <команда…>: полный вывод — в лог, провал — хвост в консоль
    local what="$1"; shift
    if ! "$@" >> "$log" 2>&1; then tail -n 30 "$log" >&2; echo "[update] не удалось: $what ($log)" >&2; exit 1; fi
}
run_logged "сборка образа api" "${COMPOSE[@]}" --profile api build
run_logged "сборка образа harvest" docker compose --profile harvest build

pin="${RADAR_PIPELINE_DIR:-/opt/radar-pipeline}"
if [[ "${RADAR_PIPELINE_REF:-HEAD}" == HEAD ]]; then
    export RADAR_PIPELINE_IMAGE="radar-pipeline:$sha"
    run_logged "сборка образа pipeline" "${COMPOSE[@]}" --profile pipeline build
else
    # пайплайн закреплён на другом коммите: worktree, кэш энкодера — жёсткими ссылками, срезы те же
    if [[ -e "$pin/.git" ]]; then
        run_logged "worktree пайплайна" git -C "$pin" checkout -q --detach "$RADAR_PIPELINE_REF"
    else
        run_logged "worktree пайплайна" git worktree add --detach "$pin" "$RADAR_PIPELINE_REF"
    fi
    [[ -d "$pin/hf-cache/hub" ]] || { mkdir -p "$pin/hf-cache"; cp -al "$RADAR_HOME/hf-cache/." "$pin/hf-cache/"; }
    for s in data/snapshots/*/; do [[ -d "$pin/$s" ]] || cp -a "$s" "$pin/$s"; done
    export RADAR_PIPELINE_IMAGE="radar-pipeline:$(git -C "$pin" rev-parse --short HEAD)"
    run_logged "сборка образа pipeline ($RADAR_PIPELINE_REF)" docker compose --project-directory "$pin" \
        -f "$RADAR_HOME/docker-compose.yml" -f "$RADAR_HOME/deploy/prod/docker-compose.prod.yml" \
        --profile pipeline build
fi
run_logged "radar status в образе" "${COMPOSE[@]}" --profile pipeline run --rm -T pipeline \
    uv run --no-sync radar status
run_logged "harvest --check" docker compose --profile harvest run --rm -T harvest --check

# снапшот механизма — вход шага: в состоянии должна лежать версия нового кода
install -D -m 0644 data/artifacts/oncocore-snapshot-v2.json "$RADAR_STATE_DIR/artifacts/oncocore-snapshot-v2.json"
set_conf() {   # <переменная> <значение> в cycle.env
    if grep -q "^$1=" "$CONF"; then sed -i "s|^$1=.*|$1=$2|" "$CONF"; else echo "$1=$2" >> "$CONF"; fi
}
set_conf RADAR_PIPELINE_IMAGE "$RADAR_PIPELINE_IMAGE"
set_conf RADAR_API_IMAGE "$RADAR_API_IMAGE"
run_logged "контейнер api" "${COMPOSE[@]}" --profile api up -d --no-build
code="$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8790/)"
echo "[update] api: $RADAR_API_IMAGE (HTTP $code), pipeline: $RADAR_PIPELINE_IMAGE — теги в $CONF"
[[ "$code" == 200 ]]
