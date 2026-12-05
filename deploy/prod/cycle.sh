#!/usr/bin/env bash
# Недельный цикл RADAR — на боевом сервере, от root (таймер radar-cycle, deploy/prod/systemd/):
#
#   1 сбор среза → 2 пересборка образа → 3 два прогона (равенство + цепь) →
#   4 экспорт state.json → 5 релиз демо → 6 published.json, состояние, ротация, бэкап
#
# Каждый шаг закрыт гейтом. Провал — STOP с ненулевым кодом: релиз демо и состояние
# между циклами остаются прежними. Код цикл не тянет (это update.sh): прогон и релиз
# собираются из одного коммита — того, что лежит в RADAR_HOME.
# Конфиг — /etc/radar/cycle.env (образец cycle.env.example). Повторный запуск в тот же
# день идемпотентен: готовый срез не пересобирается, опубликованный не повторяется.
set -euo pipefail
export BUILDKIT_PROGRESS=plain

log() { echo "[$(date -u +%FT%TZ)] $*"; }

STOP_STEP=0
NOTE=""
stop() { STOP_STEP="$1"; NOTE="$2"; log "STOP (шаг $1): $2 — предыдущий релиз остаётся"; exit 1; }

CONF="${RADAR_CYCLE_CONF:-/etc/radar/cycle.env}"
[[ -f "$CONF" ]] || { echo "[cycle] нет $CONF — установите из deploy/prod/cycle.env.example" >&2; exit 2; }
# shellcheck disable=SC1090
. "$CONF"
: "${RADAR_HOME:=/opt/radar}"                 # checkout репозитория
: "${RADAR_STATE_DIR:=/var/lib/radar}"        # состояние между циклами
: "${RADAR_LOG_DIR:=/var/log/radar}"
: "${RADAR_DEMO_ROOT:=/srv/radar-demo}"
: "${RADAR_DEMO_PORT:=8787}"
: "${RADAR_MIN_RATIO:=50}"                    # гейт счётчика, % от прошлого выпуска
: "${RADAR_MAX_RATIO:=300}"
: "${RADAR_KEEP_RUNS:=8}"
: "${RADAR_KEEP_RELEASES:=5}"
: "${RADAR_PIPELINE_REF:=HEAD}"             # HEAD = код checkout; иначе коммит/тег пайплайна
: "${RADAR_PIPELINE_DIR:=/opt/radar-pipeline}"   # worktree закреплённого пайплайна
: "${RADAR_PIPELINE_IMAGE:=radar-pipeline:latest}"
export RADAR_STATE_DIR RADAR_PIPELINE_IMAGE

notify() {   # лучшее усилие: ответ и ошибки вебхука на цикл не влияют
    local payload
    payload="$(python3 -c 'import json, sys; print(json.dumps({"text": sys.argv[1]}, ensure_ascii=False))' "$1")"
    curl -fsS -m 20 -X POST -H 'Content-Type: application/json' -d "$payload" "$RADAR_NOTIFY_URL" \
        >/dev/null 2>&1 || true
}

AS_OF="${RADAR_AS_OF:-$(date -u +%F)}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
STEP=0
RESULT="failed"
WORK=""
SKIPPED=0          # нечего делать — не считаемся результатом и не шумим вебхуком
on_exit() {
    local code=$?
    [[ $code -eq 0 ]] && RESULT="ok"
    log "цикл завершён: $RESULT (шаг $STEP)${NOTE:+ — $NOTE}"
    [[ -n "$WORK" ]] && rm -rf "$WORK"
    if [[ -n "${RADAR_STATE_DIR:-}" ]]; then
        python3 - "$RADAR_STATE_DIR/last-cycle.json" "$STAMP" "$RESULT" "$STEP" "$AS_OF" "$NOTE" <<'PY'
import json, sys
from datetime import UTC, datetime
path, stamp, result, step, as_of, note = sys.argv[1:7]
payload = {"cycle": stamp, "finished_at": datetime.now(UTC).isoformat(timespec="seconds"),
           "result": result, "stopped_at_step": int(step), "snapshot": as_of, "note": note}
open(path, "w", encoding="utf-8").write(json.dumps(payload, ensure_ascii=False) + "\n")
PY
    fi
    if [[ -z "${RADAR_NOTIFY_URL:-}" || $SKIPPED == 1 ]]; then return 0; fi
    notify "RADAR: цикл $RESULT (шаг $STEP)${NOTE:+ — $NOTE}, срез $AS_OF"
}
trap on_exit EXIT

