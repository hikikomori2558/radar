#!/usr/bin/env bash
# Релиз демо-интерфейса RADAR на боевом сервере (выполняется там, от root).
#
#   deploy/demo/release.sh from-dir <каталог demo-ui> <state.json>   # релиз из каталога
#   deploy/demo/release.sh rollback [<релиз>]                         # вернуть прошлый / конкретный
#   deploy/demo/release.sh prune                                      # оставить последние RADAR_DEMO_KEEP
#
# nginx отдаёт /srv/radar-demo/current — симлинк на один из releases/<время UTC>.
# Релиз собирается в новый каталог, сверяется по sha256 и только потом
# переключается атомарно. Не отдаётся — текущий возвращается, неудавшийся
# удаляется: поэтому «прошлый» для отката — всегда последний успешный.
#
# Функции можно подключить и потоком (так работает scripts/deploy_demo.sh):
#    { cat release.sh; cat скрипт; } | ssh root@сервер bash -s
# Тогда ROOT/PORT задает вызывающий скрипт, разбор аргументов не выполняется.
set -euo pipefail

: "${ROOT:=/srv/radar-demo}"       # каталог релизов
: "${PORT:=8787}"                  # порт nginx демо (локальная проверка)
: "${KEEP:=5}"                     # сколько релизов хранить

# current -> $1 (симлинк заменяется переименованием — без окна без цели)
_switch() {
    ln -sfn "$1" "$ROOT/.current.tmp" && mv -T "$ROOT/.current.tmp" "$ROOT/current"
}

# Что отдаёт стенд: HTTP-код главной и совпадение state.json с $1
_healthy() {
    local code
    code="$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/")"
    [[ "$code" == 200 ]] && curl -fsS "http://127.0.0.1:$PORT/data/state.json" | cmp -s - "$1/data/state.json"
}

# Распаковать архив релиза в каталог сборки; путь каталога — в stdout.
release_stage_tgz() {   # <site.tgz>
    local stage
    stage="$(mktemp -d "$ROOT/.stage-XXXXXXXX")"
    tar -xzf "$1" -C "$stage" --no-same-owner && rm -f "$1"
    echo "$stage"
}

# Собранный каталог -> релиз: state.json (если задан), права, манифест sha256,
# атомарное переключение, проверка, возврат при неудаче, ротация.
release_finish() {   # <каталог сборки> [<state.json>]
    local stage="$1" rel prev code
    [[ -f "$stage/index.html" ]] || { echo "в релизе нет index.html" >&2; rm -rf "$stage"; return 1; }
    if [[ -n "${2:-}" ]]; then
        [[ -f "$2" ]] || { echo "нет $2" >&2; rm -rf "$stage"; return 1; }
        install -D -m 0644 "$2" "$stage/data/state.json"
    fi
    chown -R root:root "$stage" && chmod -R u=rwX,go=rX "$stage"
    (cd "$stage" && find . -type f ! -name manifest.sha256 -exec sha256sum {} + | LC_ALL=C sort -k2) \
        > "$stage/manifest.sha256"
    (cd "$stage" && sha256sum --quiet -c manifest.sha256)
    rel="$ROOT/releases/$(date -u +%Y%m%dT%H%M%SZ)"
    [[ -e "$rel" ]] && rel="$rel-$$"
    mv -T "$stage" "$rel"
    echo "релиз собран: $(basename "$rel"), $(find "$rel" -type f | wc -l) файлов, sha256 сверены"

    prev="$(readlink -f "$ROOT/current" 2>/dev/null || true)"
    _switch "$rel"
    if ! _healthy "$rel"; then
        echo "стенд не отдаёт новый релиз — возврат на предыдущий" >&2
        [[ -d "$prev" ]] && _switch "$prev"
        rm -rf "$rel"
        return 1
    fi
    echo "current -> $(basename "$rel"), локальная проверка: HTTP 200, state.json совпал"
    release_prune
}

# Релиз из каталога с файлами демо: без служебного .video_agent и мусора macOS.
release_from_dir() {   # <каталог demo-ui> <state.json>
    local stage
    [[ -f "$1/index.html" && -f "$2" ]] || { echo "нужны <demo-ui>/index.html и <state.json>" >&2; return 1; }
    stage="$(mktemp -d "$ROOT/.stage-XXXXXXXX")"
    (cd "$1" && tar -cf - --exclude='./.video_agent' --exclude='._*' --exclude='.DS_Store' .) \
        | (cd "$stage" && tar -xf - --no-same-owner)
    release_finish "$stage" "$2"
}

# Прошлый релиз — первый по времени после текущего (неудавшихся не остаётся).
release_rollback() {   # [<релиз>]
    local target="${1:-}" cur
    if [[ -z "$target" ]]; then
        cur="$(basename "$(readlink -f "$ROOT/current")")"
        target="$(cd "$ROOT/releases" && ls -1 | LC_ALL=C sort -r | grep -vxF "$cur" | head -1 || true)"
        [[ -n "$target" ]] || { echo "нет релиза для отката" >&2; return 1; }
    fi
    [[ -d "$ROOT/releases/$target" ]] || { echo "нет релиза $target" >&2; return 1; }
    _switch "$ROOT/releases/$target"
    echo "откат: current -> $target, локальная проверка: HTTP $(
        curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/")"
    _healthy "$ROOT/releases/$target"
}

# Оставить KEEP последних релизов (текущий не трогаем) и убрать забытые каталоги сборки.
release_prune() {
    local cur r
    cur="$(basename "$(readlink -f "$ROOT/current")")"
    for r in $(cd "$ROOT/releases" && ls -1 | LC_ALL=C sort -r | tail -n +"$((KEEP + 1))"); do
        if [[ "$r" != "$cur" ]]; then rm -rf -- "$ROOT/releases/$r" && echo "удалён старый релиз $r"; fi
    done
    find "$ROOT" -maxdepth 1 -name '.stage-*' -mmin +60 -exec rm -rf {} +
}

# Самостоятельный запуск: разбор аргументов; потоком (bash -s) — только функции.
if [[ -n "${BASH_SOURCE[0]:-}" && "${BASH_SOURCE[0]}" == "$0" ]]; then
    install -d -m 0755 "$ROOT/releases"
    case "${1:-}" in
        from-dir) [[ $# -eq 3 ]] || { echo "from-dir <каталог demo-ui> <state.json>" >&2; exit 2; }
                  release_from_dir "$2" "$3" ;;
        rollback) [[ $# -le 2 ]] || { echo "rollback [<релиз>]" >&2; exit 2; }
                  release_rollback "${2:-}" ;;
        prune) release_prune ;;
        ''|-h|--help) sed -n '2,/^set -euo/p' "$0" | sed '$d;s/^# \{0,1\}//'; [[ $# -eq 0 ]] && exit 2 ;;
        *) echo "неизвестная команда: ${1:-}" >&2; exit 2 ;;
    esac
fi
