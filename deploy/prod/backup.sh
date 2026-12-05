#!/usr/bin/env bash
# Бэкап состояния RADAR — таймер radar-backup (ежедневно) и конец каждого цикла.
# Один архив /var/backups/radar/radar-<время UTC>.tar.zst: срезы, прогоны, цепь хэшей
# с логом кандидатов и манифестами, published.json, конфиг, секреты harvest,
# сайты nginx и fail2ban. Сырьё источников (data/external/raw) не входит — оно
# пересобирается. Хранятся 14 суточных и 8 воскресных копий. Восстановление — docs/PROD.md.
set -euo pipefail

CONF="${RADAR_CYCLE_CONF:-/etc/radar/cycle.env}"
[[ -f "$CONF" ]] || { echo "[backup] нет $CONF" >&2; exit 2; }
# shellcheck disable=SC1090
. "$CONF"
: "${RADAR_HOME:=/opt/radar}"
: "${RADAR_STATE_DIR:=/var/lib/radar}"
: "${RADAR_BACKUP_DIR:=/var/backups/radar}"

if [[ "${RADAR_IN_CYCLE:-0}" != 1 ]]; then    # цикл держит этот lock и в конце снимает свой бэкап
    exec 8>"$RADAR_STATE_DIR/cycle.lock"
    flock -n 8 || { echo "[backup] идёт цикл — пропуск"; exit 0; }
fi
install -d -m 0700 "$RADAR_BACKUP_DIR"
out="$RADAR_BACKUP_DIR/radar-$(date -u +%Y%m%dT%H%M%SZ).tar.zst"
home="${RADAR_HOME#/}" state="${RADAR_STATE_DIR#/}"      # в архиве пути от корня, без него
tar --zstd -cpf "$out.part" --ignore-failed-read -C / \
    --exclude="$home/data/run/.verify" --exclude='*/artifact-*.json' \
    "$home/data/snapshots" "$home/data/run" \
    "$state/artifacts" "$state/published.json" "$state/last-cycle.json" \
    etc/radar/cycle.env "$home/.env.harvest" \
    etc/nginx/sites-available/radar-demo etc/nginx/sites-available/radar-api etc/fail2ban/jail.local \
    2> >(grep -v 'Cannot stat: No such file' >&2)
chmod 0600 "$out.part" && mv -f "$out.part" "$out"
echo "[backup] $(basename "$out"), $(du -h "$out" | cut -f1)"

# ротация: последняя копия за каждый из последних 14 дней + последние 8 воскресных
python3 - "$RADAR_BACKUP_DIR" <<'PY'
import os, re, sys
from datetime import datetime, timezone
names = sorted((n for n in os.listdir(sys.argv[1]) if re.fullmatch(r"radar-\d{8}T\d{6}Z\.tar\.zst", n)), reverse=True)
days, sundays, keep = set(), set(), set()
for n in names:
    day = datetime.strptime(n[6:14], "%Y%m%d").replace(tzinfo=timezone.utc)
    if len(days) < 14 and day.date() not in days:
        days.add(day.date()); keep.add(n)
    if day.isoweekday() == 7 and len(sundays) < 8 and day.date() not in sundays:
        sundays.add(day.date()); keep.add(n)
for n in names:
    if n not in keep:
        os.remove(os.path.join(sys.argv[1], n)); print("удалён старый бэкап", n)
PY
