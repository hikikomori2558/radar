"""Шим (ADR-0016/0017, MECHANISM_PLAN §W2): ЕДИНСТВЕННЫЙ загрузчик — в радаре.

В окружении радара все вызовы уходят в radar.mechanism.snapshot (stdlib-only,
понимает v1+v2 — молчаливая деградация на v2 исключена). Вне радара
(автономные тесты пакета) — вендорированная копия той же логики v1.
Паритет двух копий пинится тестом tests/mechanism/test_snapshot_loader.py.
"""

from __future__ import annotations

try:  # окружение радара: единый загрузчик (единственный источник правды)
    from radar.mechanism.snapshot import (
        SnapshotError,
        default_snapshot_path,
        load_snapshot,
    )

    _RADAR_LOADER = True
except ModuleNotFoundError as exc:  # автономный прогон пакета (без радара)
    if exc.name is not None and not exc.name.startswith(("radar", "oncocore_facts")):
        raise  # реальная ошибка импорта внутри радара — не маскируем
    from ._vendored_snapshot import (  # noqa: F401
        SnapshotError,
        default_snapshot_path,
        load_snapshot,
    )

    _RADAR_LOADER = False
