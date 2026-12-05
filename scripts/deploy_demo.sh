#!/usr/bin/env bash
# Деплой демо-интерфейса RADAR (demo-ui/) на боевой стенд.
#
#   scripts/deploy_demo.sh                  # залить релиз и переключить current
#   scripts/deploy_demo.sh --rollback       # вернуть предыдущий релиз
#   scripts/deploy_demo.sh --rollback <релиз>
#
# Стенд настаивается один раз (deploy/demo/bootstrap.sh): nginx отдаёт
# /srv/radar-demo/current — симлинк на один из /srv/radar-demo/releases/<время>.
# Релиз собирается в новый каталог, сверяется по sha256 и только потом
# переключается атомарно; хранятся последние 5. Доступ на сервер — только по
# SSH-ключу (BatchMode), пароли скрипт не принимает. Адрес стенда и путь к
# ключу — вне репозитория: deploy/demo/deploy.env (образец deploy.env.example);
# переменные окружения имеют приоритет над файлом.
set -euo pipefail

ENV_FILE="${RADAR_DEMO_ENV:-$(cd "$(dirname "$0")/.." && pwd)/deploy/demo/deploy.env}"
# shellcheck disable=SC1090
[[ -f "$ENV_FILE" ]] && . "$ENV_FILE"
: "${RADAR_DEMO_HOST:?не задан RADAR_DEMO_HOST (root@<стенд>): заполните deploy/demo/deploy.env по образцу deploy.env.example}"
HOST="$RADAR_DEMO_HOST"
ROOT="${RADAR_DEMO_ROOT:-/srv/radar-demo}"
PORT="${RADAR_DEMO_PORT:-8787}"
KEY="${RADAR_DEMO_SSH_KEY:-$HOME/.ssh/id_ed25519}"
SRC="$(cd "$(dirname "$0")/.." && pwd)/demo-ui"

# ControlPath — короткий путь к сокету (лимит 104 байта), поэтому не $TMPDIR macOS.
SSH=(ssh -i "$KEY" -o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=20
     -o ControlMaster=auto -o ControlPersist=60
     -o "ControlPath=/tmp/radardemo.%C" "$HOST")

# Выполнить bash-скрипт (stdin) на стенде. Параметры — именем=значение, они уходят
# первой строкой скрипта: ssh склеивает аргументы в строку для удалённого shell,
# и пустой аргумент или путь с пробелом исказились бы.
run_remote() {
    local prelude="" kv
    for kv in "$@"; do prelude+="${kv%%=*}=$(printf '%q' "${kv#*=}")"$'\n'; done
    { printf '%s' "$prelude"; cat; } | "${SSH[@]}" bash -s
}

[[ -f "$SRC/index.html" ]] || { echo "нет $SRC/index.html" >&2; exit 1; }
# ROOT и PORT попадают в командную строку ssh в кавычках — только такие символы.
[[ "$ROOT" =~ ^/[A-Za-z0-9._/-]+$ && "$PORT" =~ ^[0-9]+$ ]] || {
    echo "недопустимые RADAR_DEMO_ROOT/RADAR_DEMO_PORT: '$ROOT' :'$PORT'" >&2; exit 2; }

WORK=""
cleanup() { if [[ -n "$WORK" ]]; then rm -rf "$WORK"; fi; }
trap cleanup EXIT

# Переключить current на релиз и убедиться, что стенд его отдаёт.
switch_to() {
    run_remote "REL=$1" "ROOT=$ROOT" "PORT=$PORT" <<'SRV'
set -euo pipefail
[[ -d "$REL" ]] || { echo "нет релиза $REL" >&2; exit 1; }
ln -sfn "$REL" "$ROOT/.current.tmp" && mv -T "$ROOT/.current.tmp" "$ROOT/current"
code="$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/")"
echo "current -> $(basename "$REL"), локальная проверка: HTTP $code"
[[ "$code" == 200 ]] || { echo "стенд не отдаёт сайт (HTTP $code)" >&2; exit 1; }
SRV
}

# Неудавшийся релиз не должен оставаться: иначе --rollback выбрал бы его как «прошлый».
deploy() {
    local rel="$ROOT/releases/$(date -u +%Y%m%dT%H%M%SZ)"
    local list manifest
    WORK="$(mktemp -d)"; list="$WORK/files"; manifest="$WORK/manifest"
    echo "→ $HOST:$rel"

    # состав релиза — манифест: всё из demo-ui, кроме служебного .video_agent и мусора macOS
    (cd "$SRC" && find . -type f ! -path './.video_agent/*' ! -name '._*' ! -name '.DS_Store' \
        | LC_ALL=C sort) > "$list"
    (cd "$SRC" && xargs shasum -a 256 < "$list") > "$manifest"

    "${SSH[@]}" "install -d -m 0755 '$rel'"
    COPYFILE_DISABLE=1 tar --no-xattrs --no-recursion -czf - -C "$SRC" -T "$list" \
        | "${SSH[@]}" "cat > '$rel/site.tgz'"

    {
        cat <<'SRV'
set -euo pipefail
cd "$REL"
tar -xzf site.tgz --no-same-owner && rm -f site.tgz
chown -R root:root . && chmod -R u=rwX,go=rX .
sha256sum --quiet -c - <<'MAN'
SRV
        cat "$manifest"
        cat <<'SRV'
MAN
echo "релиз собран: $(find . -type f | wc -l) файлов, sha256 совпали"
SRV
    } > "$WORK/remote.sh"

    if ! run_remote "REL=$rel" < "$WORK/remote.sh"; then
        "${SSH[@]}" "rm -rf '$rel'" || true
        echo "релиз не собран, каталог $rel удалён, current не тронут" >&2
        exit 1
    fi
    switch_to "$rel"
    prune
}

# Оставить 5 последних релизов (текущий не трогаем).
prune() {
    run_remote "ROOT=$ROOT" <<'SRV'
set -euo pipefail
cd "$ROOT/releases"
cur="$(basename "$(readlink "$ROOT/current")")"
for r in $(ls -1 | LC_ALL=C sort -r | tail -n +6); do
    if [[ "$r" != "$cur" ]]; then rm -rf -- "$r" && echo "удалён старый релиз $r"; fi
done
SRV
}

# Какой релиз считать предыдущим: имя хронологично (UTC), неудавшихся не остаётся.
rollback() {
    local target
    target="$(run_remote "ROOT=$ROOT" "WANT=${1:-}" <<'SRV'
set -euo pipefail
cd "$ROOT/releases"
if [[ -n "$WANT" ]]; then [[ -d "$WANT" ]] || { echo "нет релиза $WANT" >&2; exit 1; }; echo "$WANT"; exit 0; fi
cur="$(basename "$(readlink "$ROOT/current")")"
for r in $(ls -1 | LC_ALL=C sort -r); do
    if [[ "$r" != "$cur" ]]; then echo "$r"; exit 0; fi
done
echo "нет релиза для отката" >&2; exit 1
SRV
)"
    echo "← откат на $target"
    switch_to "$ROOT/releases/$target"
}

case "${1:-}" in
    "") deploy ;;
    --rollback) rollback "${2:-}" ;;
    -h|--help) sed -n '2,/^set -euo/p' "$0" | sed '$d;s/^# \{0,1\}//' ;;
    *) echo "неизвестный аргумент: $1 (см. --help)" >&2; exit 2 ;;
esac
