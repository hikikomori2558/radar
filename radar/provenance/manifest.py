"""Run manifest — полный «рецепт» воспроизведения прогона (МП §11, КС слайд 15).

Фиксирует: git sha, config_hash, snapshot_ids, хэши входных артефактов и ТРЁХ
документов-источников, время по шагам, стоимость запуска, число ручных правок
(из цепи: type=manual_review).
"""

from __future__ import annotations

import hashlib
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from contracts.enums import ChainRecordType

from radar.provenance.atomic import atomic_write_json
from radar.provenance.chain import HashChain, canonical_json, sha256_hex

DOC_PATHS = {
    "master_prompt": "RADAR_SWARM_MASTER_PROMPT.md",
    "manual": "manual.md",  # вне git; хэш для сверки версий
    "case_pdf": "Кейс_Изварино_Фарма_Радар_перспективных_лекарственных_молекул.pdf",
}


@dataclass
class RunManifest:
    run_id: str
    started_at: str
    git_sha: str
    config_hash: str
    snapshot_ids: list[str]
    step_timings: dict[str, float] = field(default_factory=dict)
    doc_hashes: dict[str, str] = field(default_factory=dict)
    input_hashes: dict[str, str] = field(default_factory=dict)
    output_hashes: dict[str, str] = field(default_factory=dict)
    cost_cents: int | None = None  # стоимость запуска в копейках; None = не измерялось
    manual_edits: int = 0  # из цепи: count(type=manual_review)
    extra: dict[str, str] = field(default_factory=dict)


def git_sha(repo_root: Path | None = None) -> str:
    try:
        out = subprocess.run(
            ["/usr/bin/git", "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
            cwd=repo_root,
        )
        return out.stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return "unknown"


def file_sha256(path: Path) -> str | None:
    """sha256 файла по БАЙТАМ (PDF-кейс — бинарный, читать как текст нельзя)."""
    if not path.exists():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def document_hashes(repo_root: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for key, rel in DOC_PATHS.items():
        h = file_sha256(repo_root / rel)
        if h is not None:
            out[key] = h
    return out


def count_manual_edits(chain: HashChain) -> int:
    return sum(1 for rec in chain._load() if rec.get("type") == ChainRecordType.MANUAL_REVIEW.value)


class RunRecorder:
    """Контекстный менеджер прогона: собирает манифест и пишет его в data/artifacts/."""

    def __init__(self, config_hash: str, snapshot_ids: list[str], repo_root: Path | None = None) -> None:
        self.repo_root = repo_root or Path(".")
        self.config_hash = config_hash
        self.snapshot_ids = snapshot_ids
        self._t0 = time.monotonic()
        self.step_timings: dict[str, float] = {}
        self.input_hashes: dict[str, str] = {}
        self.output_hashes: dict[str, str] = {}
        self.cost_cents: int | None = None

    def record_step(self, step_name: str, fn: Callable[[], object]) -> object:
        t = time.monotonic()
        result = fn()
        self.step_timings[step_name] = round(time.monotonic() - t, 6)
        return result

    def add_input(self, name: str, content: str) -> None:
        self.input_hashes[name] = sha256_hex(content)

    def add_output(self, name: str, content: str) -> str:
        h = sha256_hex(content)
        self.output_hashes[name] = h
        return h

    def finish(self, chain: HashChain | None = None, run_id: str | None = None) -> RunManifest:
        manifest = RunManifest(
            run_id=run_id or f"run-{int(self._t0)}",
            started_at=date.today().isoformat(),
            git_sha=git_sha(self.repo_root),
            config_hash=self.config_hash,
            snapshot_ids=self.snapshot_ids,
            step_timings=self.step_timings,
            doc_hashes=document_hashes(self.repo_root),
            input_hashes=self.input_hashes,
            output_hashes=self.output_hashes,
            cost_cents=self.cost_cents,
            manual_edits=count_manual_edits(chain) if chain else 0,
        )
        out_path = Path("data/artifacts") / f"{manifest.run_id}.manifest.json"
        atomic_write_json(out_path, manifest.__dict__)
        return manifest


def config_hash_for(configs: dict[str, str]) -> str:
    """Хэш набора конфигов: имя → содержимое."""
    payload = canonical_json(configs)
    return sha256_hex(payload)
