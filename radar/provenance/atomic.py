"""Атомарная запись и numpy-безопасный JSON (МЗ урок 3.1, МП П11).

Всё, что пишем на диск (chain, run manifest, models/registry.json), идёт через
atomic_write_text: tmp в том же каталоге → flush → fsync → rename. /tmp запрещён.
"""

from __future__ import annotations

import importlib
import importlib.util
import json
import os
import tempfile
import types
from decimal import Decimal
from pathlib import Path
from typing import Any, cast

# D-06: numpy опционален; importlib+Any-cast одинаково чист под strict
# и когда numpy установлен, и когда его нет (CI).
_numpy_module: types.ModuleType | None = (
    importlib.import_module("numpy") if importlib.util.find_spec("numpy") is not None else None
)


def _numpy_safe(obj: Any) -> Any:
    """Конвертация numpy-скаляров и спецтипов в нативные (default=float урок)."""
    if _numpy_module is not None:
        numpy = cast(Any, _numpy_module)
        if isinstance(obj, numpy.integer):
            return int(obj)
        if isinstance(obj, numpy.floating):
            return float(obj)
        if isinstance(obj, numpy.bool_):
            return bool(obj)
        if isinstance(obj, _numpy_module.ndarray):
            return obj.tolist()
    if hasattr(obj, "isoformat"):
        return obj.isoformat()
    if isinstance(obj, Decimal):
        return str(obj)  # Decimal только строкой — точность не теряется (П9)
    raise TypeError(f"not JSON-serializable: {type(obj)!r}")


def dumps_json(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, sort_keys=True, default=_numpy_safe)


def atomic_write_text(path: str | Path, content: str) -> None:
    """tmp → fsync → rename, в каталоге ЦЕЛИ (не /tmp, П11)."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=target.parent, prefix=".tmp-", suffix=".write")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, target)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)


def atomic_write_json(path: str | Path, data: Any) -> None:
    atomic_write_text(path, dumps_json(data) + "\n")
