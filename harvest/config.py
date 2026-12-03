"""Конфиги harvest-слоя: YAML + подстановка ``${ENV}`` (секреты не храним в репо)."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, cast

import yaml

_ENV_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


class ConfigError(ValueError):
    """Конфиг отсутствует, битый или ссылается на незаданную переменную окружения."""


def expand_env(value: Any) -> Any:
    """Рекурсивная подстановка ``${VAR}``; отсутствующая переменная — явная ошибка."""
    if isinstance(value, str):

        def repl(match: re.Match[str]) -> str:
            name = match.group(1)
            if name not in os.environ:
                raise ConfigError(f"переменная окружения {name} не задана")
            return os.environ[name]

        return _ENV_RE.sub(repl, value)
    if isinstance(value, dict):
        return {key: expand_env(item) for key, item in value.items()}
    if isinstance(value, list):
        return [expand_env(item) for item in value]
    return value


def load_config(path: str | Path) -> dict[str, Any]:
    """Прочитать YAML-конфиг и подставить ``${ENV}``; ошибки — ConfigError."""
    config_path = Path(path)
    if not config_path.exists():
        raise ConfigError(f"конфиг не найден: {config_path}")
    try:
        data = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(f"{config_path}: битый YAML: {exc}") from exc
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ConfigError(f"{config_path}: ожидался объект, получено {type(data).__name__}")
    return cast(dict[str, Any], expand_env(data))