for v in RADAR_BASELINE_SNAPSHOT RADAR_HARVEST_TERMS RADAR_REFERENCE_SNAPSHOT; do
    [[ -n "${!v:-}" ]] || { echo "[cycle] в $CONF не задано $v" >&2; exit 2; }
done
[[ "$RADAR_BASELINE_SNAPSHOT" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]] || { echo "[cycle] RADAR_BASELINE_SNAPSHOT — дата YYYY-MM-DD" >&2; exit 2; }
[[ "$RADAR_MIN_RATIO" =~ ^[0-9]+$ && "$RADAR_MAX_RATIO" =~ ^[0-9]+$ ]] || { echo "[cycle] RADAR_MIN_RATIO/MAX_RATIO — целые проценты" >&2; exit 2; }

cd "$RADAR_HOME"
ARTIFACTS="$RADAR_STATE_DIR/artifacts"
PUBLISHED="$RADAR_STATE_DIR/published.json"
install -d -m 0755 "$RADAR_STATE_DIR" "$RADAR_LOG_DIR" "$RADAR_HOME/data/run"
rm -rf "$RADAR_STATE_DIR"/artifacts.old.* "$RADAR_STATE_DIR"/cycle-????????   # застрявшие после сбоя

exec 9>"$RADAR_STATE_DIR/cycle.lock"
flock -n 9 || { SKIPPED=1; log "цикл уже выполняется (lock занят) — выход"; exit 0; }

COMPOSE=(docker compose -f docker-compose.yml -f deploy/prod/docker-compose.prod.yml)
# <source_id> <status> <record_count> строками из манифеста среза
_manifest_rows() {
    python3 - "$1" <<'PY'
import json, sys
for s in json.load(open(sys.argv[1], encoding="utf-8"))["sources"]:
    print(s["source_id"], s["status"], s["record_count"])
PY
}
published_field() {   # <поле> из published.json или пусто
    python3 -c 'import json, sys
try:
    print(json.load(open(sys.argv[1], encoding="utf-8")).get(sys.argv[2]) or "")
except (OSError, ValueError):
    print("")' "$PUBLISHED" "$1"
}

if [[ -f "$PUBLISHED" && "$(published_field snapshot_b)" == "$AS_OF" && "${RADAR_FORCE:-0}" != 1 ]]; then
    STEP=0; SKIPPED=1; log "срез $AS_OF уже опубликован ($(published_field demo_release)) — нечего делать"
    exit 0
fi
WORK="$(mktemp -d "$RADAR_STATE_DIR/cycle-XXXXXXXX")"
log "цикл $STAMP: код $(git rev-parse --short HEAD), окно $RADAR_BASELINE_SNAPSHOT → $AS_OF"

# ---- 1. Сбор среза (сеть только здесь) ------------------------------------------------
STEP=1
SNAP="$RADAR_HOME/data/snapshots/$AS_OF"
[[ "$AS_OF" > "$RADAR_BASELINE_SNAPSHOT" ]] || stop 1 "срез $AS_OF не новее базового $RADAR_BASELINE_SNAPSHOT"
if [[ -f "$SNAP/manifest.json" ]]; then
    log "шаг 1: срез $AS_OF уже собран — пропуск"
