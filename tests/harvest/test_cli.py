"""`python -m harvest --check`: честный диагностический exit-code без сети и без загрузки сборки."""

from __future__ import annotations

import harvest.__main__ as cli
from harvest.browser import CamoufoxRunner


def test_check_ok_when_browser_launches(monkeypatch, capsys) -> None:
    monkeypatch.setattr(CamoufoxRunner, "probe", lambda self: True)
    assert cli.main(["--check"]) == 0
    assert "camoufox: ok" in capsys.readouterr().out


def test_check_fails_when_browser_does_not_launch(monkeypatch, capsys) -> None:
    """Импорт удался, а браузер не стартует (нет сборки, read-only без кэша) — код 1."""
    monkeypatch.setattr(CamoufoxRunner, "probe", lambda self: False)
    assert cli.main(["--check"]) == 1
    assert "не запускается" in capsys.readouterr().out


def test_probe_reports_launch_failure(capsys) -> None:
    """probe() не поднимает исключения стороннего браузера, а возвращает False."""

    def _broken():
        raise RuntimeError("firefox crashed")

    runner = CamoufoxRunner(page_factory=_broken)
    assert runner.probe() is False
    assert runner.probe() is False  # стабильно


def test_no_args_prints_help() -> None:
    assert cli.main([]) == 2
