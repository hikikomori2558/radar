# Боевой образ «Радар»: Debian testing + uv-Python 3.12, офлайн-пайплайн.
# Модель (e5-small) и ER-голова запекаются в образ: запуск без сети.
# syntax=docker/dockerfile:1.7
FROM debian:testing-slim AS base

ARG DEBIAN_FRONTEND=noninteractive
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_PYTHON_INSTALL_DIR=/opt/python \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1

RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates curl git libgomp1 \
    && rm -rf /var/lib/apt/lists/*

RUN curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/usr/local/bin sh \
    && uv python install 3.12

WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY radar/ radar/
COPY contracts/ contracts/
COPY eval/ eval/
COPY nets/ nets/
COPY scripts/ scripts/
COPY config/ config/
COPY verticals/ verticals/
COPY oncocore-facts/ oncocore-facts/
RUN uv venv --python 3.12 /app/.venv \
    && uv pip install --python /app/.venv/bin/python --torch-backend cpu -e ".[nets,enrich]"

# Данные боевого среза и модель — в образе (воспроизводимость без volume).
COPY models/ models/
COPY data/snapshots/ data/snapshots/
COPY data/reference-live/ data/reference-live/
COPY data/artifacts/oncocore-snapshot-v2.json data/artifacts/oncocore-snapshot-v2.json

# Кэш энкодера запекается из hf-cache/ (скачан на машине сборки).
# См. scripts/prepare_hf_cache.sh; рантайм работает строго офлайн.
ENV HF_HOME=/opt/hf \
    TOKENIZERS_PARALLELISM=false \
    HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1
COPY hf-cache/ /opt/hf/
RUN test -f /opt/hf/hub/models--intfloat--multilingual-e5-small/refs/main \
    || (echo "hf-cache отсутствует: выполните scripts/prepare_hf_cache.sh" >&2; exit 1)
RUN chmod -R a+rX /opt/hf

CMD ["uv", "run", "--no-sync", "radar", "run", \
     "--from", "2026-10-31", "--to", "2026-12-03", \
     "--reference", "data/reference-live", \
     "--models-registry", "models/registry.json", \
     "--out", "data/run/docker"]
