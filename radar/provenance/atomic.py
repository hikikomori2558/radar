"""Атомарная запись и numpy-безопасный JSON (МЗ урок 3.1, МП П11).

Всё, что пишем на диск (chain, run manifest, models/registry.json), идёт через
atomic_write_text: tmp в том же каталоге → flush → fsync → rename. /tmp запрещён.
"""

from __future__ import annotations

import json
import os
import tempfile
import types
from decimal import Decimal
from pathlib import Path
from typing import Any

try:
    import numpy as np
except ImportError:  # pragma: no cover — numpy опционален
    np = None

# D-06: numpy — МОДУЛЬ или None; аннотация держит mypy (assignment к модулю
# запрещён под strict при установленных типизированных numpy-стабах)
_numpy_module: types.ModuleType | None = np


def _numpy_safe(obj: Any) -> Any:
    """Конвертация numpy-скаляров и спецтипов в нативные (default=float урок)."""
    if _numpy_module is not None:
        if isinstance(obj, _numpy_module.integer):
            return int(obj)
        if isinstance(obj, _numpy_module.floating):
            return float(obj)
        if isinstance(obj, _numpy_module.bool_):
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
