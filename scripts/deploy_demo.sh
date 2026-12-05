#!/usr/bin/env bash
# Деплой демо-интерфейса RADAR (demo-ui/) на боевой сервер.
#
#   scripts/deploy_demo.sh                  # залить релиз и переключить current
#   scripts/deploy_demo.sh --rollback       # вернуть предыдущий релиз
#   scripts/deploy_demo.sh --rollback <релиз>
#
# Сервер настраивается один раз (deploy/demo/bootstrap.sh): nginx отдаёт
# /srv/radar-demo/current — симлинк на один из /srv/radar-demo/releases/<время>.
# Релиз собирает deploy/demo/release.sh (тот же код — в недельном цикле):
# новый каталог, сверка sha256, атомарное переключение, последние 5. Доступ на
# сервер — только по SSH-ключу (BatchMode), пароли скрипт не принимает. Адрес
# сервера и путь к ключу — вне репозитория: deploy/demo/deploy.env (образец
# deploy.env.example); переменные окружения имеют приоритет над файлом.
set -euo pipefail

ENV_FILE="${RADAR_DEMO_ENV:-$(cd "$(dirname "$0")/.." && pwd)/deploy/demo/deploy.env}"
# shellcheck disable=SC1090
[[ -f "$ENV_FILE" ]] && . "$ENV_FILE"
: "${RADAR_DEMO_HOST:?не задан RADAR_DEMO_HOST (root@<сервер>): заполните deploy/demo/deploy.env по образцу deploy.env.example}"
HOST="$RADAR_DEMO_HOST"
ROOT="${RADAR_DEMO_ROOT:-/srv/radar-demo}"
PORT="${RADAR_DEMO_PORT:-8787}"
KEY="${RADAR_DEMO_SSH_KEY:-$HOME/.ssh/id_ed25519}"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
SRC="$REPO/demo-ui"
REL_SH="$REPO/deploy/demo/release.sh"

# ControlPath — короткий путь к сокету (лимит 104 байта), поэтому не $TMPDIR macOS.
SSH=(ssh -i "$KEY" -o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=20
     -o ControlMaster=auto -o ControlPersist=60
     -o "ControlPath=/tmp/radardemo.%C" "$HOST")

# Выполнить bash-скрипт (stdin) на сервере вместе с функциями release.sh.
# Параметры — именем=значение, они уходят первой строкой скрипта: ssh склеивает
# аргументы в строку для удалённого shell, и пустой аргумент или путь с пробелом
# исказились бы.
run_remote() {
    local prelude="" kv
    for kv in "$@"; do prelude+="${kv%%=*}=$(printf '%q' "${kv#*=}")"$'\n'; done
    { printf '%s' "$prelude"; cat "$REL_SH"; cat; } | "${SSH[@]}" bash -s
}

[[ -f "$SRC/index.html" && -f "$REL_SH" ]] || { echo "нет $SRC/index.html или $REL_SH" >&2; exit 1; }
# ROOT и PORT попадают в командную строку ssh в кавычках — только такие символы.
[[ "$ROOT" =~ ^/[A-Za-z0-9._/-]+$ && "$PORT" =~ ^[0-9]+$ ]] || {
    echo "недопустимые RADAR_DEMO_ROOT/RADAR_DEMO_PORT: '$ROOT' :'$PORT'" >&2; exit 2; }

WORK=""
cleanup() { if [[ -n "$WORK" ]]; then rm -rf "$WORK"; fi; }
trap cleanup EXIT

# Неудавшийся релиз не оставляет следов: иначе --rollback выбрал бы его как «прошлый».
deploy() {
    local tgz="$ROOT/.incoming-$(date -u +%Y%m%dT%H%M%SZ).tgz" list
    WORK="$(mktemp -d)"; list="$WORK/files"
    echo "→ $HOST"

    # состав релиза: всё из demo-ui, кроме служебного .video_agent и мусора macOS
    (cd "$SRC" && find . -type f ! -path './.video_agent/*' ! -name '._*' ! -name '.DS_Store' \
        | LC_ALL=C sort) > "$list"
    COPYFILE_DISABLE=1 tar --no-xattrs --no-recursion -czf "$WORK/site.tgz" -C "$SRC" -T "$list"

    {
        cat <<'SRV'
set -euo pipefail
stage="$(release_stage_tgz "$TGZ")"
if ! (cd "$stage" && sha256sum --quiet -c - <<'MAN'
SRV
        # целостность пересылки: манифест sha256 локальных файлов сверяется на сервере
        (cd "$SRC" && xargs shasum -a 256 < "$list")
        cat <<'SRV'
MAN
    ); then
    rm -rf "$stage"
    echo "файлы дошли с искажениями, current не тронут" >&2
    exit 1
fi
release_finish "$stage" ""
SRV
    } > "$WORK/remote.sh"

    "${SSH[@]}" "install -d -m 0755 '$ROOT' && cat > '$tgz'" < "$WORK/site.tgz"
    if ! run_remote "ROOT=$ROOT" "PORT=$PORT" "TGZ=$tgz" < "$WORK/remote.sh"; then
        "${SSH[@]}" "rm -f '$tgz'" || true
        echo "релиз не собран, current не тронут" >&2
        exit 1
    fi
}

rollback() {
    run_remote "ROOT=$ROOT" "PORT=$PORT" "WANT=${1:-}" <<'SRV'
release_rollback "$WANT"
SRV
}

case "${1:-}" in
    "") deploy ;;
    --rollback) rollback "${2:-}" ;;
    -h|--help) sed -n '2,/^set -euo/p' "$0" | sed '$d;s/^# \{0,1\}//' ;;
    *) echo "неизвестный аргумент: $1 (см. --help)" >&2; exit 2 ;;
esac
