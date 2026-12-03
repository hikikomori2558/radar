"""H1a: хранилище сырья, состояние обхода, конфиги, отчётность (без сети)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from harvest.config import ConfigError, expand_env, load_config
from harvest.report import HarvestReport
from harvest.store import PageState, RawStore, sha256_bytes

REPO = Path(__file__).resolve().parents[2]


def test_store_put_get_roundtrip(tmp_path: Path) -> None:
    store = RawStore(tmp_path / "raw")
    content = b"<html>ok</html>"
    digest = store.put("chictr", content)
    assert digest == sha256_bytes(content)
    assert (tmp_path / "raw" / "chictr" / f"{digest}.html").exists()
    assert store.get("chictr", digest) == content
    # идемпотентность: те же байты — тот же адрес, второй файл не появляется
    assert store.put("chictr", content) == digest
    assert len(list((tmp_path / "raw" / "chictr").iterdir())) == 1
    assert not list((tmp_path / "raw" / "chictr").glob("*.tmp"))  # атомарная запись чиста


def test_store_state_roundtrip_and_pending(tmp_path: Path) -> None:
    store = RawStore(tmp_path / "raw")
    state = PageState(
        url="https://example.test/t/1",
        source="chictr",
        status=200,
        etag='"abc"',
        content_sha256="a" * 64,
        fetched_at="2026-12-03T00:00:00+00:00",
        attempts=1,
    )
    store.save_state(state)
    loaded = store.state(state.url)
    assert loaded == state
    # повтор через другой экземпляр (персистентность индекса)
    assert RawStore(tmp_path / "raw").state(state.url) == state
    # просроченный next_retry не попадает в pending, пустой — попадает
    assert [item.url for item in store.pending("chictr")] == [state.url]
    store.save_state(PageState(url=state.url, source="chictr", next_retry="2999-01-01T00:00:00+00:00"))
    assert store.pending("chictr") == []


def test_report_counters_and_json(tmp_path: Path) -> None:
    report = HarvestReport()
    src = report.source("ctgov")
    src.observe(pages=2, records=3, retries=1, latency_ms=250)
    src.errors += 1
    report.meta["run_id"] = "test"
    report.finish()
    out = tmp_path / "report.json"
    report.write(out)
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["sources"][0]["pages"] == 2
    assert payload["sources"][0]["records"] == 3
    assert payload["meta"] == {"run_id": "test"}
    assert "ctgov: ok" in report.summary()


def test_config_expands_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("RADAR_TEST_PROXY", "http://proxy.local:8080")
    config = tmp_path / "cfg.yml"
    config.write_text("routes:\n  jrct:\n    proxy: ${RADAR_TEST_PROXY}\n    geo: JP\n", encoding="utf-8")
    loaded = load_config(config)
    assert loaded == {"routes": {"jrct": {"proxy": "http://proxy.local:8080", "geo": "JP"}}}


def test_config_missing_env_is_explicit(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("RADAR_TEST_ABSENT", raising=False)
    with pytest.raises(ConfigError, match="RADAR_TEST_ABSENT"):
        expand_env("${RADAR_TEST_ABSENT}")


def test_store_has_no_network_imports() -> None:
    """H1a — чистый слой: импорт хранилища не тянет сетевые библиотеки."""
    code = "import harvest.store, harvest.report, sys; assert 'httpx' not in sys.modules"
    result = subprocess.run([sys.executable, "-c", code], check=False, cwd=REPO, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
