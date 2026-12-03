"""Реестр моделей микросетей (МП §14).

Правила: модели ≤ 50M (энкодер) и ≤ 1M (MLP); веса только safetensors; сервисная
модель меняется ТОЛЬКО через гейт (П5); запись реестра атомарная, numpy-безопасная.
Ядро работает без nets/ (rule-only деградация, LOCKED-разрешение 1).

B4: у записи есть путь к весам (проверяется по sha256 файла), вердикт гейта и
порог скоринга; в сервис выходит только запись с `gate_verdict=pass` и
EVIDENCE-метриками ≥150. `models_digest` считает только сервисные записи —
добавление plumbing-кандидата не инвалидирует кэш (F10.4).
"""

from __future__ import annotations

import hashlib
import json
import string
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from contracts.enums import GateVerdict, MetricStatus
from contracts.metrics import MetricRecord
from radar.paths import project_root
from radar.provenance.atomic import atomic_write_json

if TYPE_CHECKING:
    from nets.gate import GateResult

MAX_ENCODER_PARAMS = 50_000_000
MAX_MLP_PARAMS = 1_000_000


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
    # B4: артефакт и условия сервинга (путь относительно корня проекта)
    weights_path: str | None = None
    score_threshold: float | None = None
    gate_id: str | None = None
    gate_verdict: str | None = None
    head_arch: dict[str, object] | None = None


def default_registry_path() -> Path:
    """Реестр в корне проекта (RADAR_HOME-aware), не относительно cwd."""
    return project_root() / "models" / "registry.json"


def weights_path_of(rec: ModelRecord) -> Path | None:
    if not rec.weights_path:
        return None
    path = Path(rec.weights_path)
    return path if path.is_absolute() else project_root() / path


def _is_hex64(value: str) -> bool:
    return len(value) == 64 and all(char in string.hexdigits for char in value)


def validate_record(rec: ModelRecord) -> None:
    limit = MAX_ENCODER_PARAMS if rec.kind == "encoder" else MAX_MLP_PARAMS
    if rec.params <= 0:
        raise ValueError(f"{rec.name}: params обязаны быть > 0")
    if rec.params > limit:
        raise ValueError(f"{rec.name}: {rec.params} параметров > лимита {limit} (МП §14)")
    if rec.weights_format != "safetensors":
        raise ValueError("веса обязаны быть safetensors; загрузка pickle запрещена (МП §14)")
    if not _is_hex64(rec.weights_sha256):
        raise ValueError("weights_sha256 обязан быть hex64")
    if rec.score_threshold is not None and not 0.0 <= rec.score_threshold <= 1.0:
        raise ValueError("score_threshold обязан быть в [0, 1]")
    if rec.gate_verdict is not None:
        try:
            GateVerdict(rec.gate_verdict)
        except ValueError as exc:
            raise ValueError(f"неизвестный gate_verdict: {rec.gate_verdict}") from exc
    path = weights_path_of(rec)
    if path is not None:
        if not path.exists():
            raise ValueError(f"файл весов не найден: {path}")
        if weights_hash(path) != rec.weights_sha256:
            raise ValueError("weights_sha256 не совпадает с байтами файла весов")
    for m in rec.metrics:
        if m.status is MetricStatus.AGREEMENT and m.gate_allowed:
            raise AssertionError("AGREEMENT не может проходить гейт (МЗ §27)")


def _load(registry_path: Path | None) -> dict[str, list[dict[str, object]]]:
    target = registry_path or default_registry_path()
    if not target.exists():
        return {}
    return cast(dict[str, list[dict[str, object]]], json.loads(target.read_text(encoding="utf-8")))


def _entry_served(entry: dict[str, object]) -> bool:
    """Сервисность записи: явный PASS гейта, не plumbing, EVIDENCE n≥150."""
    if entry.get("plumbing_only") or entry.get("gate_verdict") != GateVerdict.PASS.value:
        return False
    raw_metrics = cast(list[object], entry.get("metrics") or [])
    metrics = [MetricRecord.model_validate(m) for m in raw_metrics]
    return bool(metrics) and all(metric.gate_allowed for metric in metrics)


