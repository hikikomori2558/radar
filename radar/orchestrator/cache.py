"""Кэш шагов по хэшу входов (МП §10.1): content-addressed артефакты, append-only.

Ключ кэша: sha256(step_name + code_version + config_hash + sorted(input_hashes)).
Совпадение ключа → шаг не выполняется, берётся артефакт. Промежуточные данные —
в data/artifacts (не /tmp, П11); запись атомарная.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from radar.paths import data_dir
from radar.provenance.atomic import atomic_write_text
from radar.provenance.chain import sha256_hex


def artifacts_dir() -> Path:
    """data/artifacts от корня проекта (FIX F0.3: без зависимости от cwd)."""
    return data_dir() / "artifacts"


@dataclass(frozen=True)
class ArtifactRef:
    step_name: str
    hash: str  # sha256 содержимого (lowercase hex64)


def cache_key(step_name: str, code_version: str, config_hash: str, input_hashes: dict[str, str]) -> str:
    """Детерминированный ключ кэша шага (МП §10.1)."""
    payload = json.dumps(
        {"step": step_name, "code": code_version, "config": config_hash, "inputs": dict(sorted(input_hashes.items()))},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return sha256_hex(payload)


def artifact_path(key: str, root: Path | None = None) -> Path:
    return (root or artifacts_dir()) / f"artifact-{key}.json"


def store_artifact(key: str, content: str, step_name: str, *, root: Path | None = None) -> ArtifactRef:
    """Content-addressed запись: путь = ключ кэша, внутри — содержимое + хэш + шаг."""
    path = artifact_path(key, root)
    payload = json.dumps(
        {"cache_key": key, "step": step_name, "content_sha256": sha256_hex(content), "content": content},
        ensure_ascii=False,
    )
    atomic_write_text(path, payload)
    return ArtifactRef(step_name=step_name, hash=sha256_hex(content))


def load_artifact(key: str, *, root: Path | None = None) -> tuple[str, str] | None:
    """Чтение артефакта: (content, content_sha256). None = промах или повреждён."""
    path = artifact_path(key, root)
    if not path.exists():
        return None
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    content = doc.get("content")
    if not isinstance(content, str) or doc.get("content_sha256") != sha256_hex(content):
        return None  # повреждён → пересчитать
    return content, str(doc.get("content_sha256"))


def input_hashes_of(snapshots: list[str], assumptions_hash: str) -> dict[str, str]:
    """Хэши входов шага: снимки + хэш набора допущений."""
    return {f"snapshot:{s}": sha256_hex(s) for s in sorted(snapshots)} | {"assumptions": assumptions_hash}
