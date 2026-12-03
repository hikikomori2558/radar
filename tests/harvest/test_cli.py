"""`python -m harvest --check`: честный диагностический exit-code без сети."""

from __future__ import annotations

from harvest.__main__ import main


def test_check_returns_status_code(capsys) -> None:
    code = main(["--check"])
    output = capsys.readouterr().out
    assert code in (0, 1)
    assert "camoufox:" in output


def test_no_args_prints_help() -> None:
    assert main([]) == 2
