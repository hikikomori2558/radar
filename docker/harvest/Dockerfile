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

USER harvester
ENV HOME=/home/harvester
# Сборку браузера качаем под тем пользователем, под которым работаем: camoufox ищет её
# в своём кэше текущего пользователя (platformdirs user_cache_dir), а не в /opt.
RUN python -m camoufox fetch
ENTRYPOINT ["python", "-m", "harvest"]
CMD ["--check"]