else
    log "шаг 1: сбор среза $AS_OF (${RADAR_HARVEST_FLAGS:-только CT.gov})"
    read -r -a extra <<< "${RADAR_HARVEST_FLAGS:-}"
    harvest_log="$RADAR_LOG_DIR/harvest-$STAMP.log"
    install -d -m 0755 -o 10001 -g 10001 "$SNAP" data/external   # сборщик — не root (uid из Dockerfile)
    if ! "${COMPOSE[@]}" --profile harvest run --rm -T harvest collect --as-of "$AS_OF" \
            --terms "$RADAR_HARVEST_TERMS" --pages "${RADAR_HARVEST_PAGES:-3}" "${extra[@]}" \
            > "$harvest_log" 2>&1; then
        rm -rf "$SNAP"      # половина среза не должна выглядеть как готовая
        tail -n 15 "$harvest_log" >&2
        stop 1 "сбор не удался ($harvest_log)"
    fi
    chmod -R a+rX "$SNAP"; tail -n 4 "$harvest_log"
fi

# гейт: манифест записан, CT.gov в порядке, записей в разумном окне от прошлого выпуска
[[ -f "$SNAP/manifest.json" ]] || stop 1 "манифест среза не записан"
rows="$(_manifest_rows "$SNAP/manifest.json")" || stop 1 "манифест среза не читается"
read -r _ ctgov_status ctgov_count <<< "$(grep -E '^ctgov ' <<< "$rows" || true)"
[[ "${ctgov_status:-}" == ok && "${ctgov_count:-0}" =~ ^[1-9][0-9]*$ ]] \
    || stop 1 "CT.gov в срезе $AS_OF: статус '${ctgov_status:-нет}', записей ${ctgov_count:-0}"

ref_snapshot="$(published_field snapshot_b)"
ref_count="$(published_field ctgov_count)"
if [[ -z "${ref_count:-}" ]]; then     # первый цикл: опора — последний ручной выпуск
    ref_snapshot="$RADAR_REFERENCE_SNAPSHOT"
    ref_count="$( (_manifest_rows "$RADAR_HOME/data/snapshots/$ref_snapshot/manifest.json" 2>/dev/null || true) \
        | awk '$1=="ctgov"{print $3}')"
fi
[[ "${ref_count:-0}" =~ ^[1-9][0-9]*$ ]] || stop 1 "нет опоры гейта счётчика (published.json, срез $ref_snapshot)"
if (( ctgov_count * 100 < ref_count * RADAR_MIN_RATIO || ctgov_count * 100 > ref_count * RADAR_MAX_RATIO )); then
    stop 1 "записей CT.gov $ctgov_count — вне окна ${RADAR_MIN_RATIO}–${RADAR_MAX_RATIO}% от $ref_count (срез $ref_snapshot)"
fi
log "шаг 1: ок — CT.gov ok, записей $ctgov_count (прошлый выпуск: $ref_count, срез $ref_snapshot)"

