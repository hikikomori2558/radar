#!/usr/bin/env bash
# Сценарий защиты (КС слайд 13, МП §16-Ф7): 3 шага одной командой, синтетика, без сети.
set -euo pipefail
cd "$(dirname "$0")/.."

echo "== Шаг 1: Запуск поиска (выпуск по паре снимков A→B) =="
uv run --no-sync python -m radar.cli run --from 2026-09-30 --to 2026-10-31

echo
echo "== Шаг 2: Досье (2 кандидата + расчёт по России) =="
uv run --no-sync python -m radar.cli dossier demo-1 --molecule ZX-1042
uv run --no-sync python -m radar.cli dossier demo-2 --molecule ZX-1041

echo
echo "== Шаг 3: Проверить пересчёт (цена/доля/год → вывод меняется обоснованно) =="
uv run --no-sync python -m radar.cli recalc price_per_pack=50000 prescribing_share=0.3
uv run --no-sync python -m radar.cli recalc price_per_pack=20000 prescribing_share=0.05

echo
echo "== Верификация цепи и статуса =="
uv run --no-sync python -m radar.cli verify-chain || true
uv run --no-sync python -m radar.cli status
echo "Сценарий защиты завершён."
