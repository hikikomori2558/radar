"""Общие фикстуры тестов."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from contracts.base import Field, FieldStatus, Provenance

REPO_ROOT = Path(__file__).resolve().parent.parent


def make_provenance(
    record_locator: str = "NCT00000001",
    ingest: date = date(2026, 9, 30),
    event: date | None = date(2026, 9, 1),
    publication: date | None = date(2026, 9, 15),
) -> Provenance:
    return Provenance(
        source_id="ctgov",
        record_locator=record_locator,
        event_date=event,
        publication_date=publication,
        ingest_date=ingest,
        raw_sha256="a" * 64,
        snapshot_id="2026-09-30",
    )


@pytest.fixture(autouse=True)
def isolated_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Состояние прогонов изолировано: RADAR_HOME → tmp (кэш/артефакты не текут между тестами)."""
    root = tmp_path / "radar-home"
    root.mkdir()
    (root / "pyproject.toml").write_text("", encoding="utf-8")
    monkeypatch.setenv("RADAR_HOME", str(root))
    monkeypatch.delenv("ONCOCORE_SNAPSHOT_PATH", raising=False)  # снапшот знаний — только явный вход (W7-1)


def known_field(value: object) -> Field[object]:
    return Field(status=FieldStatus.KNOWN, value=value, provenance=[make_provenance()])


@pytest.fixture
def repo_root() -> Path:
    return REPO_ROOT


@pytest.fixture
def fixed_now() -> datetime:
    return datetime(2026, 11, 27, 12, 0, 0, tzinfo=UTC)


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """ADR-0005: авто-маркер canary/redteam по каталогу — канарейки не теряются молча."""
    root = REPO_ROOT
    for item in items:
        rel = Path(str(item.fspath)).relative_to(root)
        if len(rel.parts) >= 2:
            if rel.parts[1] == "canary":
                item.add_marker(pytest.mark.canary)
            elif rel.parts[1] == "red_team":
                item.add_marker(pytest.mark.redteam)