# ---- 2. Образ: новый срез запекается, код тот же --------------------------------------
STEP=2
build_log="$RADAR_LOG_DIR/build-$STAMP.log"
build_dir="$RADAR_HOME"
if [[ "$RADAR_PIPELINE_REF" != HEAD ]]; then    # пайплайн закреплён: собираем из его worktree
    build_dir="$RADAR_PIPELINE_DIR"
    [[ -e "$build_dir/.git" ]] || stop 2 "нет worktree $build_dir для пайплайна $RADAR_PIPELINE_REF (deploy/prod/update.sh)"
    for s in data/snapshots/*/; do              # новые срезы — в контекст сборки
        [[ -d "$build_dir/$s" ]] || cp -a "$s" "$build_dir/$s"
    done
fi
log "шаг 2: сборка образа $RADAR_PIPELINE_IMAGE из $(git -C "$build_dir" rev-parse --short HEAD)"
(cd "$build_dir" && docker compose --project-directory "$build_dir" \
     -f "$RADAR_HOME/docker-compose.yml" -f "$RADAR_HOME/deploy/prod/docker-compose.prod.yml" \
     --profile pipeline build) > "$build_log" 2>&1 \
    || { tail -n 30 "$build_log" >&2; stop 2 "сборка образа не удалась ($build_log)"; }
image_id="$(docker image inspect -f '{{.Id}}' "$RADAR_PIPELINE_IMAGE")"

# ---- 3. Два прогона из одного состояния ------------------------------------------------
STEP=3
RUN_ID="run-$RADAR_BASELINE_SNAPSHOT-$AS_OF"
RUN_DIR="data/run/$RUN_ID"                 # публикуемый прогон (его читают API и экспортёр)
TWIN_DIR="data/run/.verify/$RUN_ID"        # двойник: доказательство воспроизводимости
rm -rf "$RUN_DIR" "$TWIN_DIR"
# Состояние между циклами: цепь хэшей, лог кандидатов, манифесты прогонов. Оба прогона
# получают его копию ДО цикла — иначе двойник читал бы лог и кэш шагов первого прогона
# и совпадение ничего бы не доказывало. Кэш (artifact-*.json) не переносится никогда.
install -d -m 0755 "$ARTIFACTS"
install -m 0644 data/artifacts/oncocore-snapshot-v2.json "$ARTIFACTS/oncocore-snapshot-v2.json"
cp -a "$ARTIFACTS" "$WORK/a"
cp -a "$ARTIFACTS" "$WORK/b"
find "$WORK/a" "$WORK/b" -name 'artifact-*.json' -delete
for n in 1 2; do
    state="$WORK/a"; out="$RUN_DIR"
    [[ $n == 2 ]] && { state="$WORK/b"; out="$TWIN_DIR"; }
    run_log="$RADAR_LOG_DIR/run-$STAMP-$n.log"
    log "шаг 3: прогон $n из 2"
    if ! RADAR_ARTIFACTS_DIR="$state" "${COMPOSE[@]}" --profile pipeline run --rm -T pipeline \
            uv run --no-sync radar run --from "$RADAR_BASELINE_SNAPSHOT" --to "$AS_OF" \
            --reference data/reference-live --models-registry models/registry.json --out "$out" \
            > "$run_log" 2>&1; then
        tail -n 30 "$run_log" >&2
        stop 3 "прогон $n не удался ($run_log)"
    fi
done
[[ -f "$RUN_DIR/run_result.json" && -f "$TWIN_DIR/run_result.json" ]] || stop 3 "прогон не записал run_result.json"
if ! diff -rq "$RUN_DIR/steps" "$TWIN_DIR/steps" > "$WORK/diff.txt" 2>&1; then
    head -n 20 "$WORK/diff.txt" >&2
    stop 3 "два прогона разошлись"
fi
if ! RADAR_ARTIFACTS_DIR="$WORK/a" "${COMPOSE[@]}" --profile pipeline run --rm -T pipeline \
        uv run --no-sync radar verify-chain > "$RADAR_LOG_DIR/verify-$STAMP.log" 2>&1; then
    cat "$RADAR_LOG_DIR/verify-$STAMP.log" >&2
    stop 3 "hash-chain повреждена"
fi
model="$(python3 -c 'import json, sys; print((json.load(open(sys.argv[1], encoding="utf-8")).get("model_status") or {}).get("status") or "")' "$RUN_DIR/run_result.json")"
[[ "$model" == served ]] || stop 3 "модель не обслужена (model_status=$model)"
log "шаг 3: ок — прогоны побайтно равны, цепь цела, модель served"

# ---- 4. Экспорт state.json (на хосте: экспортёру нужен только python3) ----------------
STEP=4
STATE_JSON="$WORK/state.json"
python3 scripts/export_demo_state.py --run-dir "$RUN_DIR" --out "$STATE_JSON" \
    --snapshots-dir data/snapshots --code-ref "$(git rev-parse --short HEAD)" \
    || stop 4 "экспорт state.json не удался"

# ---- 5. Релиз демо -------------------------------------------------------------------
STEP=5
log "шаг 5: релиз демо"
ROOT="$RADAR_DEMO_ROOT" PORT="$RADAR_DEMO_PORT" KEEP="$RADAR_KEEP_RELEASES" \
    bash deploy/demo/release.sh from-dir "$RADAR_HOME/demo-ui" "$STATE_JSON" \
    || stop 5 "релиз демо не собран"

# ---- 6. Публикация -------------------------------------------------------------------
STEP=6
release_path="$(readlink -f "$RADAR_DEMO_ROOT/current")"
python3 - "$RUN_DIR/run_result.json" "$SNAP/manifest.json" "$PUBLISHED.tmp" "$(git rev-parse HEAD)" \
    "$image_id" "$release_path" <<'PY'
import json, sys
from datetime import UTC, datetime
result = json.load(open(sys.argv[1], encoding="utf-8"))
manifest = json.load(open(sys.argv[2], encoding="utf-8"))
payload = {
    "published_at": datetime.now(UTC).isoformat(timespec="seconds"),
    "run_id": result["run_id"],
    "snapshot_a": result["snapshot_ids"][0],
    "snapshot_b": result["snapshot_ids"][-1],
    "ctgov_count": next(s["record_count"] for s in manifest["sources"] if s["source_id"] == "ctgov"),
    "programs": len(result.get("decisions") or {}),
    "chain_tip": result.get("chain_tip"),
    "commit": sys.argv[4],
    "image_id": sys.argv[5],
    "demo_release": sys.argv[6],
}
open(sys.argv[3], "w", encoding="utf-8").write(json.dumps(payload, ensure_ascii=False, indent=1) + "\n")
PY
mv -f "$PUBLISHED.tmp" "$PUBLISHED"

# состояние переходит к новому выпуску только теперь, когда релиз опубликован
cp -a "$WORK/a" "$ARTIFACTS.new.$$" && find "$ARTIFACTS.new.$$" -name 'artifact-*.json' -delete
mv "$ARTIFACTS" "$ARTIFACTS.old.$$" && mv "$ARTIFACTS.new.$$" "$ARTIFACTS"
rm -rf "$ARTIFACTS.old.$$"
# лог кандидатов выпуска → состояние: по нему следующий выпуск считает изменения приоритета (F2.5)
install -m 0644 "$RUN_DIR/radar_candidates_log.jsonl" "$ARTIFACTS/radar_candidates_log.jsonl"

"${COMPOSE[@]}" --profile api up -d --no-build > "$RADAR_LOG_DIR/api-$STAMP.log" 2>&1 \
    || log "ПРЕДУПРЕЖДЕНИЕ: контейнер api не перезапущен на новом образе ($RADAR_LOG_DIR/api-$STAMP.log)"
if [[ -f deploy/prod/backup.sh ]]; then    # у бэкапа есть и свой дневной таймер
    RADAR_IN_CYCLE=1 bash deploy/prod/backup.sh > "$RADAR_LOG_DIR/backup-$STAMP.log" 2>&1 \
        || log "ПРЕДУПРЕЖДЕНИЕ: бэкап не удался ($RADAR_LOG_DIR/backup-$STAMP.log)"
fi

# ротация: прогоны (последние RADAR_KEEP_RUNS; имена хронологичны — старшие уходят),
# двойники (последний), потерявшие образы, кэш сборки старше 30 дней, логи старше 30 дней
shopt -s nullglob
runs=(data/run/run-*) twins=(data/run/.verify/run-*)
shopt -u nullglob
if (( ${#runs[@]} > RADAR_KEEP_RUNS )); then
    for r in "${runs[@]:0:$(( ${#runs[@]} - RADAR_KEEP_RUNS ))}"; do
        rm -rf -- "$r"; echo "удалён старый прогон $r"
    done
fi
if (( ${#twins[@]} > 1 )); then rm -rf -- "${twins[@]:0:$(( ${#twins[@]} - 1 ))}"; fi
docker image prune -f > /dev/null
docker builder prune -f --filter until=720h > /dev/null
find "$RADAR_LOG_DIR" -name '*.log' -mtime +30 -delete
STEP=0
log "опубликовано: $RUN_ID, релиз $(basename "$release_path"), образ ${image_id#sha256:}"
