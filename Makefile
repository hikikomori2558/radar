.PHONY: install sync lint fmt typecheck test verify verify-fast export-schemas chain-verify run demo demo-empty package clean docker-build docker-prod

PY ?= uv run

install:        ## поставить uv-окружение и pre-commit-хуки репозитория
	uv sync --all-groups --extra enrich
	uv run --no-sync python -m ruff --version >/dev/null

sync:           ## синхронизировать окружение с lock-файлом
	uv sync --frozen --all-groups --extra enrich

lint:
	uv run --no-sync python -m ruff check radar contracts eval nets harvest tests scripts
	uv run --no-sync python -m ruff format --check radar contracts eval nets harvest tests scripts

fmt:
	uv run --no-sync python -m ruff format radar contracts eval nets harvest tests scripts
	uv run --no-sync python -m ruff check --fix radar contracts eval nets harvest tests scripts

typecheck:
	uv run --no-sync python -m mypy contracts radar/ingest radar/normalize radar/resolve radar/cohort radar/evidence radar/calc radar/decide radar/issue radar/orchestrator radar/provenance radar/plugins radar/api harvest

test:
	uv run --no-sync python -m pytest

verify: lint typecheck test   ## полный гейт: ruff + mypy + pytest (DoD МП §19)

verify-fast: lint test         ## быстрый прогон без mypy

export-schemas:
	uv run --no-sync python scripts/export_jsonschema.py

chain-verify:
	uv run --no-sync python -m radar.provenance.verify

run:            ## прогон пайплайна на снимках A→B (синтетика)
	uv run --no-sync python -m radar.cli run --from 2026-09-30 --to 2026-10-31

demo: run       ## сценарий защиты (3 шага, МП §13)
	bash scripts/demo.sh

demo-empty:     ## сборка и smoke контейнера без данных
	docker compose --profile pipeline build

docker-build:   ## боевой образ: Debian testing + CPU-torch + модель/срезы
	docker compose --profile pipeline build

docker-prod:    ## боевой C-прогон в контейнере без сети (результат в data/run)
	docker compose --profile pipeline run --rm pipeline

package:        ## пакет передачи заказчику (КС слайд 14)
	uv run --no-sync python scripts/make_package.py

clean:
	rm -rf .pytest_cache .ruff_cache .mypy_cache dist
	find . -name "__pycache__" -type d -prune -exec rm -rf {} +
