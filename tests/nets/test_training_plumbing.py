"""Волна 6 (issue #60): каркас обучения PLUMBING_ONLY + нейтральность nets (F10.4).

Реального обучения нет (нет эталонных пар — TODO_HUMAN); каркас обязан:
собирать тройки из фикстур, в PLUMBING-режиме НЕ публиковать метрики и не
регистрировать модель, а наличие кандидата в реестре (не прошедшего гейт)
НЕ менять артефакты пайплайна ни на байт.
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from contracts.enums import MetricStatus
from contracts.metrics import MetricRecord
from nets.registry import ModelRecord, served_model
from radar.ingest.fixtures import SNAPSHOT_A, SNAPSHOT_B, snapshot_a, snapshot_b
from radar.ingest.loader import write_snapshot
from radar.pipeline import run_pipeline

FIXTURES = "data/fixtures/reference"


def _snapshots(tmp_path: Path) -> Path:
    root = tmp_path / "snaps"
    write_snapshot(root / SNAPSHOT_A, *snapshot_a())
    write_snapshot(root / SNAPSHOT_B, *snapshot_b())
    return root


def _triplets(snaps: Path) -> list:
    from nets.triplets import build_triplets, load_pair

    a, b = load_pair(snaps / SNAPSHOT_A, snaps / SNAPSHOT_B)
    return build_triplets(a, b)


def _emit(tmp_path: Path) -> tuple[Path, Path]:
    """Снимки фикс + артефакт PLUMBING-прогона скрипта обучения (subprocess, как CLI)."""
    snaps = _snapshots(tmp_path)
    result = subprocess.run(
        [
            sys.executable,
            "scripts/train_encoder.py",
            "--from",
            str(snaps / SNAPSHOT_A),
            "--to",
            str(snaps / SNAPSHOT_B),
        ],
        cwd=Path.cwd(),
        capture_output=True,
        text=True,
        check=True,
    )
    artifacts = sorted(Path("data/artifacts").glob("train-*.json"))
    assert artifacts, result.stderr
    return snaps, artifacts[-1]


@pytest.fixture()
def no_litter() -> None:
    yield
    for f in Path("data/artifacts").glob("train-*.json"):
        f.unlink()


def _metric(n: int, value: float) -> MetricRecord:
    return MetricRecord(
        metric_id="er-precision",
        name="er-precision",
        status=MetricStatus.EXPLORATORY,
        value=value,
        n=n,
        measured_at=datetime(2026, 11, 29, tzinfo=UTC).date(),
        phase="Ф6",
    )


def test_triplets_from_fixtures(tmp_path: Path) -> None:
    """Сборщик троек: must-link по вторичному ID (T1b+T1a, T9b+T9a), негатив — другое исследование."""
    triplets = _triplets(_snapshots(tmp_path))
    assert {t.anchor_id for t in triplets} == {"T1b", "T9b"}
    for t in triplets:
        assert t.positive_id.replace("b", "a") == t.positive_id or t.positive_id.endswith("a")
        assert t.anchor_text and t.positive_text and t.negative_text
        assert t.anchor_id != t.negative_id


def test_train_plumbing_only_artifact(tmp_path: Path, no_litter: None) -> None:
    """PLUMBING_ONLY: артефакт честный — метрик НЕТ, реестр не меняется, «обучена» не пишется."""
    registry = Path("models/registry.json")
    before = registry.read_bytes() if registry.exists() else None
    _snaps, artifact = _emit(tmp_path)
    payload = json.loads(artifact.read_text(encoding="utf-8"))
    assert payload["plumbing_only"] is True and payload["mode"] == "PLUMBING_ONLY"
    assert payload["triplets_n"] >= 1  # сборщик работает на фикстурах
    assert "train_final_loss" not in payload  # НИКАКИХ метрик
    assert "обучена" not in json.dumps(payload, ensure_ascii=False)  # и слова
    after = registry.read_bytes() if registry.exists() else None
    assert after == before  # plumbing-скрипт не регистрирует модель (даже если реестр уже в git)


def test_served_skips_plumbing_record(tmp_path: Path) -> None:
    """served_model не отдаёт PLUMBING_ONLY-записи (каркас Волны 6)."""
    metric = _metric(20, 0.7)
    rec = ModelRecord(
        name="er-encoder",
        version="cand-1",
        kind="encoder",
        params=17_000_000,
        weights_sha256="a" * 64,
        weights_format="safetensors",
        target_machine="arm64",
        metrics=[metric],  # EXPLORATORY — гейт не пройдёт и так
        train_data_hash="b" * 64,
        trained_at=datetime(2026, 11, 29, tzinfo=UTC).isoformat(),
        code_version="v2",
        plumbing_only=True,
    )
    from nets.registry import register_model

    register_model(rec, registry_path=tmp_path / "registry.json")
    assert served_model("er-encoder", registry_path=tmp_path / "registry.json") is None


def test_f104_registry_does_not_change_pipeline(tmp_path: Path) -> None:
    """F10.4: кандидат в реестре (НЕ прошедший гейт) — артефакты прогона байт-идентичны."""
    snaps = _snapshots(tmp_path)
    registry = tmp_path / "registry.json"
    base = run_pipeline(
        snaps / SNAPSHOT_A,
        snaps / SNAPSHOT_B,
        reference_dir=FIXTURES,
        out_dir=tmp_path / "base",
        run_id="f104-base",
        models_registry=registry,
    )
    # реестр с кандидатом: EXPLORATORY-метрика гейт не пройдёт → ER остаётся rule-only
    from nets.registry import register_model

    metric = _metric(20, 0.99)
    register_model(
        ModelRecord(
            name="er-encoder",
            version="cand-plumbing",
            kind="encoder",
            params=17_000_000,
            weights_sha256="c" * 64,
            weights_format="safetensors",
            target_machine="arm64",
            metrics=[metric],
            train_data_hash="d" * 64,
            trained_at=datetime(2026, 11, 29, tzinfo=UTC).isoformat(),
            code_version="v2",
            plumbing_only=True,
        ),
        registry_path=tmp_path / "registry.json",
    )
    with_registry = run_pipeline(
        snaps / SNAPSHOT_A,
        snaps / SNAPSHOT_B,
        reference_dir=FIXTURES,
        out_dir=tmp_path / "reg",
        run_id="f104-reg",
        models_registry=registry,
    )
    assert base.artifacts == with_registry.artifacts  # ни один шаг не изменился
    assert with_registry.model_status["status"] == "rule_only"
    assert served_model("er-encoder", registry_path=registry) is None
