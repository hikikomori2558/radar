"""Единые пути проекта (FIX F0.3): ROOT от расположения пакета или env RADAR_HOME.

Все data/…, config/…, verticals/… строятся отсюда. Модули не используют
относительные пути и не зависят от cwd.
"""

from __future__ import annotations

import os
from pathlib import Path

_ENV_ROOT = "RADAR_HOME"


def project_root() -> Path:
    """Корень репозитория: env RADAR_HOME, иначе — родитель пакета radar/.

    Пакет лежит в <root>/radar/, поэтому ROOT = parents[1] от этого файла.
    Для установленного пакета (site-packages) — только env RADAR_HOME.
    """
    env = os.environ.get(_ENV_ROOT)
    if env:
        root = Path(env).resolve()
        if (root / "radar").is_dir() or (root / "pyproject.toml").exists():
            return root
        raise RuntimeError(f"{_ENV_ROOT} указывает не на корень проекта: {root}")
    pkg_root = Path(__file__).resolve().parents[1]
    if (pkg_root / "pyproject.toml").exists():
        return pkg_root
    raise RuntimeError(f"не найден корень проекта от {pkg_root}; задайте env {_ENV_ROOT}")


def source_root() -> Path:
    """Корень ИСХОДНИКОВ (пакета): конфиги/вертикали — часть кода, не состояния.

    RADAR_HOME изолирует СОСТОЯНИЕ (data/run, кэш, цепь), но не конфиги.
    """
    return Path(__file__).resolve().parents[1]


def data_dir() -> Path:
    return project_root() / "data"


def config_dir() -> Path:
    return source_root() / "config"


def run_dir(run_id: str) -> Path:
    """Каталог прогона (FIX F0.4): data/run/<run_id>/, не /tmp (П11)."""
    d = data_dir() / "run" / run_id
    d.mkdir(parents=True, exist_ok=True)
    return d
