# Сборка ядра «Радар». Кэш по хэшу входов и артефакты — volume, /tmp не используется (П11).
FROM python:3.12-slim AS base
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY radar/ radar/
COPY contracts/ contracts/
COPY eval/ eval/
COPY scripts/ scripts/
COPY tests/ tests/
COPY Makefile .
RUN pip install --no-cache-dir uv && uv sync --frozen --all-groups

FROM base AS verify
CMD ["uv", "run", "--no-sync", "python", "-m", "pytest"]

FROM base AS api
EXPOSE 8080
CMD ["uv", "run", "--no-sync", "python", "-m", "uvicorn", "radar.api.main:app", "--host", "0.0.0.0", "--port", "8080"]
