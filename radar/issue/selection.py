"""Отбор кандидатов (F2.7): конфиг issue_selection.yml — данные, не код."""

from __future__ import annotations

from pathlib import Path

import yaml

from radar.paths import config_dir


def load_selection(path: str | Path | None = None) -> dict[str, object]:
    """{min_candidates, max_candidates, dossier_count, weights}; нет файла → ошибка."""
    target = Path(path) if path else config_dir() / "issue_selection.yml"
    data = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
    for key in ("min_candidates", "max_candidates", "dossier_count", "weights"):
        if key not in data:
            raise ValueError(f"issue_selection: нет обязательного ключа {key}: {target}")
    return data
