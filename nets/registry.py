"""Реестр моделей микросетей (МП §14).

Правила: модели ≤ 50M (энкодер) и ≤ 1M (MLP); веса только safetensors; сервисная
модель меняется ТОЛЬКО через гейт (П5); запись реестра атомарная, numpy-безопасная.
Ядро работает без nets/ (rule-only деградация, LOCKED-разрешение 1).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from contracts.enums import MetricStatus
from contracts.metrics import MetricRecord
from radar.provenance.atomic import atomic_write_json

MAX_ENCODER_PARAMS = 50_000_000
MAX_MLP_PARAMS = 1_000_000

REGISTRY_PATH = Path("models/registry.json")


@dataclass
class ModelRecord:
    name: str
    version: str
    kind: str  # encoder | mlp_scorer | value_net
    params: int
    weights_sha256: str
    weights_format: str  # safetensors (единственный допустимый; pickle запрещён)
    target_machine: str  # INT8-движок привязан к архитектуре (МЗ урок 3.3)
    metrics: list[MetricRecord]
    train_data_hash: str
    trained_at: str
    code_version: str
    # Волна 6 (МП §14:544): происхождение обучения — seed, версии библиотек,
    # max_length по p99 реальных текстов; PLUMBING_ONLY — прогон на синтетике
    # (инфраструктура без «настоящего» обучения): в сервис не выходит
    seed: int | None = None
    lib_versions: dict[str, str] = field(default_factory=dict)
    max_length_p99: int | None = None
    plumbing_only: bool = False
    # ADR-0019: замороженный внешний энкодер, поверх которого обучена голова
    base_encoder: dict[str, object] | None = None


def validate_record(rec: ModelRecord) -> None:
    limit = MAX_ENCODER_PARAMS if rec.kind == "encoder" else MAX_MLP_PARAMS
    if rec.params > limit:
        raise ValueError(f"{rec.name}: {rec.params} параметров > лимита {limit} (МП §14)")
    if rec.weights_format != "safetensors":
        raise ValueError("веса обязаны быть safetensors; загрузка pickle запрещена (МП §14)")
    if len(rec.weights_sha256) != 64:
        raise ValueError("weights_sha256 обязан быть hex64")
    for m in rec.metrics:
        if m.status is MetricStatus.AGREEMENT and m.gate_allowed:
            raise AssertionError("AGREEMENT не может проходить гейт (МЗ §27)")


def register_model(rec: ModelRecord, registry_path: Path = REGISTRY_PATH) -> None:
    validate_record(rec)
    registry: dict[str, list[dict[str, object]]] = {}
    if registry_path.exists():
        registry = json.loads(registry_path.read_text(encoding="utf-8"))
    registry.setdefault(rec.name, []).append(
        rec.__dict__ | {"metrics": [m.model_dump(mode="json") for m in rec.metrics]}
    )
    atomic_write_json(registry_path, registry)


def served_model(name: str, registry_path: Path = REGISTRY_PATH) -> ModelRecord | None:
    """Сервисная модель = последняя запись, прошедшая гейт П5; PLUMBING_ONLY не отдаётся."""
    if not registry_path.exists():
        return None
    registry = json.loads(registry_path.read_text(encoding="utf-8"))
    for entry in reversed(registry.get(name, [])):
        if entry.get("plumbing_only"):
            continue
        metrics = [MetricRecord.model_validate(m) for m in entry["metrics"]]
        if metrics and all(m.gate_allowed for m in metrics):
            rec = dict(entry)
            rec["metrics"] = metrics
            return ModelRecord(**rec)
    return None


def weights_hash(path: Path) -> str:
    """sha256 ФАЙЛА (байты), не hex-строки: контракт целостности весов."""
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()
