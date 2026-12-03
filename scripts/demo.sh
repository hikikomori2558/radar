#!/usr/bin/env bash
# Сценарий защиты (КС слайд 13, МП §16-Ф7): 3 шага одной командой, синтетика, без сети.
# W0-d (D-07): команды актуальны CLI; валидируется тестом test_demo_script_invocations_are_valid.
set -euo pipefail
cd "$(dirname "$0")/.."

echo "== Шаг 0: фикстуры (синтетика) =="
uv run --no-sync python -m radar.cli fixtures

echo
echo "== Шаг 1: Запуск поиска (выпуск по паре снимков A→B) =="
uv run --no-sync python -m radar.cli demo

echo
echo "== Шаг 2: Досье первого кандидата (из артефакта прогона demo) =="
DOSSIER_PKS="$(uv run --no-sync python -c "
import json
from pathlib import Path
dossiers = json.loads(Path('data/run/demo/steps/dossier.json').read_text())['dossiers']
print(' '.join(sorted(dossiers)[:2]))
")"
for DOSSIER_PK in $DOSSIER_PKS; do
  uv run --no-sync python -m radar.cli dossier "$DOSSIER_PK" --run demo
done

echo
echo "== Шаг 3: Проверить пересчёт (цена → вывод меняется обоснованно) =="
uv run --no-sync python -m radar.cli recalc --run demo price_per_pack=50000

echo
echo "== Верификация цепи и статуса =="
uv run --no-sync python -m radar.cli verify-chain || true
uv run --no-sync python -m radar.cli status
echo "Сценарий защиты завершён."