def register_model(rec: ModelRecord, registry_path: Path | None = None) -> None:
    """Добавить запись; повторная регистрация той же версии — ошибка (не дубль)."""
    validate_record(rec)
    target = registry_path or default_registry_path()
    registry = _load(target)
    entries = registry.setdefault(rec.name, [])
    if any(entry.get("version") == rec.version for entry in entries):
        raise ValueError(f"{rec.name}/{rec.version}: версия уже зарегистрирована")
    entries.append(rec.__dict__ | {"metrics": [m.model_dump(mode="json") for m in rec.metrics]})
    atomic_write_json(target, registry)


def served_model(name: str, registry_path: Path | None = None) -> ModelRecord | None:
    """Сервисная модель = запись с PASS гейта; PLUMBING_ONLY не отдаётся."""
    target = registry_path or default_registry_path()
    if not target.exists():
        return None
    registry = cast(dict[str, list[dict[str, object]]], json.loads(target.read_text(encoding="utf-8")))
    for entry in reversed(registry.get(name, [])):
        if not _entry_served(entry):
            continue
        record = dict(entry)
        record["metrics"] = [MetricRecord.model_validate(m) for m in cast(list[object], entry["metrics"])]
        return ModelRecord(**cast(Any, record))
    return None


def promote_model(
    name: str,
    version: str,
    gate: GateResult,
    *,
    registry_path: Path | None = None,
    score_threshold: float | None = None,
    weights_path: str | None = None,
    head_arch: dict[str, object] | None = None,
) -> ModelRecord:
    """Перевести кандидата в сервис; только после GateVerdict.PASS (П5)."""
    if gate.verdict is not GateVerdict.PASS:
        raise ValueError(f"promote_model только при PASS, получено {gate.verdict.value}")
    target = registry_path or default_registry_path()
    registry = _load(target)
    entries = registry.get(name, [])
    entry = next((item for item in entries if item.get("version") == version), None)
    if entry is None:
        raise ValueError(f"{name}/{version}: запись не найдена в реестре")
    # новая served-версия вытесняет прежнюю: история остаётся, но не в digest/serve
    for other in entries:
        if other is not entry and other.get("gate_verdict") == GateVerdict.PASS.value:
            other["plumbing_only"] = True
    entry["plumbing_only"] = False
    entry["gate_id"] = gate.gate_id
    entry["gate_verdict"] = gate.verdict.value
    entry["metrics"] = [m.model_dump(mode="json") for m in gate.metrics]
    if score_threshold is not None:
        entry["score_threshold"] = score_threshold
    if weights_path is not None:
        entry["weights_path"] = weights_path
    if head_arch is not None:
        entry["head_arch"] = head_arch
    atomic_write_json(target, registry)
    record = dict(entry)
    record["metrics"] = [MetricRecord.model_validate(m) for m in cast(list[object], entry["metrics"])]
    promoted = ModelRecord(**cast(Any, record))
    validate_record(promoted)
    return promoted


def models_digest(registry_path: Path | None = None) -> str:
    """Digest сервисных моделей (не plumbing): версия + байты весов."""
    registry = _load(registry_path)
    served: list[dict[str, object]] = []
    for name in sorted(registry):
        for entry in registry[name]:
            if not _entry_served(entry):
                continue
            digest = str(entry.get("weights_sha256") or "")
            raw_path = str(entry.get("weights_path") or "")
            path = Path(raw_path)
            if raw_path and not path.is_absolute():
                path = project_root() / path
            if raw_path and path.exists():
                digest = weights_hash(path)
            served.append(
                {
                    "name": name,
                    "version": entry.get("version"),
                    "weights_sha256": digest,
                    "score_threshold": entry.get("score_threshold"),
                    "gate_id": entry.get("gate_id"),
                }
            )
    payload = json.dumps(served, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def weights_hash(path: Path) -> str:
    """sha256 ФАЙЛА (байты), не hex-строки: контракт целостности весов."""
    return hashlib.sha256(path.read_bytes()).hexdigest()
