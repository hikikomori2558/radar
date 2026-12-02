# ADR-0016: Граница MBE (Mechanism & Biomarker Engine)

Статус: принято · Дата: 2026-11-29 · Владелец: ARCHITECT · Основание: Волна W2 (MECHANISM_PLAN §3), issue #121

## Контекст

OncoCore Workbench — сетевой сервис (cBioPortal/UniProt/AlphaFold/CIViC).
LOCKED_DECISIONS запрещают сеть в ядре и тестах (LD-1/LD-3/LD-10). Ядро
радара обязано читать ТОЛЬКО файлы; тяжёлые зависимости oncocore (httpx,
fastapi) не должны тянуться в радар.

## Решение

1. **MBE живёт в `radar/mechanism/`** и читает ТОЛЬКО файлы:
   `oncocore-snapshot-v1/v2.json`, `molecules.csv`, справочники reference/.
   Импорт `oncocore.backend` из radar/mechanism — ЗАПРЕЩЁН (guard-тест
   `tests/mechanism/test_snapshot_loader.py::test_no_oncocore_backend_import`).
2. **radar/mechanism/snapshot.py — stdlib-only** (json/os/re/datetime/
   pathlib/hashlib/types): модуль используется и радаром, и плагином
   oncocore-facts (dependencies=[]), включая автономный тестовый режим
   последнего на стаб-контрактах — ни pydantic, ни yaml, ни contracts.
3. **Эмиттеры** (`oncocore/scripts/*`, будущий `scripts/build_molecules.py`)
   — единственное место, где сеть допустима; их выход — версионированные
   файлы с хэшами, регистрируются в `docs/DATA_LICENSES.md` (D-16).

## Последствия

- Ядро остаётся офлайн-детерминированным (П9); сетевые обновления знаний —
  пересборкой снапшота (семантика C7).
- Плагин и шаг mechanism читают один файл одним загрузчиком (ADR-0017).
- Приёмка: `tests/mechanism/test_snapshot_loader.py::test_no_oncocore_backend_import`.
