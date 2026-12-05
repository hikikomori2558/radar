# Harvest-контейнер: Camoufox (Firefox anti-detect) + OCR капч + PDF-парсер.
# Сеть нужна ТОЛЬКО этому контейнеру; пайплайн (Dockerfile) работает офлайн.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends \
        libgtk-3-0 libdbus-glib-1-2 libxt6 libasound2 libx11-xcb1 \
        libxrandr2 libgbm1 libpango-1.0-0 libcairo2 fonts-liberation \
        ca-certificates curl \
    && rm -rf /var/lib/apt/lists/*

RUN useradd --create-home --uid 10001 harvester
WORKDIR /app

COPY pyproject.toml uv.lock ./
COPY harvest ./harvest
COPY radar ./radar
COPY contracts ./contracts
COPY config ./config
COPY scripts ./scripts

RUN python -m pip install --no-cache-dir --upgrade pip \
    && python -m pip install --no-cache-dir "camoufox[geoip]>=0.4" "ddddocr>=1.5" "pdfplumber>=0.11" "httpx>=0.27" "pydantic>=2.9" "pyyaml>=6.0"

# Загрузку делаем от root: модель генератора отпечатков (fpgen) camoufox кладёт в
# site-packages, писать туда может только владелец. При запуске он лишь сверяет её
# по sha256 и дате — записи не требуется. Сборку браузера (2,5 ГБ) держим в образе и
# запускаем явным путём: контейнер работает только на чтение (см. entrypoint.sh).
RUN python -m camoufox fetch \
    && mv /root/.cache/camoufox /opt/camoufox \
    && chmod -R a+rX /opt/camoufox \
    && rm -rf /root/.cache

# /opt/camoufox/current — сборка без версии в пути: CAMOUFOX_EXECUTABLE_PATH в entrypoint
RUN ln -s "/opt/camoufox/browsers/official/$(ls /opt/camoufox/browsers/official | head -1)" \
        /opt/camoufox/current

COPY docker/harvest/entrypoint.sh /usr/local/bin/radar-harvest-entrypoint
RUN chmod 0755 /usr/local/bin/radar-harvest-entrypoint

# Контейнер запускается от непривилегированного пользователя с read_only и tmpfs /tmp
# (docker-compose.yml); HOME задают entrypoint — в tmpfs. Проверка образа:
# `docker compose --profile harvest run --rm harvest --check` (реальный запуск браузера).
USER harvester
ENTRYPOINT ["radar-harvest-entrypoint"]
CMD ["--check"]
