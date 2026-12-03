#!/usr/bin/env bash
# Скачать e5-small в HF-кэш машины сборки и положить в hf-cache/ для Docker.
# Нужен только при первой сборке/обновлении модели; в git кэш не попадает.
set -euo pipefail
cd "$(dirname "$0")/.."
uv run --extra nets python - <<'PY'
from sentence_transformers import SentenceTransformer
SentenceTransformer("intfloat/multilingual-e5-small")
PY
mkdir -p hf-cache/hub
cp -RL "${HF_HOME:-$HOME/.cache/huggingface}/hub/models--intfloat--multilingual-e5-small" hf-cache/hub/
